"""Bind the seven prepared authorities into one read-only cutover admission."""
from __future__ import annotations

import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import sys

import disdex_aster_capacity_boot_plan as recovery
import disdex_aster_capacity_cutover_preflight as capacity
from disdex_aster_capacity_config_packet import immutable_bytes, publish_config_packet
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, HYPE_GOAL
from disdex_aster_capacity_lineage import verify_shared_predecessors
import disdex_aster_capacity_permits as six
from disdex_aster_capacity_native_transition import V4, verify_v4_destination_parents
from disdex_aster_capacity_unit_plan import (build_next_pins, render_unit_layout,
    prepare_runtime_namespace_directories, runtime_namespace_directories, verify_namespace_sources)
from disdex_h48_stop8_permit_commit import PRIVATE_CAPACITY_PERMITS
import disdex_runner_scoped_order_enable as gate


OPS = capacity.boot.OPS
V4_PROOFS = OPS / "v4-scoped-hold/prepared-proofs"
HYPE_AUTHORITY = Path("/etc/disdex/stable4/h48-stop8")
HYPE_ISSUANCE = OPS / "h48-stop8-issuance"
V4_PLAN = "36502361beaf736c8dc6dff93ae0cd36c56df449b381a9acd7d9de1e45bced36"
V4_CONTROL = "3de3274508752d9de830f77fb838d7a70005fad0"
HYPE_PLAN = "9c73ba2c407d42a69aaf8909074285e44373ccc417008a644ad935f4f4d6af5a"
V4_FILES = {"certificate", "establishedAsterOrders", "refreshCommit", "refreshLease", "routeSourceParity",
            "sharedRiskAndPeers", "signedAsterAccount", "time37", "v4ExecutionTests"}
COUNTERS = ("ordersSent", "cancelsSent", "positionChangesSent")
LIVE_PROOF_MAX_AGE_MS = 15 * 60_000


def packet_directory(root, identifier):
    path = root / identifier
    gate.trusted_dir(root, 0o700)
    gate.trusted_dir(path, 0o700)
    gate.require(path.resolve() == path and path.parent == root, "CAPACITY_PACKET_DIRECTORY_INVALID")
    return path


def packet_files(directory, names):
    return {name: immutable_bytes(directory / (name + ".json"), 0o400) for name in names}


def verify_packet(expected, contents, names, label):
    gate.require(isinstance(expected, dict) and names == expected.keys() == contents.keys(),
                 "CAPACITY_PACKET_FILES_MISMATCH:" + label)
    gate.require(all(gate.sha256(contents[name]) == expected[name] for name in names),
                 "CAPACITY_PACKET_CONTENT_MISMATCH:" + label)


def verify_receipt(record, identity):
    gate.require(all(record.get(key) == value for key, value in identity.items())
                 and record.get("ordersEnabled") is False
                 and all(type(record.get(name)) is int and record[name] == 0 for name in COUNTERS),
                 "CAPACITY_RECEIPT_MISMATCH:" + identity["status"])


def verify_v4_window(times, commit, source, now):
    gate.require(isinstance(times, list) and len(times) == 3 and all(type(t) is int for t in times)
                 and now - LIVE_PROOF_MAX_AGE_MS <= times[0] < times[1] < times[2] <= now,
                 "CAPACITY_V4_MONITOR_PROOF_INVALID")
    observed = datetime.fromisoformat(commit["capturedAt"]).timestamp() * 1_000
    gate.require(commit.get("sha") == source and commit.get("ordersEnabled") is False
                 and commit.get("authorizesTrading") is False and times[-1] <= observed <= now
                 and now - observed <= LIVE_PROOF_MAX_AGE_MS, "CAPACITY_V4_SIGNED_READ_STALE")


def verify_six(root, run, bundle, bundle_hash, hold, now):
    names = {row["runner"] for row in bundle["runners"]}
    directory = packet_directory(root, f"{bundle_hash}-{run}")
    files = packet_files(directory, names | {"receipt"})
    receipt = json.loads(files.pop("receipt"))
    verify_receipt(receipt, {"status": "ASTER_CAPACITY_PERMITS_PREPARED_WITHOUT_ACTIVATION",
                            "bundlePlanSha256": bundle_hash, "approvalId": BUNDLE_GOAL, "runId": run,
                            "globalHoldSha256": bundle["globalHoldSha256"], "livePermitsPublished": False})
    hashes = receipt["documentsSha256"]
    verify_packet(hashes, {name + ".json": raw for name, raw in files.items()},
                  {name + ".json" for name in names}, "SIX")
    old_expiries = six.prior_permission_expiry(bundle, now)
    for row in bundle["runners"]:
        name = row["runner"]
        permit = gate.validate_runner_permit(
            json.loads(files[name]), runner=name, source_sha=row["sourceSha"], plan_sha256=row["planSha256"],
            scope=row["scope"], operation=row["operation"], approval_id=BUNDLE_GOAL, kill_switch=hold,
            kill_switch_sha256=bundle["globalHoldSha256"], now_ms=now, bundle_plan_sha256=bundle_hash,
        )
        gate.require(permit["expiresAt"] <= old_expiries[name], "CAPACITY_PERMIT_EXCEEDS_PREDECESSOR:" + name)
    return hashes, files


def verify_v4(identifier, bundle, bundle_hash, now, *, control=V4_CONTROL, plan=V4_PLAN, source=V4):
    verify_v4_destination_parents(source)
    row = next(row for row in bundle["runners"] if row["runner"] == six.V4)
    gate.require(row["sourceSha"] == source, "CAPACITY_V4_AUTHORITY_SOURCE_INVALID")
    directory = packet_directory(V4_PROOFS, f"{row['sourceSha']}-{identifier}")
    files = packet_files(directory, V4_FILES | {"receipt"})
    receipt = json.loads(files.pop("receipt"))
    binding = {"killSwitchSha256": bundle["globalHoldSha256"],
               "bundlePlanSha256": bundle_hash, "runnerPlanSha256": row["planSha256"]}
    verify_receipt(receipt, {"status": "V4_ISOLATED_TIME37_CERTIFICATES_PREPARED", "sourceSha": row["sourceSha"],
                            "previousSourceSha": row["previousSourceSha"], "approvalSourceSha": control,
                            "issuancePlanSha256": plan, "timeRoutes": 37, "scopedHold": binding,
                            "liveCertificatePublished": False})
    verify_packet(receipt["files"], files, V4_FILES, "V4")
    commit, lease, certificate, time37 = (json.loads(files[name]) for name in ("refreshCommit", "refreshLease",
                                                                              "certificate", "time37"))
    verify_v4_window(receipt["monitorTimes"], commit, row["sourceSha"], now)
    gate.require(certificate.get("approvedSha") == time37.get("approvedSha") == lease.get("approvedSha") == row["sourceSha"]
                 and certificate.get("scopedHold") == lease.get("scopedHold") == binding
                 and commit.get("planSha256") == lease.get("planSha256") == plan
                 and commit.get("leaseId") == lease.get("leaseId") and lease.get("signatureVerified") is True
                 and lease.get("ordersEnabled") is False and lease["expiresAt"] * 1_000 > now
                 and time37.get("routeCount") == 37, "CAPACITY_V4_AUTHORITY_BINDING_INVALID")
    return receipt["files"]


def verify_hype_permit(permit, source, cert_hash, hold_hash, now, expiry):
    gate.require(permit.get("certificateSha256") == cert_hash and permit.get("approvedSha") == source
                 and permit.get("planSha256") == HYPE_PLAN and permit.get("approvalId") == HYPE_GOAL
                 and permit.get("schema") == "disdex-h48-stop8-scoped-order-permit/v2"
                 and permit.get("scope") == "HYPE_TREND_LONG" and permit.get("operation") == "HYPE_STABLE4_H48_STOP8_LIVE"
                 and permit.get("policy") == "H48_R4_RESIDENT_STOP8" and permit.get("killSwitchSha256") == hold_hash
                 and permit.get("ordersEnabled") is True and permit.get("expiresAt") == expiry
                 and type(permit.get("issuedAt")) is type(permit.get("expiresAt")) is int
                 and permit["issuedAt"] <= now < permit["expiresAt"] <= permit["issuedAt"] + 86_400_000,
                 "CAPACITY_HYPE_PERMIT_BINDING_INVALID")


def verify_hype(run, source, v4_source, hold_hash, now):
    directory = packet_directory(PRIVATE_CAPACITY_PERMITS, f"{source}-{run}")
    files = packet_files(directory, {"hype-permit", "receipt"})
    receipt, permit = (json.loads(files[key]) for key in ("receipt", "hype-permit"))
    verify_receipt(receipt, {"status": "H48_CAPACITY_PERMIT_PREPARED_WITHOUT_ACTIVATION",
                            "sourceSha": source, "companionV4Sha": v4_source, "planSha256": HYPE_PLAN,
                            "approvalId": HYPE_GOAL, "runId": run, "killSwitchSha256": hold_hash,
                            "orderPermitIssued": False})
    permit_hash = gate.sha256(files["hype-permit"])
    plan_hash = gate.sha256(immutable_bytes(HYPE_AUTHORITY / (source + ".plan.json"), 0o444))
    cert_hash = gate.sha256(immutable_bytes(HYPE_AUTHORITY / (source + ".json"), 0o444))
    issuer = json.loads(immutable_bytes(HYPE_ISSUANCE / (source + ".json"), 0o444))
    gate.require(plan_hash == HYPE_PLAN and permit_hash == receipt["permitSha256"]
                 and issuer.get("certificateSha256") == cert_hash and issuer.get("approvedSha") == source
                 and issuer.get("planSha256") == HYPE_PLAN and issuer.get("approvalId") == HYPE_GOAL
                 and issuer.get("ordersEnabled") is False and issuer.get("orderPermitIssued") is False,
                 "CAPACITY_HYPE_CERTIFICATE_BINDING_INVALID")
    verify_hype_permit(permit, source, cert_hash, hold_hash, now, receipt["permitExpiresAt"])
    return permit_hash


def render_successor_boot(current, targets, rendered, preserved, bundle, bundle_hash, six_files,
                          v4_hashes, hype_hash, now):
    marker, documents = recovery.render_six_authorities(bundle, bundle_hash, six_files, now)
    authorities = {
        scope: {path: gate.sha256(content) for path, content in files.items()}
        for scope, files in documents.items()
    }
    marker_path = gate.PERMIT_ROOT / "bundles" / (bundle_hash + ".active.json")
    marker_hash = gate.sha256(marker)
    for files in authorities.values():
        files[marker_path] = marker_hash
    v4_source = targets[six.V4][0]
    time37 = Path("/etc/disdex/v12-v4-time-stop-approvals") / (v4_source + ".json")
    authorities[six.V4][time37] = v4_hashes["time37"]
    hype_source = targets[capacity.HYPE][0]
    hype_paths = recovery.expected_authorities(capacity.HYPE, hype_source, bundle_hash)
    hype_permit_path = HYPE_AUTHORITY / (hype_source + ".order-enable.json")
    authorities[capacity.HYPE] = {path: gate.sha256(immutable_bytes(path)) for path in hype_paths - {hype_permit_path}}
    authorities[capacity.HYPE][hype_permit_path] = hype_hash
    units = {**preserved, **{path: gate.sha256(content) for path, content in rendered.items()}}
    return gate.canonical(recovery.build_successor_boot_plan(current, targets, units, authorities, bundle_hash))


def admit(inputs_raw, bundle_raw, six_run, v4_proof, hype_run, stage_config_run=None):
    inputs = json.loads(inputs_raw)
    current = capacity.read_current(inputs)
    bundle = six.check_plan(bundle_raw, inputs_raw, current)
    bundle_hash = gate.sha256(bundle_raw)
    hold, hold_raw, hold_hash = gate._read_hold_for_source(bundle["sourceSha"])
    gate.require(hold_hash == bundle["globalHoldSha256"], "CAPACITY_ADMISSION_HOLD_CHANGED")
    now = gate._now_ms()
    six_hashes, six_files = verify_six(six.PREPARED_ROOT, six_run, bundle, bundle_hash, hold, now)
    v4_hashes = verify_v4(v4_proof, bundle, bundle_hash, now)
    hype_source = inputs["releases"]["hype"]["sha"]
    hype_hash = verify_hype(hype_run, hype_source, bundle["sourceSha"], hold_hash, now)
    runtime = capacity.preflight(inputs)
    gate.require(gate._read_hold_for_source(bundle["sourceSha"])[1] == hold_raw
                 and set(runtime["stagedSource"].values()) == {"VERIFIED"}, "CAPACITY_ADMISSION_CHANGED")
    targets, rendered, preserved = render_unit_layout(inputs, current, bundle, HYPE_PLAN)
    prepare_runtime_namespace_directories(inputs)
    _, prepared_documents = recovery.render_six_authorities(bundle, bundle_hash, six_files, now)
    verify_namespace_sources(targets, rendered, preserved,
        planned_files=set(rendered) | {path for files in prepared_documents.values() for path in files},
        planned_dirs=runtime_namespace_directories(inputs) | {Path(capacity.CACHE_DIR)})
    verify_shared_predecessors(current, targets)
    capacity.boot.trusted(capacity.boot.PINS)
    _, pins_before = gate.read_json(capacity.boot.PINS)
    pins_after = build_next_pins(pins_before, current, targets)
    layout = {"targets": targets, "newFiles": {path.as_posix(): gate.sha256(data) for path, data in rendered.items()},
              "preservedFiles": {path.as_posix(): checksum for path, checksum in preserved.items()},
              "previousPinsSha256": gate.sha256(pins_before), "successorPinsSha256": gate.sha256(pins_after),
              "previousBootPlanSha256": inputs["previousBootPlanSha256"],
              "historyTimerDropInSha256": gate.sha256(inputs["historyTimer"]["content"].encode("ascii"))}
    layout_hash = gate.sha256(gate.canonical(layout))
    packet = {}
    if stage_config_run:
        boot_before = (capacity.boot.INSTALL / "plan.json").read_bytes()
        gate.require(gate.sha256(boot_before) == inputs["previousBootPlanSha256"]
                     and capacity.boot.PINS.read_bytes() == pins_before
                     and gate._read_hold_for_source(bundle["sourceSha"])[1] == hold_raw,
                     "CAPACITY_ROLLBACK_PREDECESSOR_CHANGED")
        successor_boot = render_successor_boot(current, targets, rendered, preserved, bundle, bundle_hash, six_files,
                                               v4_hashes, hype_hash, now)
        packet = publish_config_packet(rendered, pins_before, pins_after, boot_before, Path(capacity.HISTORY_PHASE_PATH),
                                       capacity.HISTORY_PHASE_CONTENT.encode("ascii"), layout_hash, stage_config_run,
                                       successor_boot=successor_boot)
        packet["successorBootPlanSha256"] = gate.sha256(successor_boot)
    return {"status": "CAPACITY_SEVEN_RUNNER_READONLY_ADMISSION", "runners": runtime["currentScopes"],
            "v4Proof": v4_proof, "bundlePlanSha256": bundle_hash, "sixPermitHashes": six_hashes,
            "hypePermitHash": hype_hash, "v4EvidenceHashes": v4_hashes, "hypeSourceSha": hype_source,
            "unitLayoutSha256": layout_hash, "targetUnits": targets,
            "stateLineagePreflight": "V4_FET_IDLE_Q102_VERIFIED_WITHOUT_MIGRATION",
            "previousPinsSha256": layout["previousPinsSha256"], "successorPinsSha256": layout["successorPinsSha256"],
            "historyTimer": runtime["historyTimer"], "config": inputs["config"], "venueRead": runtime["venueReadOnly"],
            "globalHoldSha256": hold_hash, "activationPerformed": False, "ordersEnabledByAdmission": False, **packet}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--six-run", required=True)
    parser.add_argument("--v4-proof", required=True)
    parser.add_argument("--hype-run", required=True)
    parser.add_argument("--stage-config-run")
    args = parser.parse_args()
    gate.require(os.geteuid() == 0, "ROOT_REQUIRED")
    gate.require(gate.RUN_ID_RE.fullmatch(args.six_run) and gate.RUN_ID_RE.fullmatch(args.hype_run)
                 and re.fullmatch(r"[a-f0-9]{32}", args.v4_proof), "CAPACITY_ADMISSION_IDS_INVALID")
    capacity.boot.trusted(gate.EXECUTION_LOCK)
    with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = admit(immutable_bytes(args.inputs, 0o444), immutable_bytes(args.bundle, 0o444),
                       args.six_run, args.v4_proof, args.hype_run, args.stage_config_run)
        print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        message = str(exc)
        why = message if re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[A-Za-z0-9_.@-]+)?", message) else type(exc).__name__
        sys.exit("CAPACITY_ADMISSION_BLOCKED:" + why)
