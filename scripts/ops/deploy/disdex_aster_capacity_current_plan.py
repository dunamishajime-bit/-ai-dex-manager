"""Reconcile the pending-exposure maintenance view of the committed cutover."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_recovery_files import read_known_file, restore_one


PREDECESSOR = "b66df3a57f5a590f66bc55149c1ca16bedce979118d1a9816c606c253cece359"
SUCCESSOR_BOOT = "2e2768b8f5cdbf046e6475a55e453730fecb5e580d1cc3369127f9b12f5a0548"
SUCCESSOR_PINS = "78ef0b2823a0b22b3424b23d7bb7c69934efc56084101972d91717cdb07a7d71"
CURRENT_PLAN = boot.OPS / "current-plan.json"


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


def verified_current_runners(plan_path):
    boot.trusted(plan_path)
    boot.trusted(boot.PINS)
    boot.require(boot.digest(plan_path) == SUCCESSOR_BOOT and boot.digest(boot.PINS) == SUCCESSOR_PINS,
                 "CAPACITY_CURRENT_PLAN_COMMITTED_IDENTITY_CHANGED")
    plan = boot.load_plan(plan_path)
    boot.verify_shared(plan)
    states = boot.verify_units(plan)
    boot.require(all(s["ActiveState"] == "active" and s["SubState"] == "running" and int(s["MainPID"]) > 0
                     for s in states.values()), "CAPACITY_CURRENT_PLAN_RUNNER_NOT_RUNNING")
    target = {row["scope"]: row["sha"] for row in plan["runners"] + plan["safety"]}
    pins = boot.read_obj(boot.PINS)["runners"]
    boot.require(target == {scope: pin["sha"] for scope, pin in pins.items()}, "CAPACITY_CURRENT_PLAN_BOOT_PIN_MISMATCH")
    signed = gate._safe_flat_get(boot.RELEASES / target["V12_V4"])
    boot.verify_shared(plan)
    boot.require(boot.verify_units(plan) == states, "CAPACITY_CURRENT_PLAN_RUNNER_CHANGED")
    return target, signed


def reconcile(stage):
    gate.trusted_dir(stage, 0o700)
    lock_path = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock_path)
    with os.fdopen(os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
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
            "signedFlat": signed, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


if __name__ == "__main__":
    try:
        boot.require(os.geteuid() == 0, "ROOT_REQUIRED")
        print(json.dumps(reconcile(Path(__file__).resolve().parent)), flush=True)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        reason = str(exc)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[A-Za-z0-9_./@-]+)?", reason):
            reason = type(exc).__name__
        print(json.dumps({"status": "CAPACITY_CURRENT_PLAN_ALIGNMENT_BLOCKED", "reason": reason}), file=sys.stderr)
        sys.exit(1)
