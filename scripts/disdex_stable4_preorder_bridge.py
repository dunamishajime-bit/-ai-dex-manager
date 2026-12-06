"""Read-only Node contract bridge for V52's Python order transport.
No alternate permit or DD implementation is created here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

class Stable4EntryBlocked(RuntimeError):
    execution_unknown = False

def _required():
    return os.getenv("DISDEX_STABLE4_DD_PREORDER_REQUIRED") == "true"

def _protective(params):
    return params.get("reduceOnly") is True or params.get("reduceOnly") == "true" or params.get("closePosition") is True or params.get("closePosition") == "true"

def _run(mode, payload=None):
    control_sha = os.getenv("DISDEX_STABLE4_PY_BRIDGE_SOURCE_SHA", "")
    expected = os.getenv("DISDEX_STABLE4_PY_BRIDGE_SHA256", "")
    if not re.fullmatch(r"[a-f0-9]{40}", control_sha) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise Stable4EntryBlocked("STABLE4_PY_BRIDGE_PIN_REQUIRED")
    root = Path("/home/deploy/disdex-trading/releases") / control_sha
    script = root / "scripts/disdex-stable4-python-order-preflight.ts"
    descriptor = os.open(script, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        meta = os.fstat(descriptor)
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o222 or meta.st_size > 64000:
            raise Stable4EntryBlocked("STABLE4_PY_BRIDGE_SOURCE_UNSAFE")
        with os.fdopen(descriptor, "rb", closefd=False) as file:
            content = file.read(64001)
        if hashlib.sha256(content).hexdigest() != expected:
            raise Stable4EntryBlocked("STABLE4_PY_BRIDGE_SOURCE_MISMATCH")
    finally:
        os.close(descriptor)
    result = subprocess.run(
        ["/usr/bin/node", str(root / "node_modules/tsx/dist/cli.mjs"), str(script), mode],
        input=json.dumps(payload or {}), capture_output=True, text=True, timeout=20, check=False,
        env=os.environ.copy(), cwd=str(root),
    )
    try:
        value = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise Stable4EntryBlocked("STABLE4_PY_BRIDGE_RESPONSE_INVALID") from None
    if result.returncode or value.get("allowed") is not True or value.get("mode") != mode:
        raise Stable4EntryBlocked("STABLE4_PY_BRIDGE_BLOCKED")
    return value

def permit_is_valid():
    if not _required():
        return False
    try:
        _run("--permit-only")
        return True
    except Exception:
        return False

def entry_readiness():
    if _required():
        _run("--entry-readiness")

def prepare_signed_order(method, path, params):
    if not _required() or method not in {"POST", "PUT"} or path not in {"/fapi/v3/order", "/fapi/v3/algoOrder", "/fapi/v3/batchOrders"}:
        return
    try:
        _run("--prepare-order", {"method": method, "path": path, "params": params})
    except Exception as error:
        if _protective(params):
            # A bookkeeping failure must not prevent an existing position's
            # reduce-only STOP or protection exit.
            return
        raise Stable4EntryBlocked("STABLE4_PY_BRIDGE_ENTRY_BLOCKED") from error
