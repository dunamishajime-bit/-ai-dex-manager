"""Archive only the expired coordinator lease left by V52 Run 48380309868."""
import json
import os
from pathlib import Path
import re
import sys

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import SHARED_LOCK
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_recovery_files import read_known_file
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_aave_unsent_reconcile import BOOT_PATH, HOLD, RELEASE, SOURCE
from disdex_v4_budget_repair_live import COUNTERS, authorize, emit, read_token


MODE = "archive-v52-orphan-lease"
READY = "V52_ORPHAN_LEASE_READY_FOR_SIGNATURE"
STATUS = "V52_ORPHAN_LEASE_ARCHIVED"
EXECUTOR = "disdex_v52_orphan_lease_recovery.py"
PLAN_ROOT = Path("docs/implementation/v52-orphan-lease-recovery")
FAILED_RUN = "48380309868"
OWNER = "STABLE4_ASTER_CAPACITY:" + FAILED_RUN
MARKER = gate.PERMIT_ROOT / "bundles" / "efaea8c762fc0d82d49aa0c57cfb479073b0583e5d22e6ed7e6d9fa82cc14a4b.active.json"
ARCHIVE = SHARED_LOCK.parent / "v52-coordinator-recovery-archive-v1"


def validate_lease(meta, raw, plan, now):
    gate.require(meta and meta["sha256"] == plan["leaseSha256"] and meta["uid"] == meta["gid"] == 1000
                 and meta["mode"] == 0o600 and raw, "V52_ORPHAN_LEASE_BYTES_CHANGED")
    entry = json.loads(raw)
    gate.require(entry.get("schema") == "disdex-account-lock/v1" and entry.get("ownerId") == OWNER
                 and entry.get("accountScope") == "ASTER_FUTURES"
                 and type(entry.get("expiresAt")) is int and entry["expiresAt"] == plan["expiresAt"] <= now
                 and entry.get("reservations") == [], "V52_ORPHAN_LEASE_NOT_ELIGIBLE")


def require_owner_absent():
    needle = FAILED_RUN.encode()
    markers = (b"STABLE4_ASTER_CAPACITY:", b"disdex_q102_guard_cutover.py")
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            fields = (process / "cmdline").read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        gate.require(not (needle in fields and any(any(marker in f for marker in markers) for f in fields)),
                     "V52_ORPHAN_LEASE_COORDINATOR_ALIVE")


def check_state(plan):
    gate.require(gate.sha256(immutable_bytes(BOOT_PATH, 0o444)) == plan["bootSha256"]
                 and not MARKER.exists() and not MARKER.is_symlink(), "V52_ORPHAN_LEASE_STAGE_CHANGED")
    cfg = boot.load_plan(BOOT_PATH)
    gate.require(cfg["holdSha256"] == HOLD, "V52_ORPHAN_LEASE_HOLD_CHANGED")
    boot.verify_shared(cfg)
    require_owner_absent()
    meta, raw = read_known_file(SHARED_LOCK, 1000)
    validate_lease(meta, raw, plan, gate._now_ms())
    return meta, raw


def archive_exact(plan, run, bind_signature):
    initial = check_state(plan)
    reads = [gate._safe_flat_get(RELEASE) for _ in range(3)]
    stamps = {row["observedAt"] for row in reads}
    gate.require(len(stamps) == 3 and all(row["positions"] == row["orders"] == 0 for row in reads)
                 and 0 <= gate._now_ms() - max(stamps) <= 120_000, "V52_ORPHAN_LEASE_FLATNESS_NOT_PROVEN")
    gate.require(check_state(plan) == initial, "V52_ORPHAN_LEASE_BYTES_CHANGED")
    bind_signature()
    gate.require(check_state(plan) == initial, "V52_ORPHAN_LEASE_BYTES_CHANGED")
    ARCHIVE.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(ARCHIVE, 0o700)
    target = ARCHIVE / ("v52-coordinator-" + FAILED_RUN + "-" + run + ".json")
    gate.require(not target.exists() and not target.is_symlink(), "V52_ORPHAN_LEASE_ARCHIVE_EXISTS")
    # The account lock never admits a lease while the orphan file exists.
    # The deployment lock serializes all authorized archive operations.
    os.rename(SHARED_LOCK, target)
    sync_directory(ARCHIVE)
    sync_directory(SHARED_LOCK.parent)
    gate.require(read_known_file(target, 1000) == initial, "V52_ORPHAN_LEASE_ARCHIVE_MISMATCH")
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=False, positions=0, openOrders=0, signedReads=3,
         expiredRun=FAILED_RUN, archivedLeaseSha256=initial[0]["sha256"], holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode == MODE and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(x) for x in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V52_ORPHAN_LEASE_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v52-orphan-lease-recovery/v1" and plan.get("operation") == MODE
                 and plan.get("ordersEnabled") is False and plan.get("sourceSha") == SOURCE
                 and plan.get("failedRun") == FAILED_RUN and plan.get("killSwitchSha256") == HOLD
                 and EXECUTOR in plan["executorsSha256"], "V52_ORPHAN_LEASE_PLAN_INVALID")
    for key in ("bootSha256", "leaseSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V52_ORPHAN_LEASE_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest, "V52_ORPHAN_LEASE_EXECUTOR_CHANGED")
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
                 else "V52_ORPHAN_LEASE_BLOCKED_" + type(error).__name__.upper())
