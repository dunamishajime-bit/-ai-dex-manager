"""Archive the single expired account lease left by the verified V4 rollback."""
import json
import os
from pathlib import Path
import re
import sys

from disdex_aster_capacity_config_packet import sync_directory
from disdex_aster_capacity_recovery_files import read_known_file
from disdex_owner_approval import acquire_deployment_lock
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot


ORIGIN_RUN = "49069105494"
PREDECESSOR = "802717a8986f9207257d8b724539c55c07e499e9"
TARGET = "df6aee89bf0243cef89ee741a53858129a9647ec"
BOOT_SHA = "30e0fc89ef497758c58d00cc28f65a6b12f762cb088c1ea87513d7c4ad77a513"
LOCK_SHA = "36ac126bd3537622f2acba7df47075cffea0b92552b78199dd8cdf1be68fb9cf"
ACCOUNT_LOCK = Path("/var/lib/disdex/shared/account-order.lock")
PENDING = ACCOUNT_LOCK.with_name("pending-exposure.json")
STATE = Path("/var/lib/disdex/v12-v4/orders.json")
CURRENT = boot.OPS / "current-plan.json"
TRANSACTION = boot.OPS / "v4-budget-repair-transactions" / ORIGIN_RUN


def validate_lease(meta, raw, now):
    gate.require(meta and (meta["uid"], meta["gid"], meta["mode"], meta["sha256"]) == (1000, 1000, 0o600, LOCK_SHA),
                 "V4_ORPHAN_LEASE_BYTES_UNVERIFIED")
    lease = json.loads(raw)
    gate.require(lease.get("schema") == "disdex-account-lock/v1" and lease.get("accountScope") == "ASTER_FUTURES"
                 and lease.get("ownerId") == "STABLE4_ASTER_CAPACITY:" + ORIGIN_RUN and lease.get("reservations") == []
                 and type(lease.get("expiresAt")) is int and 0 < lease["expiresAt"] < now,
                 "V4_ORPHAN_LEASE_NOT_EXPIRED_AND_EMPTY")


def verify_failed_process_absent():
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = p.read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        gate.require(ORIGIN_RUN.encode("ascii") not in args, "V4_ORPHAN_ORIGIN_PROCESS_PRESENT")
    state = boot.run_state(f"disdex-v12-v4@{TARGET}.service")
    gate.require(state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0",
                 "V4_ORPHAN_CANDIDATE_IS_ACTIVE")


def verify_rollback():
    gate.trusted_dir(TRANSACTION, 0o700)
    gate.trusted_dir(TRANSACTION / "before", 0o700)
    manifest = TRANSACTION / "before/manifest.json"
    gate.root_immutable(manifest, mode=0o400)
    record = json.loads(manifest.read_bytes())
    gate.require(record.get("schema") == "disdex-aster-capacity-rollback/v1", "V4_ORPHAN_ROLLBACK_SNAPSHOT_INVALID")
    for path in (boot.PINS, CURRENT, STATE):
        expected = [entry["previous"] for entry in record["files"] if entry.get("path") == str(path)]
        gate.require(expected == [read_known_file(path, 1000)[0]] and expected[0] is not None,
                     "V4_ORPHAN_ROLLBACK_READBACK_MISMATCH")


def pending_evidence():
    state, raw = gate.read_json(PENDING)
    gate.require(state.get("schema") == "disdex-pending-exposure/v1" and state.get("accountScope") == "ASTER_FUTURES"
                 and isinstance(state.get("entries"), list)
                 and all(row.get("status") == "RELEASED" for row in state["entries"]),
                 "V4_ORPHAN_PENDING_EXPOSURE_ACTIVE")
    return gate.sha256(raw)


def recover(expected_boot, run):
    plan_path = boot.INSTALL / "plan.json"
    gate.require(expected_boot == BOOT_SHA == gate.sha256(plan_path.read_bytes()), "V4_ORPHAN_BOOT_PLAN_CHANGED")
    plan = boot.load_plan(plan_path)
    current = [row for row in plan["runners"] if row["scope"] == "V12_V4"]
    gate.require(len(current) == 1 and current[0]["sha"] == PREDECESSOR, "V4_ORPHAN_PIN_CHANGED")
    boot.verify_shared(plan)
    states = boot.verify_units(plan)
    gate.require(all(s["ActiveState"] == "active" and s["SubState"] == "running" for s in states.values()),
                 "V4_ORPHAN_ROLLBACK_RUNNER_NOT_READY")
    lease = read_known_file(ACCOUNT_LOCK, 1000)
    validate_lease(*lease, gate._now_ms())
    verify_failed_process_absent()
    verify_rollback()
    pending = pending_evidence()
    signed = [gate._safe_flat_get(gate.RELEASE_ROOT / PREDECESSOR) for _ in range(3)]
    gate.require(len({r["observedAt"] for r in signed}) == 3 and pending_evidence() == pending
                 and boot.verify_units(plan) == states and gate.sha256(plan_path.read_bytes()) == expected_boot,
                 "V4_ORPHAN_SIGNED_RECONCILIATION_CHANGED")
    boot.verify_shared(plan)
    verify_failed_process_absent()
    verify_rollback()
    gate.require(read_known_file(ACCOUNT_LOCK, 1000) == lease, "V4_ORPHAN_LEASE_CHANGED")
    archive = TRANSACTION / f"expired-account-lease-{run}.json"
    gate.require(not archive.exists() and not archive.is_symlink(), "V4_ORPHAN_ARCHIVE_ALREADY_EXISTS")
    os.rename(ACCOUNT_LOCK, archive)
    os.chown(archive, 0, 0)
    sync_directory(TRANSACTION)
    sync_directory(ACCOUNT_LOCK.parent)
    gate.require(archive.read_bytes() == lease[1], "V4_ORPHAN_ARCHIVE_READBACK_FAILED")
    return {"status": "V4_FAILED_CUTOVER_LEASE_ARCHIVED", "recoveredRun": ORIGIN_RUN, "runtimeSha": PREDECESSOR,
            "signedFlatReads": [r["observedAt"] for r in signed], "bootPlanSha256": expected_boot,
            "holdSha256": plan["holdSha256"], "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


if __name__ == "__main__":
    try:
        expected_boot, run = sys.argv[1:]
        gate.require(os.geteuid() == 0 and re.fullmatch(r"[0-9]{1,20}", run), "V4_ORPHAN_ROOT_INVOCATION_INVALID")
        gate.trusted_dir(Path(__file__).resolve().parent, 0o700)
        boot.trusted(gate.EXECUTION_LOCK)
        with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
            acquire_deployment_lock(lock.fileno(), timeout=15)
            print(json.dumps(recover(expected_boot, run), sort_keys=True), flush=True)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,125}", reason) else "V4_ORPHAN_RECOVERY_BLOCKED")
