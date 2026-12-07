"""Normalize only the signed, already read-only V4 release artifacts."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from contextlib import ExitStack

from disdex_v4_companion_dd import OWNER_KEY, ROOT, TRANSACTIONS, read_current_hold_digest, read_trusted, require, verify
import disdex_stable4_dd30_monitor_cutover as monitor

RUNTIME = "c23a63e8e89c9869869c42de1df0a90d9261b23b"
SCHEMA = "disdex-v4-root-metadata-plan/v1"
DIRECTORY_SCHEMA = "disdex-v4-root-metadata-plan/v2"
RELEASE_DIRECTORY_MODE = 0o2555
FILES = (
    ".disdex-release-sha", "lib/runner-order-permit.ts", "scripts/v12-v4-production-runner.ts",
    "lib/v12-v4-hype-native-peer.ts", "lib/v12-v4-hype-shadow-peer.ts",
    "lib/v12-v4-peer-state-owners.ts", "lib/v12-v4-runner-engine.ts",
)


def load_plan(raw):
    plan = json.loads(raw)
    fields = {"schema", "sourceSha", "ordersEnabled", "killSwitchSha256", "fileSha256"}
    if plan.get("schema") == DIRECTORY_SCHEMA:
        fields.add("releaseDirectoryMode")
        require(plan.get("releaseDirectoryMode") == "02555", "V4_METADATA_DIRECTORY_MODE_INVALID")
    require(set(plan) == fields and plan.get("schema") in (SCHEMA, DIRECTORY_SCHEMA)
            and plan.get("sourceSha") == RUNTIME and plan.get("ordersEnabled") is False
            and set(plan.get("fileSha256", {})) == set(FILES)
            and all(re.fullmatch(r"[a-f0-9]{64}", str(value)) for value in
                    (plan["killSwitchSha256"], *plan["fileSha256"].values())), "V4_METADATA_PLAN_INVALID")
    return plan


def identity(meta):
    return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_uid, meta.st_size, meta.st_mtime_ns)


def check_file(path, stream, digest):
    meta = os.fstat(stream.fileno())
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_gid in (0, 1000)
            and stat.S_IMODE(meta.st_mode) == 0o444 and 0 < meta.st_size <= 2_000_000
            and identity(path.lstat()) == identity(meta), "V4_METADATA_FILE_NOT_IMMUTABLE")
    stream.seek(0)
    require(hashlib.sha256(stream.read(meta.st_size + 1)).hexdigest() == digest, "V4_METADATA_CONTENT_CHANGED")
    return meta


def check_release_directory(path, fd):
    current = os.fstat(fd)
    require(stat.S_ISDIR(current.st_mode) and current.st_uid == 0 and current.st_gid in (0, 1000)
            and stat.S_IMODE(current.st_mode) == RELEASE_DIRECTORY_MODE
            and identity(path.lstat()) == identity(current), "V4_METADATA_RELEASE_DIRECTORY_NOT_IMMUTABLE")
    return current


def normalize(raw, control, token):
    plan = load_plan(raw)
    read_trusted(OWNER_KEY, 16_384)
    verify(token, OWNER_KEY, monitor.REPO, control, "V12_V4", monitor.OPERATOR,
           hashlib.sha256(raw).hexdigest(), nonce_dir=ROOT / "nonces", orders_enabled=False)
    require(read_current_hold_digest() == plan["killSwitchSha256"], "V4_METADATA_HOLD_CHANGED")
    root = monitor.BASE / RUNTIME
    require(root.resolve() == root, "V4_METADATA_RELEASE_PATH")
    pin = json.loads(read_trusted(monitor.PINS, 262_144))["runners"]["V12_V4"]
    unit = f"disdex-v12-v4@{RUNTIME}.service"
    require(pin.get("sha") == RUNTIME and pin.get("monitorOnly") is True and pin.get("serviceUnit") == unit,
            "V4_METADATA_MONITOR_PIN_CHANGED")
    monitor.verify_environment(unit, "V12_V4")
    with ExitStack() as handles:
        directory_fd = None
        directory_before = None
        if plan["schema"] == DIRECTORY_SCHEMA:
            directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            handles.callback(os.close, directory_fd)
            directory_before = check_release_directory(root, directory_fd)
        originals = {}
        for relative in FILES:
            path = root / relative
            require(path.resolve() == path, "V4_METADATA_FILE_PATH_CHANGED")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            stream = handles.enter_context(os.fdopen(fd, "rb"))
            originals[relative] = (path, stream, check_file(path, stream, plan["fileSha256"][relative]))
        changed = []
        try:
            for relative, (path, stream, original) in originals.items():
                if original.st_gid != 0:
                    os.fchown(stream.fileno(), 0, 0)
                    changed.append((stream.fileno(), original.st_gid, stat.S_IMODE(original.st_mode)))
                now = check_file(path, stream, plan["fileSha256"][relative])
                require(now.st_gid == 0 and identity(now) == identity(original), "V4_METADATA_READBACK_CHANGED")
            if directory_before is not None:
                if directory_before.st_gid != 0:
                    os.fchown(directory_fd, 0, 0)
                    changed.append((directory_fd, directory_before.st_gid, RELEASE_DIRECTORY_MODE))
                    if stat.S_IMODE(os.fstat(directory_fd).st_mode) != RELEASE_DIRECTORY_MODE:
                        os.fchmod(directory_fd, RELEASE_DIRECTORY_MODE)
                directory_now = check_release_directory(root, directory_fd)
                require(directory_now.st_gid == 0 and identity(directory_now) == identity(directory_before),
                        "V4_METADATA_DIRECTORY_READBACK_CHANGED")
            require(read_current_hold_digest() == plan["killSwitchSha256"], "V4_METADATA_HOLD_CHANGED")
        except BaseException:
            for fd, previous_gid, previous_mode in reversed(changed):
                os.fchown(fd, 0, previous_gid)
                if stat.S_IMODE(os.fstat(fd).st_mode) != previous_mode:
                    os.fchmod(fd, previous_mode)
            raise
    return {"status": "V4_RELEASE_ROOT_METADATA_READY", "sourceSha": RUNTIME, "normalized": len(changed),
            "ordersEnabled": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


if __name__ == "__main__":
    import fcntl
    try:
        packet, control = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", packet)
                and re.fullmatch(r"[a-f0-9]{40}", control), "V4_METADATA_ROOT_ARGS_INVALID")
        stage = TRANSACTIONS / packet
        metadata = stage.lstat()
        require(stage.resolve() == stage and stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0
                and stat.S_IMODE(metadata.st_mode) == 0o700, "V4_METADATA_STAGE_UNTRUSTED")
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require(0 < len(token) <= 16_384, "V4_METADATA_TOKEN_INVALID")
        fd = os.open(ROOT / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(normalize(read_trusted(stage / "plan.json", 65_536), control, token)))
        finally:
            os.close(fd)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"V4_[A-Z_0-9]{3,120}", reason) else "V4_METADATA_NORMALIZATION_BLOCKED")
