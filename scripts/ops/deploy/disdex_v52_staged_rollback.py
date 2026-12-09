"""Restore the exact V52 predecessor from a signed, uncommitted cutover snapshot."""
import json
import os
from pathlib import Path
import re
import sys

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files
from disdex_h48_stop8_permit_renewal import RenewalUnsettled
from disdex_owner_approval import acquire_deployment_lock
from disdex_stable4_dd30_monitor_cutover import CURRENT_PLAN
from disdex_v4_budget_repair_live import COUNTERS, active, authorize, emit, quiescent, read_token
from disdex_v52_orphan_lease_recovery import BOOT_PATH, FAILED_RUN, HOLD, MARKER, RELEASE, SOURCE, require_owner_absent


MODE = "restore-v52-staged-predecessor"
READY = "V52_STAGED_ROLLBACK_READY_FOR_SIGNATURE"
STATUS = "V52_STAGED_PREDECESSOR_RESTORED"
EXECUTOR = "disdex_v52_staged_rollback.py"
PLAN_ROOT = Path("docs/implementation/v52-staged-rollback")
OLD = "6d3fbf99077bddbf7b427c148140cde431217889"
STAGED = "b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba"
STEM = "disdex-v52-aster-only@"
OLD_UNIT, NEW_UNIT = (STEM + sha + ".service" for sha in (OLD, STAGED))
SYSTEMD = Path("/etc/systemd/system")
MASK = SYSTEMD / OLD_UNIT
STATE = Path("/var/lib/disdex/v52-aster-only/runner-live.json")
SNAPSHOT = boot.OPS / "v52-guard-cutover" / FAILED_RUN / "before"
ARCHIVE = boot.OPS / "v52-staged-rollback"
PATHS = sorted([boot.PINS, MASK, CURRENT_PLAN, BOOT_PATH, STATE])
ARTIFACTS = (
    gate.PERMIT_ROOT / "V52" / (STAGED + ".env"),
    gate.PERMIT_ROOT / "V52" / (STAGED + ".order-enable.json"),
    SYSTEMD / NEW_UNIT,
    SYSTEMD / (NEW_UNIT + ".d") / "zz-stable4-dd30-monitor-only.conf",
    SYSTEMD / (NEW_UNIT + ".d") / "zzzzzzzzzz-runner-scoped-order-enable.conf",
)


def require_flat_state(path, expected_sha):
    metadata, raw = read_known_file(path, 1000)
    state = json.loads(raw)
    gate.require(metadata["uid"] == metadata["gid"] == 1000 and metadata["mode"] == 0o600
                 and state.get("schemaVersion") == 3 and state.get("runtimeCommitSha") == expected_sha
                 and isinstance(state.get("positions"), dict) and not state["positions"]
                 and not any(state.get(k) for k in ("pending", "pendingOrder", "manualReview", "operatorReviewRequired")),
                 "V52_STAGED_ROLLBACK_LOCAL_NOT_FLAT")
    return metadata, raw


def check_snapshot(plan):
    data = immutable_bytes(SNAPSHOT / "manifest.json", 0o400)
    gate.require(gate.sha256(data) == plan["snapshotSha256"], "V52_STAGED_ROLLBACK_SNAPSHOT_CHANGED")
    doc = json.loads(data)
    rows = doc["files"]
    gate.require(doc["schema"] == "disdex-aster-capacity-rollback/v1"
                 and [row["path"] for row in rows] == [p.as_posix() for p in PATHS],
                 "V52_STAGED_ROLLBACK_SNAPSHOT_SCOPE_CHANGED")
    for i, row in enumerate(rows):
        content = immutable_bytes(SNAPSHOT / f"{i:03d}.bin", 0o400)
        gate.require(gate.sha256(content) == row["previous"]["sha256"], "V52_STAGED_ROLLBACK_SNAPSHOT_BYTES_CHANGED")
    return {Path(row["path"]): row["previous"] for row in rows}


def check_protection(plan, *, staged):
    require_owner_absent()
    gate.require(gate.sha256(immutable_bytes(BOOT_PATH, 0o444)) == plan["bootSha256"]
                 and not MARKER.exists() and not MARKER.is_symlink(),
                 "V52_STAGED_ROLLBACK_AUTHORITY_CHANGED")
    cfg = boot.load_plan(BOOT_PATH)
    gate.require(cfg["holdSha256"] == HOLD and boot.sysctl("is-enabled", boot.BOOT_UNIT) == "enabled",
                 "V52_STAGED_ROLLBACK_HOLD_CHANGED")
    boot.verify_shared(cfg)
    gate.require(not any(row.get("scope") == "V52" and row["sha"] != OLD for row in cfg["runners"]),
                 "V52_STAGED_ROLLBACK_BOOT_PREDECESSOR_CHANGED")
    expected = {NEW_UNIT} if staged else set()
    actual = {line.split()[0] for line in boot.sysctl("list-units", "--plain", "--no-legend",
             "--state=active,activating,reloading,deactivating", STEM + "*.service").splitlines() if line.split()}
    gate.require(actual == expected and quiescent(OLD_UNIT), "V52_STAGED_ROLLBACK_EXCLUSION_INVALID")
    if staged:
        gate.require(active(boot.run_state(NEW_UNIT)) and MASK.is_symlink() and os.readlink(MASK) == "/dev/null",
                     "V52_STAGED_ROLLBACK_MASK_OR_UNIT_CHANGED")
    return cfg


def staged_bytes(plan):
    metadata = {}
    for path, key in ((boot.PINS, "stagedPinsSha256"), (CURRENT_PLAN, "stagedCurrentSha256")):
        current, raw = read_known_file(path, 0)
        gate.require(current and current["sha256"] == plan[key], "V52_STAGED_ROLLBACK_POINTER_CHANGED")
        metadata[path] = current
    gate.require(plan["artifactsSha256"].keys() == {str(path) for path in ARTIFACTS}, "V52_STAGED_ROLLBACK_ARTIFACT_SCOPE")
    for path in ARTIFACTS:
        gate.require(gate.sha256(immutable_bytes(path, 0o444)) == plan["artifactsSha256"][str(path)],
                     "V52_STAGED_ROLLBACK_ARTIFACT_CHANGED")
    return metadata


def finish(plan, run, grant):
    previous = check_snapshot(plan)
    with account_lease(SOURCE, run) as lease:
        changed = False
        try:
            cfg = check_protection(plan, staged=True)
            expected = staged_bytes(plan)
            require_flat_state(STATE, STAGED)
            gate._safe_flat_get(RELEASE)
            lease.assert_held()
            grant()
            guard_cfg = check_protection(plan, staged=True)
            gate.require(guard_cfg == cfg and staged_bytes(plan) == expected, "V52_STAGED_ROLLBACK_STAGE_CHANGED")
            lease.assert_held()
            changed = True
            boot.sysctl("stop", NEW_UNIT)
            check_protection(plan, staged=False)
            state_meta, _ = require_flat_state(STATE, STAGED)
            ARCHIVE.mkdir(mode=0o700, exist_ok=True)
            gate.trusted_dir(ARCHIVE, 0o700)
            archive = ARCHIVE / run
            digest = capture_known_files(archive, [*ARTIFACTS, STATE], 1000)
            gate.require(MASK.is_symlink() and os.readlink(MASK) == "/dev/null", "V52_STAGED_ROLLBACK_MASK_CHANGED")
            expected.update({STATE: state_meta, BOOT_PATH: previous[BOOT_PATH], MASK: None})
            lease.assert_held()
            MASK.unlink()
            restore_known_files(SNAPSHOT, PATHS, plan["snapshotSha256"], expected, 1000)
            require_flat_state(STATE, OLD)
            for i, path in enumerate(ARTIFACTS):
                raw = immutable_bytes(path, 0o444)
                backup = immutable_bytes(archive / f"{i:03d}.bin", 0o400)
                gate.require(raw == backup and gate.sha256(raw) == plan["artifactsSha256"][str(path)],
                             "V52_STAGED_ROLLBACK_ARTIFACT_CHANGED")
                path.unlink()
                sync_directory(path.parent)
            boot.sysctl("daemon-reload")
            states = boot.verify_units(cfg)
            gate.require(states["V52"]["OrderPermitCurrent"] and quiescent(NEW_UNIT),
                         "V52_STAGED_ROLLBACK_PREVIOUS_NOT_READY")
            lease.assert_held()
            boot.sysctl("start", OLD_UNIT)
            gate.require(quiescent(NEW_UNIT) and active(boot.run_state(OLD_UNIT))
                         and boot.verify_units(cfg)["V52"]["OrderPermitCurrent"],
                         "V52_STAGED_ROLLBACK_PREVIOUS_START_FAILED")
            boot.verify_shared(cfg)
            lease.release()
        except BaseException as error:
            if changed:
                raise RenewalUnsettled("V52_STAGED_ROLLBACK_REQUIRES_READBACK") from error
            lease.release()
            raise
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=False, priorV52Sha=OLD, abandonedV52Sha=STAGED,
         expiredRun=FAILED_RUN, signedReads=1, positions=0, openOrders=0, archivedStageSha256=digest,
         holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode == MODE and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(x) for x in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V52_STAGED_ROLLBACK_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v52-staged-rollback/v1" and plan.get("operation") == MODE
                 and plan.get("ordersEnabled") is False and plan.get("sourceSha") == SOURCE
                 and plan.get("failedRun") == FAILED_RUN and plan.get("killSwitchSha256") == HOLD
                 and EXECUTOR in plan["executorsSha256"], "V52_STAGED_ROLLBACK_PLAN_INVALID")
    for key in ("bootSha256", "snapshotSha256", "stagedCurrentSha256", "stagedPinsSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V52_STAGED_ROLLBACK_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest, "V52_STAGED_ROLLBACK_EXECUTOR_CHANGED")
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as guard:
        acquire_deployment_lock(guard.fileno())

        def grant():
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(), candidate, run, ci, campaign, gate.sha256(raw), consume=True, orders_enabled=False)

        finish(plan, run, grant)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,125}", reason)
                 else "V52_STAGED_ROLLBACK_BLOCKED_" + type(error).__name__.upper())
