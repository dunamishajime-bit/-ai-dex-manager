"""Archive only the sealed, expired lease from the rolled-back V4 cutover."""

import json
import os
from pathlib import Path

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import SHARED_LOCK
from disdex_aster_capacity_config_packet import sync_directory
from disdex_aster_capacity_recovery_files import read_known_file
from disdex_stable4_dd_writer_repair import PROOF, digest, root_bytes
from disdex_stable4_live_dd_prepare import BASE, require


PLAN = {
    "schema": "disdex-v4-aborted-cutover-lease/v1",
    "repairRunId": "49621008536",
    "lockSha256": "52a38c857cacbd72b7d5fca8276e9f407761e59657b907227edd60a32f2dfc69",
    "rollbackManifestSha256": "1e241e9a0fefcfb4b11255c3052b4e18b7c57e7b699ed23d8e2ab2b01bc27f36",
    "holdSha256": "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf",
    "bootPlanSha256": "7bb09a1678bdf51e714801e317b84dbb96693197257f40c80595140fcc8b1b39",
    "ddProofSha256": "92399b2eb53312560cd5d65616784ce8eb6b5447db6378e4141be88c599e74b9",
    "previousSourceSha": "8d871a78f3c1632678d833653d3d91b9283b8ce2",
    "stagedSourceSha": "e827bea3f1865967e3871e321a4c3c6b4e60cf37",
    "ordersEnabled": False,
    "changesOrderAuthority": False
}
ZERO = {"ordersEnabled": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


def validate_expired_lease(value, now):
    require(isinstance(value, dict) and value.get("schema") == "disdex-account-lock/v1"
            and value.get("accountScope") == "ASTER_FUTURES"
            and value.get("ownerId") == "STABLE4_ASTER_CAPACITY:" + PLAN["repairRunId"]
            and value.get("reservations") == [] and type(value.get("expiresAt")) is int
            and 0 < value["expiresAt"] < now, "V4_ABORTED_LEASE_INELIGIBLE")


def require_coordinator_absent():
    run_id = PLAN["repairRunId"].encode("ascii")
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = path.read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(not (run_id in args and any(arg.endswith(b"/disdex_v4_budget_repair_live.py")
                                            or b"STABLE4_ASTER_CAPACITY:" in arg for arg in args)),
                "V4_ABORTED_LEASE_COORDINATOR_RUNNING")


def verify_rollback_files(archive):
    before = archive / "before"
    gate.trusted_dir(before, 0o700)
    raw = root_bytes(before / "manifest.json", 0o400)
    require(digest(raw) == PLAN["rollbackManifestSha256"], "V4_ABORTED_ROLLBACK_MANIFEST_CHANGED")
    manifest = json.loads(raw)
    items = manifest["files"]
    require(manifest["schema"] == "disdex-aster-capacity-rollback/v1" and len(items) == 12
            and len({row["path"] for row in items}) == len(items), "V4_ABORTED_ROLLBACK_INVENTORY_INVALID")
    for index, row in enumerate(items):
        expected = row["previous"]
        if expected is not None:
            require(digest(root_bytes(before / f"{index:03d}.bin", 0o400)) == expected["sha256"],
                    "V4_ABORTED_ROLLBACK_BACKUP_CHANGED")
        require(read_known_file(Path(row["path"]), 1000)[0] == expected, "V4_ABORTED_ROLLBACK_FILE_CHANGED")


def archive_aborted_v4_lease(plan, hold_snapshot, run_id, *, preview, reauthorize):
    require(plan == PLAN and gate.RUN_ID_RE.fullmatch(run_id), "V4_ABORTED_LEASE_EXACT_PLAN_REQUIRED")
    archive = boot.OPS / "v4-budget-repair-transactions" / PLAN["repairRunId"]
    gate.trusted_dir(archive, 0o700)
    original = read_known_file(SHARED_LOCK, 1000)
    require(original[0] == {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": PLAN["lockSha256"]},
            "V4_ABORTED_LEASE_FILE_CHANGED")
    validate_expired_lease(json.loads(original[1]), gate._now_ms())

    def witness():
        require_coordinator_absent()
        verify_rollback_files(archive)
        boot_path = boot.INSTALL / "plan.json"
        require(digest(hold_snapshot()[0]) == PLAN["holdSha256"]
                and digest(root_bytes(boot_path, 0o444)) == PLAN["bootPlanSha256"]
                and digest(root_bytes(PROOF, 0o444)) == PLAN["ddProofSha256"], "V4_ABORTED_LEASE_BOUNDARY_CHANGED")
        previous = boot.load_plan(boot_path)
        boot.verify_shared(previous)
        states = boot.inspect_units(previous)
        row = next(item for item in previous["runners"] if item["scope"] == "V12_V4")
        stopped = states["V12_V4"]
        staged = boot.run_state("disdex-v12-v4@" + PLAN["stagedSourceSha"] + ".service")
        require(row["sha"] == PLAN["previousSourceSha"] and stopped["MainPID"] == staged["MainPID"] == "0"
                and stopped["ActiveState"] in {"failed", "inactive"} and staged["ActiveState"] == "inactive",
                "V4_ABORTED_LEASE_RUNNER_CHANGED")
        gate._validate_live_dd_observer(PLAN["stagedSourceSha"], "V4")
        require(read_known_file(SHARED_LOCK, 1000) == original, "V4_ABORTED_LEASE_FILE_CHANGED")

    pending = SHARED_LOCK.with_name("pending-exposure.json")
    previous_pending = read_known_file(pending, 1000)
    witness()
    marks = [gate._safe_flat_get(BASE / PLAN["previousSourceSha"]) for _ in range(3)]
    witness()
    require(len({mark["observedAt"] for mark in marks}) == 3
            and read_known_file(pending, 1000) == previous_pending, "V4_ABORTED_LEASE_RECONCILIATION_CHANGED")
    if not preview:
        reauthorize()
        destination = archive / f"expired-account-lease-{run_id}.json"
        require(not destination.exists() and not destination.is_symlink()
                and read_known_file(SHARED_LOCK, 1000) == original, "V4_ABORTED_LEASE_ARCHIVE_CONFLICT")
        os.rename(SHARED_LOCK, destination)
        os.chown(destination, 0, 0)
        sync_directory(archive)
        sync_directory(SHARED_LOCK.parent)
        require(root_bytes(destination, 0o600) == original[1], "V4_ABORTED_LEASE_ARCHIVE_READBACK")
    status = "V4_ABORTED_LEASE_PREFLIGHT_PASS" if preview else "V4_ABORTED_LEASE_ARCHIVED"
    return {"status": status, "repairRunId": PLAN["repairRunId"], "signedGets": len(marks),
            "rollbackFilesVerified": 12, "holdSha256": PLAN["holdSha256"], **ZERO}
