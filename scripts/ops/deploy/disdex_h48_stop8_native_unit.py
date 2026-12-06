"""Render the inactive H48 native candidate's exact systemd contract."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile


def h48_native_dropin(source_sha: str, plan_sha256: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{40}", source_sha) or not re.fullmatch(r"[0-9a-f]{64}", plan_sha256):
        raise ValueError("H48_NATIVE_UNIT_EXACT_IDENTITY_REQUIRED")
    release = f"/home/deploy/disdex-trading/releases/{source_sha}"
    unit = f"disdex-hype-long@{source_sha}.service"
    state = "/var/lib/disdex/hype-h48"
    shared = "/var/lib/disdex/shared"
    writable = " ".join((
        f"{state}/live/{source_sha}",
        f"{state}/stop8/{source_sha}",
        f"{state}/stop8-retirement/{source_sha}",
        shared,
        "/var/lib/disdex/runner-health/ticks",
    ))
    environment = {
        "DISDEX_H48_MODE": "LIVE",
        "DISDEX_H48_RUNTIME_SHA": source_sha,
        "DISDEX_H48_PLAN_SHA256": plan_sha256,
        "DISDEX_H48_SERVICE_UNIT": unit,
        "DISDEX_H48_SCOPED_PREACTIVATION": "true",
        "DISDEX_RELEASE_SHA": source_sha,
        "DISDEX_RUNTIME_COMMIT_SHA": source_sha,
        "DISDEX_STABLE4_DD_RUNNER": "HYPE",
        "DISDEX_STABLE4_DD_PREORDER_REQUIRED": "true",
        "DISDEX_ACCOUNT_LOCK_PATH": f"{shared}/account-order.lock",
        "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH": f"{shared}/aster-rate-budget.json",
    }
    assignments = " ".join(f"{key}={value}" for key, value in environment.items())
    return ("\n".join((
        "[Service]",
        f"WorkingDirectory={release}",
        "ExecStartPre=",
        f"ExecStartPre=/usr/bin/grep -Fxq {source_sha} {release}/.disdex-release-sha",
        f"ExecStartPre=/usr/bin/test -r /etc/disdex/stable4/h48-stop8/{source_sha}.json",
        "ExecStart=",
        # An inherited EnvironmentFile cannot override the exact runtime,
        # no-order preactivation mode, or common lock/DD path.
        f"ExecStart=/usr/bin/env {assignments} /usr/bin/node "
        f"{release}/node_modules/tsx/dist/cli.mjs scripts/disdex-hype-h48-native-live.ts",
        "ReadWritePaths=",
        f"ReadWritePaths={writable}",
        "",
    ))).encode("ascii")


def require(condition: object, reason: str) -> None:
    if not condition:
        raise RuntimeError(reason)


def check_directory(path: Path, uid: int, gid: int) -> None:
    meta = path.lstat()
    require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == uid and meta.st_gid == gid
            and meta.st_mode & 0o022 == 0, "H48_NATIVE_DIRECTORY_UNTRUSTED")


def secure_directory(path: Path, uid: int, gid: int, mode: int) -> None:
    try:
        path.mkdir(mode=mode)
    except FileExistsError:
        pass
    else:
        os.chown(path, uid, gid)
        os.chmod(path, mode)
    check_directory(path, uid, gid)
    require(stat.S_IMODE(path.lstat().st_mode) == mode, "H48_NATIVE_DIRECTORY_MODE_INVALID")


def read_immutable(path: Path) -> bytes:
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_gid == 0
            and meta.st_mode & 0o222 == 0, "H48_NATIVE_ARTIFACT_UNTRUSTED")
    return path.read_bytes()


def prepare_inactive_unit(source_sha: str, plan_sha256: str) -> dict:
    """Called only after the protected issuer's signed permit preflight."""
    import pwd

    expected = h48_native_dropin(source_sha, plan_sha256)
    require(os.geteuid() == 0, "H48_NATIVE_ROOT_REQUIRED")
    unit = f"disdex-hype-long@{source_sha}.service"
    status = subprocess.check_output((
        "/usr/bin/systemctl", "show", unit, "--property=ActiveState,MainPID", "--value",
    ), text=True, timeout=20)
    require(set(status.splitlines()) == {"inactive", "0"}, "H48_NATIVE_CANDIDATE_ALREADY_RUNNING")
    release = Path("/home/deploy/disdex-trading/releases") / source_sha
    require(release.resolve() == release and
            read_immutable(release / ".disdex-release-sha").strip() == source_sha.encode("ascii"),
            "H48_NATIVE_RELEASE_MISMATCH")
    read_immutable(release / "scripts/disdex-hype-h48-native-live.ts")
    authority = Path("/etc/disdex/stable4/h48-stop8")
    plan_raw = read_immutable(authority / f"{source_sha}.plan.json")
    require(hashlib.sha256(plan_raw).hexdigest() == plan_sha256, "H48_NATIVE_PLAN_MISMATCH")
    plan = json.loads(plan_raw)
    hold = Path("/var/lib/disdex/shared/kill-switch.json")
    require(hashlib.sha256(hold.read_bytes()).hexdigest() == plan.get("killSwitchSha256"),
            "H48_NATIVE_GLOBAL_HOLD_MISMATCH")
    permit = authority / f"{source_sha}.order-enable.json"
    require(not permit.exists() and not permit.is_symlink(), "H48_NATIVE_PERMIT_ALREADY_EXISTS")
    deploy = pwd.getpwnam("deploy")
    state = Path("/var/lib/disdex/hype-h48")
    check_directory(state.parent, 0, 0)
    secure_directory(state, 0, 0, 0o755)
    for family in ("live", "stop8", "stop8-retirement"):
        secure_directory(state / family, 0, 0, 0o755)
        secure_directory(state / family / source_sha, deploy.pw_uid, deploy.pw_gid, 0o700)
    folder = Path("/etc/systemd/system") / f"{unit}.d"
    check_directory(folder.parent, 0, 0)
    secure_directory(folder, 0, 0, 0o755)
    config = folder / "~~~~disdex-h48-native-preactivation.conf"
    if not config.exists():
        with NamedTemporaryFile(dir=folder, prefix=".h48-native-") as f:
            f.write(expected)
            f.flush()
            os.fchmod(f.fileno(), 0o444)
            os.fsync(f.fileno())
            os.link(f.name, config, follow_symlinks=False)
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    require(read_immutable(config) == expected, "H48_NATIVE_EXISTING_OVERRIDE_CONFLICT")
    require(not permit.exists() and not permit.is_symlink(), "H48_NATIVE_PERMIT_ALREADY_EXISTS")
    return {"status": "H48_STOP8_INACTIVE_NATIVE_UNIT_PREPARED", "sourceSha": source_sha,
            "planSha256": plan_sha256, "ordersEnabled": False, "orderPermitIssued": False,
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


if __name__ == "__main__":
    print(json.dumps(prepare_inactive_unit(*sys.argv[1:]), sort_keys=True))
