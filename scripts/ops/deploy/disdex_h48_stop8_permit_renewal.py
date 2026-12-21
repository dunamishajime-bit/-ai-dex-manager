"""Renew only the committed H48 STOP8 authority with a fresh signed claim."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import stat
import sys

from disdex_aster_capacity_account_lease import account_lease, SHARED_LOCK
from disdex_aster_capacity_config_packet import sync_directory
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_h48_stop8_preactivation import (
    V4_BUDGET_PRIORITY_RECOVERY, V4_H48_CERTIFICATE_RETRY, V4_PEER_REVIEW_RECOVERY,
    V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY,
    V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY,
)
from disdex_h48_stop8_permit_commit import (
    AUTHORITY, CAPACITY_HYPE, CAPACITY_V4, GUARD_HYPE, GUARD_SUCCESSOR_HYPE, GUARD_V4, STATE,
    V4_DD_REJECTION_REPAIR, ZERO_MUTATIONS,
    current_hold_digest, gate, inspect_capacity_sources, prepare,
)
import disdex_stable4_pinned_boot_restore as boot

ORPHAN_RUN = "48150674983"
ORPHAN_DIGEST = "4179bdada8c462b34fd00c54cdd97b38ec567b0436d1413f4b2a4592a1c1fb2a"
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")
V4_LEDGER = Path("/var/lib/disdex/v12-v4/orders.json")
RENEWALS = boot.OPS / "h48-stop8-permit-renewals"


class RenewalUnsettled(RuntimeError):
    """An unverified rollback must preserve the account lock for reconciliation."""


@contextmanager
def renewal_lease(run, *, companion_v4=CAPACITY_V4):
    gate.require(companion_v4 in (CAPACITY_V4, GUARD_V4, V4_DD_REJECTION_REPAIR,
                                   V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY,
                                   V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION,
                                   V4_IDLE_STALE_RECOVERY, V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY),
                 "H48_RENEWAL_V4_LEASE_IDENTITY_INVALID")
    with account_lease(companion_v4, run) as lease:
        try:
            yield lease
        except RenewalUnsettled:
            raise
        except BaseException:
            lease.release()
            raise
        else:
            lease.release()


def validate_extension(previous, successor, now, *, recertify=False):
    gate.require(previous.keys() == successor.keys()
                 and all(previous[k] == successor[k] for k in previous if k not in ("issuedAt", "expiresAt"))
                 and all(type(row.get(k)) is int for row in (previous, successor) for k in ("issuedAt", "expiresAt"))
                 and previous["issuedAt"] < successor["issuedAt"] <= now
                 and previous["issuedAt"] < previous["expiresAt"] < successor["expiresAt"]
                 and successor["expiresAt"] - successor["issuedAt"] <= 86_400_000,
                 "H48_RENEWAL_CHANGED_AUTHORITY_OR_WINDOW")
    if recertify:
        gate.require(previous.get("approvedSha") in (GUARD_HYPE, GUARD_SUCCESSOR_HYPE) and previous["expiresAt"] <= now
                     and successor["expiresAt"] > now + 120_000, "H48_RECERTIFY_EXPIRED_WINDOW_REQUIRED")
    else:
        gate.require(now < previous["expiresAt"], "H48_RENEWAL_CHANGED_AUTHORITY_OR_WINDOW")


def rebind_boot(plan, permit_path, previous_digest, successor_digest, *, source=CAPACITY_HYPE):
    result = deepcopy(plan)
    rows = [r for r in result["runners"] if r["scope"] == "HYPE_TREND_LONG"]
    gate.require(source in (CAPACITY_HYPE, GUARD_HYPE, GUARD_SUCCESSOR_HYPE)
                 and len(rows) == 1 and rows[0]["sha"] == source,
                 "H48_RENEWAL_BOOT_SCOPE_INVALID")
    artifacts = rows[0]["artifacts"]
    gate.require([r for r in artifacts if r[0] == permit_path] == [[permit_path, previous_digest]],
                 "H48_RENEWAL_BOOT_PERMIT_MISMATCH")
    artifacts[artifacts.index([permit_path, previous_digest])] = [permit_path, successor_digest]
    return result


def verify_flat_state(source, *, require_fresh=True):
    journal, _ = gate.read_json(STATE / "live" / source / "journal.json")
    gate.require(journal.get("sourceSha") == source and journal.get("mode") == "FLAT"
                 and journal.get("position") is None and journal.get("pending") is None,
                 "H48_RENEWAL_LOCAL_POSITION_OR_PENDING")
    pending, raw = gate.read_json(PENDING)
    updated = pending.get("updatedAt")
    gate.require(pending.get("schema") == "disdex-pending-exposure/v1"
                 and pending.get("accountScope") == "ASTER_FUTURES"
                 and type(updated) is int and updated > 0 and updated <= gate._now_ms() + 1000
                 and (not require_fresh or gate._now_ms() - updated <= 900_000)
                 and isinstance(pending.get("entries"), list)
                 and all(row.get("status") == "RELEASED" for row in pending["entries"]),
                 "H48_RENEWAL_PENDING_EXPOSURE_NOT_PROVED_FLAT")
    return gate.sha256(raw)


def require_running_renewal_pair(boot_plan, states, source, companion_v4):
    for scope, expected in (("HYPE_TREND_LONG", source), ("V12_V4", companion_v4)):
        rows = [row for row in boot_plan["runners"] if row["scope"] == scope]
        state = states[scope]
        gate.require(len(rows) == 1 and rows[0]["sha"] == expected
                     and state["ActiveState"] == "active" and state["SubState"] == "running" and int(state["MainPID"]) > 0,
                     "H48_RENEWAL_RUNNING_PAIR_MISMATCH")


def verify_precommit_units(plan, *, recertify):
    if not recertify:
        return boot.verify_units(plan)
    states = boot.inspect_units(plan)
    gate.require(states["HYPE_TREND_LONG"]["OrderPermitCurrent"] is False,
                 "H48_RECERTIFY_EXPIRED_WINDOW_REQUIRED")
    gate.require(all(state["OrderPermitCurrent"] is True for name, state in states.items() if name != "HYPE_TREND_LONG"),
                 "H48_RECERTIFY_PEER_AUTHORITY_NOT_CURRENT")
    return states


def preflight_current_pair(source, v4_proof, *, recertify):
    inspect_capacity_sources(source, v4_proof, renewing=True)
    plan = boot.load_plan(boot.INSTALL / "plan.json")
    boot.verify_shared(plan)
    states = verify_precommit_units(plan, recertify=recertify)
    require_running_renewal_pair(plan, states, source, v4_proof["sourceSha"])
    verify_flat_state(source)
    # The V4 ledger retains history. Use the bounded runtime-file reader
    # without changing the limit for small authority and configuration files.
    _, raw = read_known_file(V4_LEDGER, 1000)
    gate.require(raw is not None, "H48_RENEWAL_V4_LEDGER_UNVERIFIED")
    v4 = json.loads(raw)
    gate.require(isinstance(v4, dict) and isinstance(v4.get("state"), dict),
                 "H48_RENEWAL_V4_LEDGER_UNVERIFIED")
    legs, intents = v4["state"].get("legs"), v4.get("intents")
    gate.require(v4.get("schema") == 2 and v4.get("releaseSha") == v4_proof["sourceSha"]
                 and isinstance(legs, dict) and isinstance(intents, dict),
                 "H48_RENEWAL_V4_LEDGER_UNVERIFIED")
    gate.require(all(type(leg.get("qty")) in (int, float) and leg["qty"] == 0 for leg in legs.values())
                 and all(intent.get("stage") == "TERMINAL" for intent in intents.values()),
                 "H48_RENEWAL_V4_LOCAL_EXPOSURE_NOT_FLAT")
    return {"status": "H48_RENEWAL_LOCAL_PREFLIGHT_PASS", "sourceSha": source,
            "companionV4Sha": v4_proof["sourceSha"], **ZERO_MUTATIONS}


def renew(source, plan_hash, goal, run, v4_proof, token, *, recertify=False, maintenance_end=None):
    gate.require(not recertify or source in (GUARD_HYPE, GUARD_SUCCESSOR_HYPE), "H48_RECERTIFY_SCOPE_INVALID")
    inspect_capacity_sources(source, v4_proof, renewing=True)
    permit_path = AUTHORITY / f"{source}.order-enable.json"
    boot_path = boot.INSTALL / "plan.json"
    boot_plan = boot.load_plan(boot_path)
    hold = current_hold_digest(source)
    boot.verify_shared(boot_plan)
    states = verify_precommit_units(boot_plan, recertify=recertify)
    require_running_renewal_pair(boot_plan, states, source, v4_proof["sourceSha"])
    hype = states["HYPE_TREND_LONG"]
    gate._wait_for_live_dd_observer(source, "HYPE")
    permit_meta, permit_before = read_known_file(permit_path, 0)
    boot_meta, boot_before = read_known_file(boot_path, 0)
    gate.require(permit_meta is not None and boot_meta is not None
                 and all(meta["gid"] == 0 and meta["mode"] == 0o444 for meta in (permit_meta, boot_meta))
                 and json.loads(boot_before) == boot_plan and boot_plan["holdSha256"] == hold,
                 "H48_RENEWAL_COMMITTED_FILES_UNTRUSTED")
    with renewal_lease(run, companion_v4=v4_proof['sourceSha']) as lease:
        verify_flat_state(source)
        signed = gate._safe_flat_get(gate.RELEASE_ROOT / source)
        verify_flat_state(source)
        body, digest, expiry = prepare(source, plan_hash, goal, run, hold, token)
        if maintenance_end is not None and expiry > maintenance_end:
            expiry = maintenance_end
            body = gate.canonical({**json.loads(body), "expiresAt": expiry}) + b"\n"
            digest = gate.sha256(body)
        validate_extension(json.loads(permit_before), json.loads(body), gate._now_ms(), recertify=recertify)
        successor = rebind_boot(boot_plan, str(permit_path), permit_meta["sha256"], digest, source=source)
        successor_states = {**states, "HYPE_TREND_LONG": {**hype, "OrderPermitCurrent": True}}
        boot_next = gate.canonical(successor)
        receipts = RENEWALS
        receipts.mkdir(mode=0o700, exist_ok=True)
        gate.trusted_dir(receipts, 0o700)
        report = receipts / run
        report.mkdir(mode=0o700)
        for name, raw in (("boot.before.json", boot_before), ("permit.before.json", permit_before),
                          ("boot.next.json", boot_next), ("permit.next.json", body)):
            gate.install_exact(report / name, raw, mode=0o400)
        gate.require(verify_precommit_units(boot_plan, recertify=recertify) == states and current_hold_digest(source) == hold
                     and permit_path.read_bytes() == permit_before and boot_path.read_bytes() == boot_before,
                     "H48_RENEWAL_STATE_CHANGED")
        lease.assert_held()
        try:
            restore_one(permit_path, body, permit_meta)
            restore_one(boot_path, boot_next, boot_meta)
            gate.require(permit_path.read_bytes() == body and boot_path.read_bytes() == boot_next
                         and boot.verify_units(successor) == successor_states and current_hold_digest(source) == hold,
                         "H48_RENEWAL_POST_COMMIT_INVALID")
            boot.verify_shared(successor)
            lease.assert_held()
        except BaseException:
            try:
                lease.assert_held()
                for path, previous, replacement, meta in ((boot_path, boot_before, boot_next, boot_meta),
                                                            (permit_path, permit_before, body, permit_meta)):
                    current = path.read_bytes()
                    gate.require(current in (previous, replacement), "H48_RENEWAL_ROLLBACK_CONFLICT")
                    if current == replacement:
                        restore_one(path, previous, meta)
                    gate.require(read_known_file(path, 0) == (meta, previous), "H48_RENEWAL_ROLLBACK_READBACK_INVALID")
            except BaseException as error:
                raise RenewalUnsettled("H48_RENEWAL_ROLLBACK_NEEDS_RECONCILIATION") from error
            raise
    return {"status": "H48_STOP8_EXPIRED_PERMIT_REAUTHORIZED" if recertify else "H48_STOP8_SCOPED_PERMIT_RENEWED",
            "sourceSha": source, "planSha256": plan_hash,
            "permitSha256": digest, "permitExpiresAt": expiry, "bootPlanSha256": gate.sha256(boot_next),
            "killSwitchSha256": hold, "pid": int(hype["MainPID"]), "signedFlat": signed, **ZERO_MUTATIONS}


def verify_orphan_lock(raw, now):
    value = json.loads(raw)
    gate.require(gate.sha256(raw) == ORPHAN_DIGEST and value.get("schema") == "disdex-account-lock/v1"
                 and value.get("accountScope") == "ASTER_FUTURES"
                 and value.get("ownerId") == "STABLE4_ASTER_CAPACITY:" + ORPHAN_RUN
                 and value.get("reservations") == [] and type(value.get("expiresAt")) is int
                 and 0 < value["expiresAt"] < now, "H48_RENEWAL_ORPHAN_IDENTITY_MISMATCH")


def verify_orphan_process_absent():
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = p.read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        if ORPHAN_RUN.encode("ascii") in args:
            gate.require(not any(b"STABLE4_ASTER_CAPACITY:" in arg for arg in args),
                         "H48_RENEWAL_ORPHAN_OWNER_STILL_RUNNING")


def recover_committed_lease(source, plan_hash, goal, run, v4_proof, token):
    inspect_capacity_sources(source, v4_proof)
    hold = current_hold_digest(source)
    # Verify a fresh formal claim with the existing certificate verifier. The
    # resulting in-memory permit is discarded, preserving the committed grant.
    prepare(source, plan_hash, goal, run, hold, token)
    boot_path = boot.INSTALL / "plan.json"
    plan = boot.load_plan(boot_path)
    permit_path = AUTHORITY / f"{source}.order-enable.json"
    previous = RENEWALS / ORPHAN_RUN
    gate.trusted_dir(previous, 0o700)
    for name, target in (("boot.next.json", boot_path), ("permit.next.json", permit_path)):
        evidence = previous / name
        gate.root_immutable(evidence, mode=0o400)
        gate.require(evidence.read_bytes() == target.read_bytes(), "H48_RENEWAL_ORPHAN_COMMIT_EVIDENCE_CHANGED")
    meta, raw = read_known_file(SHARED_LOCK, 1000)
    gate.require(meta is not None and (meta["uid"], meta["gid"], meta["mode"]) == (1000, 1000, 0o600),
                 "H48_RENEWAL_ORPHAN_LOCK_UNTRUSTED")
    verify_orphan_lock(raw, gate._now_ms())
    verify_orphan_process_absent()
    boot.verify_shared(plan)
    boot.verify_units(plan)
    pending_hash = verify_flat_state(source, require_fresh=False)
    signed = [gate._safe_flat_get(gate.RELEASE_ROOT / source) for _ in range(3)]
    gate.require(len({proof["observedAt"] for proof in signed}) == 3
                 and verify_flat_state(source, require_fresh=False) == pending_hash
                 and read_known_file(SHARED_LOCK, 1000) == (meta, raw)
                 and current_hold_digest(source) == hold, "H48_RENEWAL_ORPHAN_RECONCILIATION_CHANGED")
    verify_orphan_process_absent()
    prepare(source, plan_hash, goal, run, hold, token)
    gate.require(read_known_file(SHARED_LOCK, 1000) == (meta, raw), "H48_RENEWAL_ORPHAN_LOCK_CHANGED")
    archive = previous / f"account-lease-recovered-{run}.json"
    gate.require(not archive.exists() and not archive.is_symlink(), "H48_RENEWAL_ORPHAN_ARCHIVE_EXISTS")
    os.rename(SHARED_LOCK, archive)
    os.chown(archive, 0, 0)
    sync_directory(previous)
    sync_directory(SHARED_LOCK.parent)
    gate.require(archive.read_bytes() == raw, "H48_RENEWAL_ORPHAN_ARCHIVE_READBACK_FAILED")
    return {"status": "H48_RENEWAL_ORPHAN_LEASE_ARCHIVED", "sourceSha": source, "signedReads": len(signed),
            "recoveredRun": ORPHAN_RUN, "killSwitchSha256": hold, **ZERO_MUTATIONS}


if __name__ == "__main__":
    try:
        from disdex_owner_approval import acquire_deployment_lock

        args = sys.argv[1:]
        preflight = args[:1] == ["--preflight-current-pair"]
        if preflight:
            args = args[1:]
        maintenance = args[:1] == ["--maintenance"]
        if maintenance:
            args = args[1:]
        recovery = args[:1] == ["--recover-committed-lease"]
        recertify = args[:1] == ["--reauthorize-expired"]
        source, plan, goal, run, proof = args[1:] if recovery or recertify else args
        gate.require(os.geteuid() == 0 and re.fullmatch(r"[0-9]{1,20}", run)
                     and Path(__file__).parent == boot.OPS / "h48-stop8-certificate-staging" / run,
                     "H48_RENEWAL_INVOCATION_INVALID")
        if preflight:
            gate.require(not maintenance and not recovery, "H48_RENEWAL_PREFLIGHT_MODE_INVALID")
            print(json.dumps(preflight_current_pair(source, json.loads(proof), recertify=recertify)), flush=True)
            sys.exit(0)
        token = sys.stdin.buffer.read(16_385)
        gate.require(0 < len(token) <= 16_384, "H48_RENEWAL_TOKEN_INVALID")
        boot.trusted(gate.EXECUTION_LOCK)
        with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
            # Pending exposure reconciliation briefly holds a shared deployment lock.
            acquire_deployment_lock(lock.fileno(), timeout=15)
            arguments = (source, plan, goal, run, json.loads(proof), token)
            end = None
            if maintenance:
                from disdex_h48_stop8_certificate_renewal import maintenance_until

                gate.require(not recovery and not recertify, "H48_MAINTENANCE_EXPIRY_ONLY_REQUIRED")
                end = maintenance_until(source, goal, gate._now_ms())
            if recovery:
                result = recover_committed_lease(*arguments)
            else:
                result = renew(*arguments, recertify=recertify, maintenance_end=end)
            print(json.dumps(result), flush=True)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,130}", reason) else "H48_RENEWAL_TRANSACTION_BLOCKED")
