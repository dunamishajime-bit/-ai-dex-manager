"""Archive the expired IDLE deployment lease while preserving V4's owned STOP."""
import json
import os
from decimal import Decimal
from pathlib import Path
import re
import sys

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import SHARED_LOCK
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_current_plan import CURRENT_PLAN
from disdex_aster_capacity_recovery_files import read_known_file
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_budget_repair_live import BOOT_PATH, COUNTERS, HOLD, authorize, emit, read_token

MODE = "archive-idle-aborted-lease"
READY = "IDLE_ABORTED_LEASE_READY_FOR_SIGNATURE"
STATUS = "IDLE_ABORTED_LEASE_ARCHIVED"
EXECUTOR = "disdex_idle_aborted_lease_archive.py"
PLAN_ROOT = Path("docs/implementation/idle-aborted-lease-archive")
FAILED_RUN = "48391983964"
SOURCE = "feb2a1de035ec3f504049398876c28ccef6136f4"
RELEASE = gate.RELEASE_ROOT / SOURCE
OWNER = "STABLE4_ASTER_CAPACITY:" + FAILED_RUN
IDLE_SHA = "8496943e5a50c091c98b01f41e61b2517ecb8fd0"
MARKER = gate.PERMIT_ROOT / "bundles" / "28b026a3077a3154ddc4508288b7e855b5dc921d9fc51cb8fda7f5d0b9609ad4.active.json"
LEDGER = Path("/var/lib/disdex/v12-v4/orders.json")
STOP_CLIENT_ID = "v12-v4-51f894ebca1eeef5ecba0f9a815e"
ARCHIVE = boot.OPS / "v52-coordinator-recovery-archive-v1"


def validate_lease(meta, raw, plan, now):
    gate.require(meta and meta["sha256"] == plan["leaseSha256"] and meta["uid"] == meta["gid"] == 1000
                 and meta["mode"] == 0o600 and raw, "IDLE_ABORTED_LEASE_BYTES_CHANGED")
    entry = json.loads(raw)
    gate.require(entry.get("schema") == "disdex-account-lock/v1" and entry.get("ownerId") == OWNER
                 and entry.get("accountScope") == "ASTER_FUTURES" and entry.get("reservations") == []
                 and type(entry.get("expiresAt")) is int and entry["expiresAt"] == plan["expiresAt"] <= now,
                 "IDLE_ABORTED_LEASE_NOT_ELIGIBLE")


def verify_inventory(document, venue):
    gate.require(document["schema"] == 2 and document["releaseSha"] == SOURCE, "IDLE_ABORTED_V4_LEDGER_INVALID")
    legs = [row for row in document["state"]["legs"].values()
            if row["qty"] != 0 or row["status"] not in ("CLOSED", "CANCELLED")]
    intents = [row for row in document["intents"].values() if row["stage"] != "TERMINAL"]
    protections = [row for row in document["protections"].values() if row["phase"] != "CLOSED"]
    gate.require(len(legs) == len(intents) == len(protections) == 1, "IDLE_ABORTED_V4_OWNERSHIP_UNCERTAIN")
    leg, intent, stop = legs[0], intents[0], protections[0]
    gate.require(leg["qty"] == stop["protectedQty"] == 0.4 and leg["status"] == "OPEN"
                 and leg["candidate"]["symbol"] == "AAVEUSDT" and leg["candidate"]["effectiveSide"] == "SHORT"
                 and leg["id"] == stop["legId"] == intent["legId"] and intent["stage"] == "ACKNOWLEDGED"
                 and stop["phase"] == "STOP_CONFIRMED" and intent["action"] == "STOP"
                 and stop["stopClientOrderId"] == intent["clientOrderId"] == STOP_CLIENT_ID,
                 "IDLE_ABORTED_V4_STOP_NOT_OWNED")
    positions, orders = venue["positions"], venue["openOrders"]
    if positions == [] and orders == []:
        return 0
    gate.require(len(positions) == len(orders) == 1, "IDLE_ABORTED_VENUE_INVENTORY_UNCERTAIN")
    position, order = positions[0], orders[0]
    gate.require(position["symbol"] == order["symbol"] == "AAVEUSDT" and position["positionSide"] == "BOTH"
                 and Decimal(str(position["positionAmt"])) == Decimal("-0.4")
                 and order["clientOrderId"] == STOP_CLIENT_ID and order["type"] == "STOP_MARKET"
                 and order["side"] == "BUY" and order["status"] == "NEW" and order["reduceOnly"] is True
                 and Decimal(str(order["origQty"])) == Decimal("0.4")
                 and Decimal(str(order["executedQty"])) == 0, "IDLE_ABORTED_V4_STOP_NOT_CONFIRMED")
    return 1


def require_owner_absent():
    needle = FAILED_RUN.encode()
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            fields = (process / "cmdline").read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        scripts = (b"STABLE4_ASTER_CAPACITY:", b"disdex_q102_guard_cutover.py")
        gate.require(not (needle in fields and any(any(script in f for script in scripts) for f in fields)),
                     "IDLE_ABORTED_LEASE_COORDINATOR_ALIVE")


def check_state(plan):
    for path, key in ((BOOT_PATH, "bootSha256"), (boot.PINS, "pinsSha256"), (CURRENT_PLAN, "currentPlanSha256")):
        boot.trusted(path)
        gate.require(gate.sha256(path.read_bytes()) == plan[key], "IDLE_ABORTED_STAGE_CHANGED")
    gate.require(not MARKER.exists() and not MARKER.is_symlink(), "IDLE_ABORTED_AUTHORITY_PRESENT")
    cfg = boot.load_plan(BOOT_PATH)
    gate.require(cfg["holdSha256"] == HOLD, "IDLE_ABORTED_HOLD_CHANGED")
    boot.verify_shared(cfg)
    require_owner_absent()
    before = next(row for row in cfg["runners"] if row["scope"] == "IDLE_PRIORITY_SHORT")
    v4 = next(row for row in cfg["runners"] if row["scope"] == "V12_V4")
    old = boot.run_state(before["unit"])
    candidate = boot.run_state(before["unit"].replace(before["sha"], IDLE_SHA))
    owner = boot.run_state(v4["unit"])
    gate.require(old["MainPID"] == "0" and old["ActiveState"] == "inactive" and old["LoadState"] == "masked"
                 and candidate["ActiveState"] == owner["ActiveState"] == "active"
                 and int(candidate["MainPID"]) > 0 and int(owner["MainPID"]) > 0 and v4["sha"] == SOURCE
                 and owner["WorkingDirectory"] == str(RELEASE)
                 and candidate["WorkingDirectory"] == str(gate.RELEASE_ROOT / IDLE_SHA),
                 "IDLE_ABORTED_PROCESS_TOPOLOGY_CHANGED")
    meta, raw = read_known_file(SHARED_LOCK, 1000)
    validate_lease(meta, raw, plan, gate._now_ms())
    ledger_meta, ledger_raw = read_known_file(LEDGER, 1000)
    gate.require(ledger_meta and ledger_raw, "IDLE_ABORTED_V4_LEDGER_MISSING")
    return meta, raw, ledger_raw, candidate["MainPID"], owner["MainPID"]


def archive_exact(plan, run, bind_signature):
    initial = check_state(plan)
    document = json.loads(initial[2])
    witnesses = [gate._signed_account_get(RELEASE) for _ in range(3)]
    stamps = {row["observedAt"] for row in witnesses}
    verified = {verify_inventory(document, row) for row in witnesses}
    gate.require(len(verified) == 1 and len(stamps) == 3 and 0 <= gate._now_ms() - min(stamps) <= 120_000,
                 "IDLE_ABORTED_VENUE_CHANGED")
    gate.require(check_state(plan) == initial, "IDLE_ABORTED_STATE_CHANGED")
    bind_signature()
    gate.require(check_state(plan) == initial and 0 <= gate._now_ms() - min(stamps) <= 120_000,
                 "IDLE_ABORTED_STATE_CHANGED")
    gate.trusted_dir(ARCHIVE, 0o700)
    target = ARCHIVE / ("idle-coordinator-" + FAILED_RUN + "-" + run + ".json")
    gate.require(not target.exists() and not target.is_symlink(), "IDLE_ABORTED_LEASE_ARCHIVE_EXISTS")
    os.rename(SHARED_LOCK, target)
    sync_directory(ARCHIVE)
    sync_directory(SHARED_LOCK.parent)
    gate.require(read_known_file(target, 1000) == initial[:2], "IDLE_ABORTED_ARCHIVE_MISMATCH")
    protected = verified.pop()
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=False, positions=protected, openOrders=protected,
         protectionVerified=True, signedReads=3, expiredRun=FAILED_RUN, archivedLeaseSha256=initial[0]["sha256"],
         holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode == MODE and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(x) for x in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "IDLE_ABORTED_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-idle-aborted-lease/v1" and plan.get("operation") == MODE
                 and plan.get("ordersEnabled") is False and plan.get("sourceSha") == SOURCE
                 and plan.get("failedRun") == FAILED_RUN and plan.get("killSwitchSha256") == HOLD
                 and EXECUTOR in plan["executorsSha256"], "IDLE_ABORTED_PLAN_INVALID")
    for key in ("bootSha256", "pinsSha256", "currentPlanSha256", "leaseSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "IDLE_ABORTED_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest, "IDLE_ABORTED_EXECUTOR_CHANGED")
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as guard:
        acquire_deployment_lock(guard.fileno())

        def bind_signature():
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(), candidate, run, ci, campaign, gate.sha256(raw), consume=True, orders_enabled=False)

        archive_exact(plan, run, bind_signature)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,125}", reason)
                 else "IDLE_ABORTED_LEASE_BLOCKED_" + type(error).__name__.upper())
