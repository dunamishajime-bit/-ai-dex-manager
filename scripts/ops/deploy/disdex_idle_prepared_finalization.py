"""Finalize the sealed, unarmed IDLE stage using fresh exact Owner authority."""
from copy import deepcopy
import json
import os
from pathlib import Path
import time

from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_one
from disdex_h48_stop8_permit_renewal import RenewalUnsettled
import disdex_stable4_pinned_boot_restore as boot
from disdex_q102_guard_cutover import (
    BOOT_PATH, BUNDLE_GOAL, HOLD, IDLE_CERTS, IDLE_SCOPE, V4, compile_scope,
    current_plan, gate, read_plan_artifact, source_row, verify_scope_namespace,
)

SCOPE = IDLE_SCOPE
PRIOR_RUN = "48391983964"
BEFORE = boot.OPS / "idle-guard-cutover" / PRIOR_RUN / "before"
ORIGINAL = "28b026a3077a3154ddc4508288b7e855b5dc921d9fc51cb8fda7f5d0b9609ad4"


def archived_predecessor(snapshot_sha, original):
    manifest = immutable_bytes(BEFORE / "manifest.json", 0o400)
    gate.require(gate.sha256(manifest) == snapshot_sha, "IDLE_PREPARED_ARCHIVE_CHANGED")
    doc = json.loads(manifest)
    gate.require(doc["schema"] == "disdex-aster-capacity-rollback/v1", "IDLE_PREPARED_ARCHIVE_FORMAT")
    saved = {}
    expected = {
        boot.PINS: original["pinsSha256"],
        current_plan.CURRENT_PLAN: original["currentPlanSha256"],
        BOOT_PATH: original["bootSha256"],
    }
    seen = set()
    for i, row in enumerate(doc["files"]):
        path = Path(row["path"])
        gate.require(path not in seen, "IDLE_PREPARED_ARCHIVE_DUPLICATE")
        seen.add(path)
        if path in expected:
            previous = row["previous"]
            data = immutable_bytes(BEFORE / f"{i:03d}.bin", 0o400)
            gate.require(gate.sha256(data) == previous["sha256"] == expected[path],
                         "IDLE_PREPARED_ARCHIVE_FILE_CHANGED")
            saved[path] = data
    gate.require(saved.keys() == expected.keys(), "IDLE_PREPARED_ARCHIVE_INCOMPLETE")
    return saved


def without_marker(plan, marker):
    result = deepcopy(plan)
    row = source_row(result["runners"], SCOPE)
    gate.require(sum(name == str(marker) for name, _ in row["artifacts"]) == 1,
                 "IDLE_PREPARED_MARKER_ARTIFACT_INVALID")
    row["artifacts"] = [[name, digest] for name, digest in row["artifacts"] if name != str(marker)]
    return result


def assert_current_scope(plan):
    approved = plan["preparedIdle"]
    original = approved["originalPlan"]
    source = plan["sourceSha"]
    gate.require(approved["runId"] == PRIOR_RUN and gate.sha256(gate.canonical(original) + b"\n") == ORIGINAL,
                 "IDLE_PREPARED_ORIGINAL_PLAN_CHANGED")
    now = gate._now_ms()
    current = {}
    for path, field in ((BOOT_PATH, "bootSha256"), (boot.PINS, "pinsSha256"),
                        (current_plan.CURRENT_PLAN, "currentPlanSha256")):
        meta, raw = read_plan_artifact(path)
        gate.require(meta["sha256"] == plan[field], "IDLE_PREPARED_CURRENT_BASELINE_CHANGED")
        current[path] = (meta, raw)
    live_boot = boot.load_plan(BOOT_PATH)
    boot.verify_shared(live_boot)
    archived = archived_predecessor(approved["snapshotSha256"], original)
    old = source_row(live_boot["runners"], SCOPE)
    archived_idle = source_row(json.loads(archived[BOOT_PATH])["runners"], SCOPE)
    gate.require(old == archived_idle and old["sha"] == plan["previousSourceSha"]
                 and source_row(live_boot["runners"], "V12_V4")["sha"] == V4
                 and live_boot["holdSha256"] == HOLD, "IDLE_PREPARED_OLD_BOOT_ROW_CHANGED")
    old_mask = Path("/etc/systemd/system") / old["unit"]
    old_status = boot.run_state(old["unit"])
    gate.require(old_mask.is_symlink() and os.readlink(old_mask) == "/dev/null"
                 and old_status["MainPID"] == "0" and old_status["ActiveState"] == "inactive",
                 "IDLE_PREPARED_OLD_WRITER_NOT_ISOLATED")
    permit_path = gate._permit_locations(SCOPE, source)["permit"]
    staged_permit = read_known_file(permit_path, 0)
    permit = json.loads(staged_permit[1])
    gate.require(staged_permit[0]["mode"] == 0o444 and staged_permit[0]["sha256"] == approved["permitSha256"]
                 and permit["approvalId"] == BUNDLE_GOAL
                 and permit["planSha256"] == plan["childPlanSha256"]
                 and permit["bundleActivationPlanSha256"] == ORIGINAL
                 and permit["issuedAt"] <= now < permit["expiresAt"] - 600_000,
                 "IDLE_PREPARED_SCOPED_PERMIT_CHANGED")
    baseline = (archived, live_boot, old, {})
    compiled = compile_scope(original, ORIGINAL, now=permit["issuedAt"],
                             nonce_digest=permit["approvalNonceSha256"], verified_baseline=baseline)
    gate.require(compiled["pins"] == current[boot.PINS][1]
                 and compiled["runtime"] == current[current_plan.CURRENT_PLAN][1]
                 and not compiled["markerPath"].exists() and not compiled["markerPath"].is_symlink(),
                 "IDLE_PREPARED_STAGE_POINTER_OR_MARKER_CHANGED")
    for path, data in compiled["artifacts"].items():
        gate.require(immutable_bytes(path, 0o444) == data, "IDLE_PREPARED_STAGE_FILE_CHANGED")
    staged_boot = without_marker(compiled["after"], compiled["markerPath"])
    states = boot.verify_units(staged_boot)
    gate.require(all(state["ActiveState"] == "active" and state["SubState"] == "running"
                     and int(state["MainPID"]) > 0 for state in states.values()),
                 "IDLE_PREPARED_OR_PEER_NOT_RUNNING")
    for path in IDLE_CERTS:
        meta, data = read_known_file(path, 0)
        cert = json.loads(data)
        gate.require(meta["mode"] == 0o444 and meta["sha256"] == approved["certificateSha256"][path.name]
                     and cert.get("approvedSha", cert.get("runtimeSha")) == source
                     and cert.get("goalId") == BUNDLE_GOAL and cert.get("planSha256") == plan["childPlanSha256"]
                     and (not path.name.endswith(".r26-operational.json") or cert["issuedAt"] <= now < cert["expiresAt"]),
                     "IDLE_PREPARED_EXISTING_CERTIFICATE_CHANGED")
    for residual in (False, True):
        local, _ = gate._read_idle_flat_lineage(source, residual=residual)
        gate.require(local and local["runtimeSha"] == source, "IDLE_PREPARED_LOCAL_SOURCE_CHANGED")
    gate._validate_shared_safety()
    verify_scope_namespace(SCOPE, source, compiled, create=False)
    return current, baseline, compiled, states, staged_permit, staged_boot


def preflight(plan):
    state = assert_current_scope(plan)
    signed = gate._safe_flat_get(gate.RELEASE_ROOT / V4)
    gate.require(signed["positions"] == signed["orders"] == 0, "IDLE_PREPARED_SIGNED_ACCOUNT_NOT_FLAT")
    return state, {"scope": SCOPE, "sourceSha": plan["sourceSha"], "signedFlat": signed,
                   "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


def finalize(plan, plan_hash, run, state, fresh):
    current, baseline, compiled, states, old_permit, staged_boot = state
    source = plan["sourceSha"]
    row = source_row(staged_boot["runners"], SCOPE)
    pid = int(states[SCOPE]["MainPID"])
    floor = gate._now_ms()
    deadline = time.monotonic() + 240
    cycles = []
    while len(cycles) < 3 and time.monotonic() < deadline:
        running = boot.run_state(row["unit"])
        gate.require(int(running["MainPID"]) == pid and running["NRestarts"] == states[SCOPE]["NRestarts"]
                     and not compiled["markerPath"].exists(), "IDLE_PREPARED_RUNNER_CHANGED")
        capture = {}
        tick = boot.tick_at(row, pid, floor, capture=capture)
        if tick and (not cycles or tick > cycles[-1]):
            gate.require(capture[SCOPE].get("newOrdersAllowed") is False, "IDLE_PREPARED_WARMUP_NOT_HELD")
            cycles.append(tick)
        if len(cycles) < 3:
            time.sleep(4)
    gate.require(len(cycles) == 3, "IDLE_PREPARED_THREE_TICKS_UNVERIFIED")
    with account_lease(V4, run) as lease:
        armed = False
        try:
            checked, _ = preflight(plan)
            gate.require(checked[0] == current and checked[4] == old_permit
                         and checked[3][SCOPE]["MainPID"] == states[SCOPE]["MainPID"],
                         "IDLE_PREPARED_FINAL_STATE_CHANGED")
            gate._wait_for_live_dd_observer(source, "IDLE")
            signed = fresh()
            checked, _ = preflight(plan)
            gate.require(checked[0] == current and checked[4] == old_permit
                         and checked[3][SCOPE]["MainPID"] == states[SCOPE]["MainPID"],
                         "IDLE_PREPARED_FINAL_STATE_CHANGED")
            successor = compile_scope(plan["preparedIdle"]["originalPlan"], plan_hash, now=gate._now_ms(),
                                      nonce_digest=gate.sha256(signed["nonce"].encode("ascii")),
                                      verified_baseline=baseline)
            target = successor["permitPath"]
            marker = successor["markerPath"]
            gate.require(not marker.exists() and not marker.is_symlink()
                         and successor["pins"] == current[boot.PINS][1]
                         and successor["runtime"] == current[current_plan.CURRENT_PLAN][1]
                         and all(data == compiled["artifacts"][path] for path, data in successor["artifacts"].items()
                                 if path != target), "IDLE_PREPARED_NEW_AUTHORITY_SCOPE_CHANGED")
            old_boot = current[BOOT_PATH]
            lease.assert_held()
            archive = BEFORE.parent.parent / run
            archive.mkdir(mode=0o700)
            recovery = capture_known_files(archive / "before-finalize", [BOOT_PATH, target, marker], 0)
            gate.require(read_known_file(BOOT_PATH, 0) == old_boot and read_known_file(target, 0) == old_permit,
                         "IDLE_PREPARED_FINAL_STATE_CHANGED")
            restore_one(target, successor["artifacts"][target], old_permit[0])
            restore_one(BOOT_PATH, gate.canonical(successor["after"]), old_boot[0])
            boot.verify_units(without_marker(successor["after"], marker))
            lease.assert_held()
            gate._publish_bundle_activation(marker, successor["marker"], plan_sha256=plan_hash)
            armed = True
            confirmed = boot.verify_units(successor["after"])
            gate.require(int(confirmed[SCOPE]["MainPID"]) == pid and gate._read_hold_for_source(V4)[2] == HOLD,
                         "IDLE_PREPARED_FINAL_WITNESS_MISMATCH")
            lease.release()
        except BaseException as error:
            # A published marker is the commit point. Preserve the lease if
            # the observed state after that point needs formal reconciliation.
            if armed or ("marker" in locals() and (marker.exists() or marker.is_symlink())):
                raise RenewalUnsettled("IDLE_PREPARED_PUBLICATION_NEEDS_RECONCILIATION") from error
            try:
                lease.assert_held()
                if "successor" in locals() and "target" in locals():
                    observed = read_known_file(target, 0)[1]
                    gate.require(observed in (old_permit[1], successor["artifacts"][target]),
                                 "IDLE_PREPARED_ROLLBACK_PERMIT_CHANGED")
                    if observed != old_permit[1]:
                        restore_one(target, old_permit[1], old_permit[0])
                    observed_boot = read_known_file(BOOT_PATH, 0)[1]
                    gate.require(observed_boot in (current[BOOT_PATH][1], gate.canonical(successor["after"])),
                                 "IDLE_PREPARED_ROLLBACK_BOOT_CHANGED")
                    if observed_boot != current[BOOT_PATH][1]:
                        restore_one(BOOT_PATH, current[BOOT_PATH][1], current[BOOT_PATH][0])
                lease.release()
            except BaseException as recovery_error:
                raise RenewalUnsettled("IDLE_PREPARED_ROLLBACK_NEEDS_RECONCILIATION") from recovery_error
            raise
    return {"status": "CAPACITY_JOINT_AUTHORITY_COMMITTED", "scope": SCOPE, "sourceSha": source,
            "pid": pid, "cycles": cycles, "ordersEnabled": True, "holdSha256": HOLD,
            "recoverySnapshotSha256": recovery,
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
