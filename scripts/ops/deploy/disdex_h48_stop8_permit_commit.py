"""Root transaction for an independent HYPE H48+STOP8 entry permit."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

try:
    from .disdex_h48_stop8_preactivation import (
        AUTHORITY, STATE, ZERO_MUTATIONS, active_units, assert_inactive, check_readiness,
        current_hold_digest, gate, hype_unit, native_dropin, require_no_permit,
        running_snapshot, shadow_unit, wait_cycles,
    )
except ImportError:
    from disdex_h48_stop8_preactivation import (
        AUTHORITY, STATE, ZERO_MUTATIONS, active_units, assert_inactive, check_readiness,
        current_hold_digest, gate, hype_unit, native_dropin, require_no_permit,
        running_snapshot, shadow_unit, wait_cycles,
    )


def verify_native_process(source, plan):
    unit = hype_unit(source)
    assert_inactive(shadow_unit())
    gate.require(active_units("disdex-hype-long@*.service") == {unit}, "H48_NATIVE_PROCESS_NOT_UNIQUE")
    native_dropin(source, plan)
    return running_snapshot(unit, source)


def check_flat_journal(source):
    journal, _ = gate.read_json(STATE / "live" / source / "journal.json")
    gate.require(journal.get("schema") == "disdex-h48-native-execution-journal/v1"
                 and journal.get("sourceSha") == source and journal.get("mode") == "FLAT"
                 and journal.get("pending") is None and journal.get("position") is None,
                 "H48_SIGNED_JOURNAL_NOT_FLAT")
    for family in ("stop8", "stop8-retirement"):
        gate.require(not any((STATE / family / source).iterdir()), "H48_PRIOR_PROTECTION_HISTORY_PRESENT")


def publish(source, plan, goal, run, hold, token):
    stage = Path(__file__).parent
    program = stage / "permit-preparation.mjs"
    gate.root_immutable(program, mode=0o444)
    prepared = subprocess.run(["/usr/bin/node", str(program), source, plan, goal, run],
                              input=token, capture_output=True, timeout=25)
    if prepared.returncode:
        code = prepared.stderr.decode("ascii", errors="ignore").strip()
        raise ValueError(code if re.fullmatch(r"H48_[A-Z_0-9]{4,95}", code)
                         else "H48_SIGNED_PERMIT_PREPARATION_FAILED")
    result = json.loads(prepared.stdout)
    content = base64.b64decode(result["permitBytes"], validate=True)
    permit = json.loads(content)
    digest = hashlib.sha256(content).hexdigest()
    now = gate._now_ms()
    gate.require(0 < len(content) <= 8192 and result.get("permitSha256") == digest
                 and permit.get("approvedSha") == source and permit.get("planSha256") == plan
                 and permit.get("killSwitchSha256") == hold and permit.get("approvalId") == goal
                 and permit.get("scope") == "HYPE_TREND_LONG" and permit.get("ordersEnabled") is True
                 and type(permit.get("issuedAt")) is int and type(permit.get("expiresAt")) is int
                 and 0 <= now - permit["issuedAt"] < 15_000 and now < permit["expiresAt"],
                 "H48_SIGNED_PERMIT_OUTPUT_INVALID")
    gate.trusted_dir(AUTHORITY)
    path = AUTHORITY / f"{source}.order-enable.json"
    fd, filename = tempfile.mkstemp(prefix=f".{source}.permit-", dir=AUTHORITY)
    temporary = Path(filename)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchown(handle.fileno(), 0, 0)
            os.fchmod(handle.fileno(), 0o444)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        gate.require(current_hold_digest(source) == hold, "H48_NATIVE_GLOBAL_HOLD_MISMATCH")
        # The link is the point of commitment. A Runner can use the permit
        # immediately, so a later audit error must preserve the owned exit path.
        os.link(temporary, path, follow_symlinks=False)
        directory = os.open(AUTHORITY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        gate.root_immutable(path, mode=0o444)
        gate.require(path.read_bytes() == content and current_hold_digest(source) == hold,
                     "H48_COMMITTED_PERMIT_REQUIRES_AUDIT")
    finally:
        temporary.unlink()
    return {"permitSha256": digest, "permitExpiresAt": permit["expiresAt"]}


def commit(source, plan, v4_proof, goal, run, token):
    require_no_permit(source)
    hold = check_readiness(source, plan, v4_proof)
    process = verify_native_process(source, plan)
    check_flat_journal(source)
    cycles = wait_cycles(source, gate._now_ms(), hold)
    check_readiness(source, plan, v4_proof, hold)
    check_flat_journal(source)
    gate.require(verify_native_process(source, plan) == process, "H48_NATIVE_PROCESS_RESTARTED")
    require_no_permit(source)
    result = publish(source, plan, goal, run, hold, token)
    return {"status": "H48_STOP8_SCOPED_PERMIT_COMMITTED", "sourceSha": source, "planSha256": plan,
            "approvalId": goal, "completedCycleTimestamps": cycles, "killSwitchSha256": hold, "pid": process[0],
            "ordersEnabled": True, "orderPermitIssued": True, **result, **ZERO_MUTATIONS}


if __name__ == "__main__":
    import fcntl

    try:
        source, plan, goal, run, proof = sys.argv[1:]
        gate.require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9-]{36}", goal)
                     and re.fullmatch(r"[0-9]{1,20}", run), "H48_COMMIT_INVOCATION_INVALID")
        gate.require(Path(__file__).parent ==
                     Path("/var/lib/disdex/unified-deploy/h48-stop8-certificate-staging") / run,
                     "H48_COMMIT_STAGING_INVALID")
        token = sys.stdin.buffer.read(16_385)
        gate.require(0 < len(token) <= 16_384, "H48_COMMIT_TOKEN_INVALID")
        fd = os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(commit(source, plan, json.loads(proof), goal, run, token)))
        finally:
            os.close(fd)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,105}", reason) else "H48_SCOPED_PERMIT_TRANSACTION_BLOCKED")
