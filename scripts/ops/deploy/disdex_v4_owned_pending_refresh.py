"""Refresh only the pending freshness timestamp after signed ownership proof."""
import json
import os
from pathlib import Path
import re
import sys

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_h48_stop8_permit_renewal import renewal_lease
from disdex_idle_aborted_lease_archive import FAILED_RUN
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_aave_unsent_reconcile import BOOT_PATH, HOLD, SOURCE, UNIT
from disdex_v4_owned_protection_recovery import inspect_topology, verify_inventory_read
from disdex_v4_budget_repair_live import COUNTERS, authorize, emit, quiescent, read_token

MODE = "refresh-v4-owned-pending"
READY = "V4_OWNED_PENDING_READY_FOR_SIGNATURE"
STATUS = "V4_OWNED_PENDING_REFRESHED"
EXECUTOR = "disdex_v4_owned_pending_refresh.py"
PLAN_ROOT = Path("docs/implementation/v4-owned-pending-refresh")
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")
MAINTENANCE = boot.OPS / "pending-maintenance"
RECEIPT = MAINTENANCE / "committed/e6afd90883544bbe9d3a6bf9e13614fa9737c65a.json"
RESULTS = MAINTENANCE / "results"


def refresh_contents(raw, verified_at):
    current = json.loads(raw)
    gate.require(current.get("schema") == "disdex-pending-exposure/v1" and current.get("accountScope") == "ASTER_FUTURES"
                 and isinstance(current.get("entries"), list) and all(row.get("status") == "RELEASED" for row in current["entries"])
                 and type(current.get("updatedAt")) is int and 0 < current["updatedAt"] < verified_at,
                 "V4_OWNED_PENDING_REGISTRY_NOT_PROVEN")
    result = {**current, "updatedAt": verified_at}
    return (json.dumps(result, ensure_ascii=True, indent=2)+"\n").encode()


def verify_baseline(plan, cfg):
    boot.verify_shared(cfg)
    inspect_topology(cfg, plan)
    gate.require(cfg["holdSha256"] == HOLD and quiescent(UNIT), "V4_OWNED_PENDING_RUNTIME_CHANGED")
    boot.trusted(RECEIPT)
    gate.require(not (MAINTENANCE / "revoked").exists() and not (MAINTENANCE / "revoked").is_symlink()
                 and gate.sha256(RECEIPT.read_bytes()) == plan["receiptSha256"], "V4_OWNED_PENDING_MAINTENANCE_AUTHORITY_CHANGED")
    meta, raw = read_known_file(PENDING, 1000)
    gate.require(meta and raw and meta["uid"] == meta["gid"] == 1000 and meta["mode"] == 0o600
                 and meta["sha256"] == plan["pendingSha256"], "V4_OWNED_PENDING_REGISTRY_CHANGED")
    return meta, raw


def apply_refresh(plan, cfg, run, bind):
    gate.trusted_dir(RESULTS, 0o700)
    backup = RESULTS / ("verified-v4-pending-before-" + run + ".json")
    gate.require(not backup.exists() and not backup.is_symlink(), "V4_OWNED_PENDING_BACKUP_EXISTS")
    with renewal_lease(run) as lease:
        meta, prior = verify_baseline(plan, cfg)
        protected = verify_inventory_read(3)
        verified_at = gate._now_ms()
        contents = refresh_contents(prior, verified_at)
        lease.assert_held()
        bind()
        gate.require(0 <= gate._now_ms() - verified_at <= 30_000 and verify_baseline(plan, cfg) == (meta, prior),
                     "V4_OWNED_PENDING_REGISTRY_CHANGED")
        gate.install_exact(backup, prior, mode=0o400)
        lease.assert_held()
        gate.require(read_known_file(PENDING, 1000) == (meta, prior), "V4_OWNED_PENDING_REGISTRY_CHANGED")
        restore_one(PENDING, contents, meta)
        after_meta, after = read_known_file(PENDING, 1000)
        gate.require(after_meta == {**meta,"sha256":gate.sha256(contents)} and after == contents
                     and gate.sha256(backup.read_bytes()) == meta["sha256"], "V4_OWNED_PENDING_READBACK_CHANGED")
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=False, positions=protected, openOrders=protected,
         protectionVerified=True, signedReads=3, expiredRun=FAILED_RUN, priorUpdatedAt=json.loads(prior)["updatedAt"],
         verifiedAt=verified_at, priorSha256=meta["sha256"], currentSha256=after_meta["sha256"], holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode == MODE and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(x) for x in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V4_OWNED_PENDING_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v4-owned-pending-refresh/v1" and plan.get("operation") == MODE
                 and plan.get("ordersEnabled") is False and plan.get("sourceSha") == SOURCE
                 and plan.get("killSwitchSha256") == HOLD and plan.get("failedRun") == FAILED_RUN
                 and EXECUTOR in plan["executorsSha256"], "V4_OWNED_PENDING_PLAN_INVALID")
    for key in ("bootSha256","pinsSha256","currentPlanSha256","pendingSha256","receiptSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V4_OWNED_PENDING_PLAN_INVALID")
    for name,digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py",name)
                     and gate.sha256(immutable_bytes(stage/name,0o400)) == digest, "V4_OWNED_PENDING_EXECUTOR_CHANGED")
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock,os.O_RDONLY|os.O_NOFOLLOW),"rb") as serial:
        acquire_deployment_lock(serial.fileno())
        gate.require(gate.sha256(immutable_bytes(BOOT_PATH,0o444)) == plan["bootSha256"], "V4_OWNED_PENDING_BOOT_CHANGED")
        cfg = boot.load_plan(BOOT_PATH)
        def bind():
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(),candidate,run,ci,campaign,gate.sha256(raw),consume=True,orders_enabled=False)
        apply_refresh(plan,cfg,run,bind)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        reason=str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,125}",reason)
                 else "V4_OWNED_PENDING_BLOCKED_"+type(error).__name__.upper())
