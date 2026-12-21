"""Root transaction for an independent HYPE H48+STOP8 entry permit."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

try:
    from .disdex_h48_stop8_preactivation import (
        AUTHORITY, STATE, V4_DD_REJECTION_REPAIR, V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY,
        V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY,
        V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY,
        V4_FILES, ZERO_MUTATIONS, active_units, assert_inactive, check_readiness,
        current_hold_digest, gate, hype_unit, native_dropin, require_no_permit,
        running_snapshot, shadow_unit, wait_cycles,
    )
except ImportError:
    from disdex_h48_stop8_preactivation import (
        AUTHORITY, STATE, V4_DD_REJECTION_REPAIR, V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY,
        V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY,
        V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY,
        V4_FILES, ZERO_MUTATIONS, active_units, assert_inactive, check_readiness,
        current_hold_digest, gate, hype_unit, native_dropin, require_no_permit,
        running_snapshot, shadow_unit, wait_cycles,
    )

CAPACITY_HYPE = "6d10d5f20fa0c0f1c018d2157cea6543be016506"
CAPACITY_V4 = "63e4c01df16e127647a73c8f11e20a4729bfd39c"
CAPACITY_PREDECESSOR = "a8808a1f5b9295ca4bbb00d3fb16c4faefe89084"
GUARD_HYPE = "c5b94b99d83ceac8f64b37bddb6318f8008b50fe"
GUARD_SUCCESSOR_HYPE = "83a59606dbd20a216017b8eb10e2c7ecae40bfa0"
HYPE_MARKET_READ = "6bce028ec5c3b2becb1f969cca8efacc316377bd"
HYPE_NATIVE_GUARD_SOURCES = (GUARD_HYPE, GUARD_SUCCESSOR_HYPE, HYPE_MARKET_READ)
GUARD_V4 = "feb2a1de035ec3f504049398876c28ccef6136f4"
PRIVATE_CAPACITY_PERMITS = Path("/var/lib/disdex/unified-deploy/aster-capacity-prepared-hype-permits")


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


def prepare(source, plan, goal, run, hold, token):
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
    return content, digest, permit["expiresAt"]


def publish(source, plan, goal, run, hold, token):
    content, digest, expires = prepare(source, plan, goal, run, hold, token)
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
    return {"permitSha256": digest, "permitExpiresAt": expires}


def inspect_capacity_sources(source, v4_proof, *, renewing=False):
    pairs = {CAPACITY_HYPE: (CAPACITY_V4,), GUARD_HYPE: (GUARD_V4,),
             GUARD_SUCCESSOR_HYPE: (V4_ENTRY_HOLD_RECOVERY,),
             HYPE_MARKET_READ: (V4_ENTRY_ROUNDTRIP_RECOVERY,)}
    if renewing:
        pairs[GUARD_SUCCESSOR_HYPE] += (V4_ENTRY_ROUNDTRIP_RECOVERY,)
        pairs[GUARD_HYPE] += (V4_DD_REJECTION_REPAIR, V4_Q102_HELD_FRESHNESS,
                                V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY,
                                V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION,
                                V4_IDLE_STALE_RECOVERY, V4_ENTRY_HOLD_RECOVERY)
    v4 = v4_proof.get("sourceSha")
    gate.require(v4 in pairs.get(source, ())
                 and set(v4_proof.get("files", {})) == set(V4_FILES), "H48_CAPACITY_PAIR_INVALID")
    # Staged releases can retain the deploy group. The exact digest and
    # non-writable Root ownership are checked here before any activation.
    gate._validate_candidate_source_for_readiness(source)
    gate._validate_candidate_source_for_readiness(v4)
    for relative, expected in v4_proof["files"].items():
        file = gate.RELEASE_ROOT / v4 / relative
        meta = file.lstat()
        gate.require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_gid in (0, 1000)
                     and not meta.st_mode & 0o222 and file.resolve() == file, "H48_CAPACITY_V4_SOURCE_UNTRUSTED")
        gate.require(gate.sha256(file.read_bytes()) == expected,
                     "H48_COMPATIBLE_V4_CODE_PROOF_MISMATCH")


def inspect_capacity_stage(source, plan, v4_proof):
    inspect_capacity_sources(source, v4_proof)
    predecessors = {CAPACITY_HYPE: CAPACITY_PREDECESSOR, GUARD_HYPE: CAPACITY_HYPE,
                    GUARD_SUCCESSOR_HYPE: GUARD_HYPE, HYPE_MARKET_READ: GUARD_SUCCESSOR_HYPE}
    previous_source = predecessors[source]
    predecessor = hype_unit(previous_source)
    gate.require(active_units("disdex-hype-long@*.service") == {predecessor}, "H48_CAPACITY_PREDECESSOR_CHANGED")
    process = running_snapshot(predecessor, previous_source)
    if source in HYPE_NATIVE_GUARD_SOURCES:
        journal, _ = gate.read_json(STATE / "live" / previous_source / "journal.json")
        gate.require(journal.get("schema") == "disdex-h48-native-execution-journal/v1"
                     and journal.get("sourceSha") == previous_source and journal.get("mode") == "FLAT"
                     and all(journal.get(key) is None for key in ("position", "pending", "reviewReason")),
                     "H48_GUARD_ACTIVE_JOURNAL_NOT_FLAT")
    assert_inactive(hype_unit(source))
    require_no_permit(source)
    native_dropin(source, plan)
    gate._validate_shared_safety()
    gate._wait_for_live_dd_observer(source, "HYPE")
    hold = current_hold_digest(source)
    gate._safe_flat_get(gate.RELEASE_ROOT / source)
    gate.require(current_hold_digest(source) == hold and running_snapshot(predecessor, previous_source) == process,
                 "H48_CAPACITY_PREDECESSOR_CHANGED")
    return hold


def store_private_capacity_packet(source, run, content, receipt):
    root = PRIVATE_CAPACITY_PERMITS
    gate.trusted_dir(root.parent)
    root.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(root, 0o700)
    gate.require(root.resolve() == root, "H48_CAPACITY_PACKET_PATH_INVALID")
    destination = root / f"{source}-{run}"
    gate.require(not destination.exists() and not destination.is_symlink(), "H48_CAPACITY_PACKET_EXISTS")
    temporary = Path(tempfile.mkdtemp(prefix=".permit-", dir=root))
    try:
        gate.install_exact(temporary / "hype-permit.json", content, mode=0o400)
        gate.install_exact(temporary / "receipt.json", gate.canonical(receipt), mode=0o400)
        for directory in (temporary, root):
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if directory == root:
                    os.rename(temporary, destination)
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def prepare_capacity_packet(source, plan, v4_proof, goal, run, token):
    hold = inspect_capacity_stage(source, plan, v4_proof)
    body, digest, expiry = prepare(source, plan, goal, run, hold, token)
    gate.require(current_hold_digest(source) == hold, "H48_NATIVE_GLOBAL_HOLD_MISMATCH")
    require_no_permit(source)
    receipt = {"status": "H48_CAPACITY_PERMIT_PREPARED_WITHOUT_ACTIVATION", "sourceSha": source,
               "planSha256": plan, "companionV4Sha": v4_proof["sourceSha"], "approvalId": goal, "runId": run,
               "killSwitchSha256": hold, "permitSha256": digest, "permitExpiresAt": expiry,
               "ordersEnabled": False, "orderPermitIssued": False, **ZERO_MUTATIONS}
    store_private_capacity_packet(source, run, body, receipt)
    return receipt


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
    try:
        from disdex_owner_approval import acquire_deployment_lock

        args = sys.argv[1:]
        private = args[:1] == ["--private-capacity"]
        source, plan, goal, run, proof = args[1:] if private else args
        gate.require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9-]{36}", goal)
                     and re.fullmatch(r"[0-9]{1,20}", run), "H48_COMMIT_INVOCATION_INVALID")
        gate.require(Path(__file__).parent ==
                     Path("/var/lib/disdex/unified-deploy/h48-stop8-certificate-staging") / run,
                     "H48_COMMIT_STAGING_INVALID")
        token = sys.stdin.buffer.read(16_385)
        gate.require(0 < len(token) <= 16_384, "H48_COMMIT_TOKEN_INVALID")
        fd = os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            # Pending-exposure reconciliation takes a shared deployment lock.
            acquire_deployment_lock(fd, timeout=15)
            action = prepare_capacity_packet if private else commit
            print(json.dumps(action(source, plan, json.loads(proof), goal, run, token)))
        finally:
            os.close(fd)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,105}", reason) else "H48_SCOPED_PERMIT_TRANSACTION_BLOCKED")
