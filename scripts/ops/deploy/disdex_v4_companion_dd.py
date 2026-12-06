"""Bind a verified V4 release to existing DD accounting without order authority."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

from disdex_owner_approval import verify
from disdex_stable4_live_dd_prepare import BASE, bind_live_dd_source

ROOT = Path("/var/lib/disdex/unified-deploy")
OWNER_KEY = ROOT / "owner-approval-public.pem"
HOLD = Path("/var/lib/disdex/shared/kill-switch.json")
TRANSACTIONS = ROOT / "v4-scoped-hold/transactions"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_trusted(path, limit, owners=(0,)):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        meta = os.fstat(file.fileno())
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid in owners and not meta.st_mode & 0o022
                and 0 < meta.st_size <= limit, "V4_DD_ROOT_INPUT_UNTRUSTED")
        raw = file.read(limit + 1)
        after = path.lstat()
        require(len(raw) == meta.st_size and (meta.st_dev, meta.st_ino, meta.st_mtime_ns)
                == (after.st_dev, after.st_ino, after.st_mtime_ns), "V4_DD_ROOT_INPUT_CHANGED")
        return raw


def read_current_hold_digest():
    raw = read_trusted(HOLD, 65_536, owners=(0, 1000))
    value = json.loads(raw)
    require(value.get("active") is True and value.get("action") == "HOLD_PROTECTED"
            and value.get("scope") == "GLOBAL", "V4_DD_GLOBAL_HOLD_REQUIRED")
    return digest(raw)


def validate_plan(raw, runtime):
    plan = json.loads(raw)
    require(runtime and re.fullmatch(r"[a-f0-9]{40}", runtime)
            and plan.get("schema") in ("disdex-v4-scoped-hold-issuance-plan/v1",
                                       "disdex-v4-scoped-hold-issuance-plan/v2")
            and plan.get("ordersEnabled") is False and plan.get("sourceSha") == runtime,
            "V4_DD_PLAN_IDENTITY_INVALID")
    hold = (plan.get("scopedHold") or {}).get("killSwitchSha256")
    require(isinstance(hold, str) and re.fullmatch(r"[a-f0-9]{64}", hold), "V4_DD_PLAN_HOLD_INVALID")
    return hold


def bind_verified(raw, runtime, control, goal, token, scope="STABLE4_SCOPED_RUNNERS"):
    hold = validate_plan(raw, runtime)
    require(scope in ("STABLE4_SCOPED_RUNNERS", "FULL_PROJECT"), "V4_DD_OWNER_SCOPE_INVALID")
    verify(token, OWNER_KEY, "dunamishajime-bit/-ai-dex-manager", control,
           scope, "dunamishajime-bit", digest(raw), orders_enabled=False)
    require(read_current_hold_digest() == hold, "V4_DD_GLOBAL_HOLD_CHANGED")
    result = bind_live_dd_source(runtime, "V4", goal)
    require(read_current_hold_digest() == hold, "V4_DD_GLOBAL_HOLD_CHANGED")
    return result


if __name__ == "__main__":
    import fcntl

    try:
        packet_id, runtime, control, goal, scope = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", packet_id)
                and all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (runtime, control)),
                "V4_DD_ROOT_REQUIRED")
        stage = TRANSACTIONS / packet_id
        meta = stage.lstat()
        require(stage.resolve() == stage and stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0
                and stat.S_IMODE(meta.st_mode) == 0o700, "V4_DD_STAGE_UNTRUSTED")
        read_trusted(OWNER_KEY, 16_384)
        require(read_trusted(BASE / runtime / ".disdex-release-sha", 128).strip() == runtime.encode(),
                "V4_DD_RELEASE_MARKER_MISMATCH")
        raw = read_trusted(stage / "plan.json", 262_144)
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require(0 < len(token) <= 16_384, "V4_DD_OWNER_TOKEN_INVALID")
        fd = os.open(ROOT / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(bind_verified(raw, runtime, control, goal, token, scope), sort_keys=True))
        finally:
            os.close(fd)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,100}", reason) else "V4_DD_BINDING_BLOCKED")
