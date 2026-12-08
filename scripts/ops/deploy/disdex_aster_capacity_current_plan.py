"""Reconcile the pending-exposure maintenance view of the committed cutover."""
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_recovery_files import read_known_file, restore_one


PREDECESSOR = "b66df3a57f5a590f66bc55149c1ca16bedce979118d1a9816c606c253cece359"
SUCCESSOR_BOOT = "2e2768b8f5cdbf046e6475a55e453730fecb5e580d1cc3369127f9b12f5a0548"
SUCCESSOR_PINS = "78ef0b2823a0b22b3424b23d7bb7c69934efc56084101972d91717cdb07a7d71"
ORIGINAL_HYPE_PERMIT = "ad7b3cda71e56fdba952e98c73a8592e51f949ccd84b6e02c09007bd2667091d"
CURRENT_PLAN = boot.OPS / "current-plan.json"
REFRESH_COMMIT = Path("/etc/disdex/v12-v4-evidence/refresh-commit.json")


def rebind(raw, target, predecessor):
    current = json.loads(raw)
    boot.require(current.get("schema") == "disdex-unified-deployment-plan/v2"
                 and current.get("ordersEnabled") is False, "CAPACITY_CURRENT_PLAN_AUTHORITY_CHANGED")
    boot.require(isinstance(current.get("runners"), dict) and current["runners"].keys() == target.keys()
                 and all(boot.SHA.fullmatch(sha) for sha in target.values()), "CAPACITY_CURRENT_PLAN_PINS_INVALID")
    if current["runners"] == target:
        return raw
    boot.require(hashlib.sha256(raw).hexdigest() == predecessor, "CAPACITY_CURRENT_PLAN_PREDECESSOR_CHANGED")
    return gate.canonical({**current, "runners": target})


def verify_recovery_states(states):
    for scope, state in states.items():
        running = state["ActiveState"] == "active" and state["SubState"] == "running" and int(state["MainPID"]) > 0
        v4_stopped = (scope == "V12_V4" and state["ActiveState"] in ("inactive", "failed")
                      and state["MainPID"] == "0")
        boot.require(running or v4_stopped, "CAPACITY_CURRENT_PLAN_RUNNER_NOT_STABLE:" + scope)


def committed_boot(plan_path):
    boot.trusted(plan_path)
    boot.trusted(boot.PINS)
    raw = plan_path.read_bytes()
    boot.require(committed_boot_identity(raw) and boot.digest(boot.PINS) == SUCCESSOR_PINS,
                 "CAPACITY_CURRENT_PLAN_COMMITTED_IDENTITY_CHANGED")
    return boot.load_plan(plan_path)


def committed_boot_identity(raw):
    if gate.sha256(raw) == SUCCESSOR_BOOT:
        return True
    # The formal HYPE renewal rebinds only its permit digest. Require every
    # other byte-equivalent field to match the original committed plan. The
    # running units and actual renewed permit are checked by verify_units.
    obj = json.loads(raw)
    slots = [artifact for row in obj["runners"] if row["scope"] == "HYPE_TREND_LONG"
             for artifact in row["artifacts"] if artifact[0].endswith(".order-enable.json")]
    if len(slots) != 1 or not boot.DIGEST.fullmatch(slots[0][1]):
        return False
    slots[0][1] = ORIGINAL_HYPE_PERMIT
    return gate.sha256(gate.canonical(obj)) == SUCCESSOR_BOOT


def verified_current_runners(plan_path):
    plan = committed_boot(plan_path)
    boot.verify_shared(plan)
    states = boot.verify_units(plan)
    verify_recovery_states(states)
    target = {row["scope"]: row["sha"] for row in plan["runners"] + plan["safety"]}
    pins = boot.read_obj(boot.PINS)["runners"]
    boot.require(target == {scope: pin["sha"] for scope, pin in pins.items()}, "CAPACITY_CURRENT_PLAN_BOOT_PIN_MISMATCH")
    signed = gate._safe_flat_get(boot.RELEASES / target["V12_V4"])
    boot.verify_shared(plan)
    boot.require(boot.verify_units(plan) == states, "CAPACITY_CURRENT_PLAN_RUNNER_CHANGED")
    return target, signed


def deployment_lock():
    lock_path = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock_path)
    return os.fdopen(os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW), "rb")


def reconcile(stage):
    gate.trusted_dir(stage, 0o700)
    with deployment_lock() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan_path = boot.INSTALL / "plan.json"
        target, signed = verified_current_runners(plan_path)
        metadata, before = read_known_file(CURRENT_PLAN, 0)
        boot.require(metadata is not None and metadata["gid"] == 0 and metadata["mode"] == 0o600,
                     "CAPACITY_CURRENT_PLAN_FILE_METADATA_CHANGED")
        after = rebind(before, target, PREDECESSOR)
        if after != before:
            gate.install_exact(stage / "current-plan.before.json", before, mode=0o400)
            boot.require(read_known_file(CURRENT_PLAN, 0) == (metadata, before), "CAPACITY_CURRENT_PLAN_RACED")
            try:
                restore_one(CURRENT_PLAN, after, metadata)
                expected = {**metadata, "sha256": gate.sha256(after)}
                boot.require(read_known_file(CURRENT_PLAN, 0) == (expected, after), "CAPACITY_CURRENT_PLAN_READBACK_FAILED")
            except BaseException:
                if read_known_file(CURRENT_PLAN, 0)[1] == after:
                    restore_one(CURRENT_PLAN, before, metadata)
                boot.require(read_known_file(CURRENT_PLAN, 0) == (metadata, before), "CAPACITY_CURRENT_PLAN_ROLLBACK_FAILED")
                raise
    return {"status": "CAPACITY_CURRENT_PLAN_ALIGNED", "sha256": gate.sha256(after), "changed": after != before,
            "signedFlat": signed, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}, target["V12_V4"]


def verify_refresh_and_restore_v4(summary, sha, started):
    # Release the deployment lock while the already approved pending service
    # takes its shared lock and the signed refresh timer runs normally.
    timer = f"disdex-v4-dynamic-evidence-refresh@{sha}.timer"
    boot.require(boot.sysctl("is-enabled", timer) == "enabled" and boot.sysctl("is-active", timer) == "active",
                 "CAPACITY_CURRENT_PLAN_REFRESH_TIMER_NOT_ACTIVE")
    deadline = time.monotonic() + 365
    while time.monotonic() < deadline:
        boot.trusted(REFRESH_COMMIT)
        commit = boot.read_obj(REFRESH_COMMIT)
        captured = datetime.fromisoformat(commit["capturedAt"]).timestamp()
        if (commit.get("schema") == "disdex-v4-dynamic-evidence-commit/v1" and commit.get("sha") == sha
                and started <= captured <= time.time()):
            break
        time.sleep(8)
    else:
        raise RuntimeError("CAPACITY_CURRENT_PLAN_WAITING_FOR_SIGNED_REFRESH")
    with deployment_lock() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = boot.INSTALL / "plan.json"
        plan = committed_boot(path)
        boot.require(boot.digest(CURRENT_PLAN) == summary["sha256"], "CAPACITY_CURRENT_PLAN_CHANGED_BEFORE_V4_RESTORE")
        restored = boot.restore_existing_v4(plan, path)
    return {"status": "CAPACITY_V4_SIGNED_REFRESH_AND_RESTORE_PASS", "capturedAt": commit["capturedAt"], **restored}


if __name__ == "__main__":
    try:
        boot.require(os.geteuid() == 0, "ROOT_REQUIRED")
        started = time.time()
        summary, sha = reconcile(Path(__file__).resolve().parent)
        print(json.dumps(summary), flush=True)
        print(json.dumps(verify_refresh_and_restore_v4(summary, sha, started)), flush=True)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        reason = str(exc)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[A-Za-z0-9_./@-]+)?", reason):
            reason = type(exc).__name__
        print(json.dumps({"status": "CAPACITY_CURRENT_PLAN_ALIGNMENT_BLOCKED", "reason": reason}), file=sys.stderr)
        sys.exit(1)
