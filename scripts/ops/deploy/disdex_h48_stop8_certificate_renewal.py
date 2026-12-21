"""Prepare and activate a new H48 certificate through separate protected Runs."""

import base64
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_h48_stop8_preactivation import V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY, V4_H48_CERTIFICATE_RETRY
from disdex_h48_stop8_permit_renewal import (
    AUTHORITY, GUARD_HYPE, GUARD_SUCCESSOR_HYPE, HYPE_NATIVE_GUARD_SOURCES, ZERO_MUTATIONS,
    RenewalUnsettled, boot, current_hold_digest,
    gate, inspect_capacity_sources, renewal_lease, require_running_renewal_pair, verify_flat_state,
)
from disdex_owner_approval import acquire_deployment_lock


GOAL = "fad5580d-30b1-454d-a750-57cc61d1622b"
WINDOW_START = int(datetime.fromisoformat("2026-12-13T12:00:00+09:00").timestamp() * 1000)
WINDOW_END = int(datetime.fromisoformat("2027-06-13T12:00:00+09:00").timestamp() * 1000)
ROTATIONS = boot.OPS / "h48-stop8-certificate-renewals"
ISSUANCE = boot.OPS / "h48-stop8-issuance"
SCOPE = "HYPE_TREND_LONG"
EXIT_RESERVE_MS = 48 * 3_600_000 + 120_000
PROJECTION_REPAIR_APPLY_RUN = "49062842902"


def maintenance_until(source, goal, now):
    gate.require(source in HYPE_NATIVE_GUARD_SOURCES and goal == GOAL and WINDOW_START <= now < WINDOW_END,
                 "H48_MAINTENANCE_WINDOW_NOT_AUTHORIZED")
    return WINDOW_END


def authority_paths(source):
    return {
        "certificate": AUTHORITY / f"{source}.json",
        "receipt": ISSUANCE / f"{source}.json",
        "permit": AUTHORITY / f"{source}.order-enable.json",
        "boot": boot.INSTALL / "plan.json",
    }


def snapshot(paths):
    result = {name: read_known_file(path, 0) for name, path in paths.items()}
    gate.require(all(meta is not None and meta["gid"] == 0 and meta["mode"] == 0o444
                     for meta, _ in result.values()), "H48_ROTATION_ACTIVE_FILES_UNTRUSTED")
    return result


def projected_receipt(source):
    root = gate.H48_RUNTIME_EVIDENCE_ROOT
    for directory in (root, root / ISSUANCE.name):
        gate.trusted_dir(directory, 0o755)
    return root / ISSUANCE.name / f"{source}.json"


def assert_runtime_receipt(pid, canonical, public_inode, expected):
    path = Path("/proc") / str(pid) / "root" / canonical.relative_to("/")
    gate.require(os.path.samestat(path.lstat(), public_inode) and path.read_bytes() == expected,
                 "H48_ROTATION_RUNTIME_RECEIPT_MISMATCH")


def verify_runtime_receipts(source, states, expected):
    canonical = authority_paths(source)["receipt"]
    public = projected_receipt(source)
    gate.root_immutable(public, mode=0o444)
    gate.require(public.read_bytes() == expected, "H48_ROTATION_PUBLIC_RECEIPT_MISMATCH")
    public_inode = public.stat()
    for scope in (SCOPE, "V12_V4"):
        pid = int(states[scope]["MainPID"])
        if pid > 0:
            assert_runtime_receipt(pid, canonical, public_inode, expected)


def projection_to_repair(path, previous, committed):
    observed = snapshot({"projection": path})
    raw = observed["projection"][1]
    gate.require(previous != committed and raw in (previous, committed),
                 "H48_ROTATION_PROJECTION_NOT_PREDECESSOR")
    return observed, raw == previous


def assert_certificate_extension(before, after, source, plan, goal, now):
    changed = {"issuedAt", "expiresAt", "ownerSignedToken", "controlPlaneSha"}
    gate.require(before.keys() == after.keys() and all(before[k] == after[k] for k in before if k not in changed)
                 and after.get("approvedSha") == source and after.get("planSha256") == plan
                 and after.get("approvalId") == goal
                 and before["issuedAt"] < after["issuedAt"] <= now < before["expiresAt"] < after["expiresAt"]
                 and after["expiresAt"] - after["issuedAt"] == before["expiresAt"] - before["issuedAt"],
                 "H48_ROTATION_CERTIFICATE_AUTHORITY_CHANGED")


def preserve_permit_window(before, prepared, certificate_digest, now):
    changed = {"issuedAt", "expiresAt", "certificateSha256"}
    gate.require(before.keys() == prepared.keys() and all(before[k] == prepared[k] for k in before if k not in changed)
                 and before.get("ordersEnabled") is True and prepared["certificateSha256"] == certificate_digest
                 and before["certificateSha256"] != certificate_digest
                 and before["issuedAt"] < prepared["issuedAt"] <= now < before["expiresAt"] <= prepared["expiresAt"]
                 and before["expiresAt"] > now + 120_000, "H48_ROTATION_ORDER_AUTHORITY_CHANGED")
    return gate.canonical({**prepared, "expiresAt": before["expiresAt"]}) + b"\n"


def rebind_certificate_artifacts(plan, source, replacements):
    gate.require(set(replacements) == set(authority_paths(source)) - {"boot"}, "H48_ROTATION_ARTIFACT_SET_INVALID")
    successor = deepcopy(plan)
    rows = [row for row in successor["runners"] if row["scope"] == SCOPE]
    gate.require(len(rows) == 1 and rows[0]["sha"] == source, "H48_ROTATION_BOOT_SCOPE_INVALID")
    row = rows[0]
    paths = authority_paths(source)
    for name, (old, new) in replacements.items():
        path = str(paths[name])
        gate.require([a for a in row["artifacts"] if a[0] == path] == [[path, old]]
                     and not any(a[0] == path for peer in successor["runners"] if peer is not row
                                 for a in peer["artifacts"]), "H48_ROTATION_BOOT_ARTIFACT_MISMATCH")
        row["artifacts"][row["artifacts"].index([path, old])] = [path, new]
    return successor


def bundled_program(source, plan, goal, run, mode, token=b"", preparation_run=None):
    program = Path(__file__).parent / "permit-preparation.mjs"
    gate.root_immutable(program, mode=0o444)
    args = ["/usr/bin/node", str(program), source, plan, goal, run, mode]
    if preparation_run:
        args.append(preparation_run)
    result = subprocess.run(args, input=token, capture_output=True, timeout=25)
    reason = result.stderr.decode("ascii", errors="ignore").strip()
    gate.require(result.returncode == 0, reason if re.fullmatch(r"H48_[A-Z_0-9:]{4,113}", reason)
                 else "H48_ROTATION_SIGNATURE_OR_READBACK_FAILED")
    return json.loads(result.stdout)


def write_packet(folder, files):
    ROTATIONS.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(ROTATIONS, 0o700)
    folder.mkdir(mode=0o700)
    for name, raw in files.items():
        gate.install_exact(folder / name, raw, mode=0o444)


def read_packet(preparation_run, source, plan, goal, baseline, now):
    folder = ROTATIONS / f"prepare-{preparation_run}"
    gate.trusted_dir(ROTATIONS, 0o700)
    gate.trusted_dir(folder, 0o700)
    files = {}
    for name in ("certificate.json", "receipt.json", "stage.json"):
        path = folder / name
        gate.root_immutable(path, mode=0o444)
        gate.require(path.stat().st_size <= 16_384, "H48_ROTATION_PACKET_SIZE_INVALID")
        files[name] = path.read_bytes()
    sign = json.loads(files["stage.json"])
    expected = {"sourceSha": source, "planSha256": plan, "goalId": goal, "runId": preparation_run,
                "predecessorCertificateSha256": baseline["certificate"][0]["sha256"],
                "certificateSha256": gate.sha256(files["certificate.json"]),
                "receiptSha256": gate.sha256(files["receipt.json"])}
    gate.require(sign == expected and json.loads(files["receipt.json"]).get("runId") == preparation_run,
                 "H48_ROTATION_PREPARATION_PACKET_CHANGED")
    successor = json.loads(files["certificate.json"])
    assert_certificate_extension(json.loads(baseline["certificate"][1]), successor, source, plan, goal, now)
    return files["certificate.json"], files["receipt.json"], successor["expiresAt"]


def commit_rotation(paths, baseline, replacement, verify, lease):
    try:
        for name, raw in replacement.items():
            gate.require(read_known_file(paths[name], 0) == baseline[name], "H48_ROTATION_PREDECESSOR_CHANGED")
            lease.assert_held()
            restore_one(paths[name], raw, baseline[name][0])
        gate.require(all(paths[name].read_bytes() == raw for name, raw in replacement.items()),
                     "H48_ROTATION_POST_COMMIT_BYTES_INVALID")
        verify()
        lease.assert_held()
    except BaseException:
        try:
            lease.assert_held()
            for name in reversed(replacement):
                meta, old = baseline[name]
                current = paths[name].read_bytes()
                gate.require(current in (old, replacement[name]), "H48_ROTATION_ROLLBACK_CONFLICT")
                if current != old:
                    restore_one(paths[name], old, meta)
                gate.require(read_known_file(paths[name], 0) == baseline[name], "H48_ROTATION_ROLLBACK_READBACK_INVALID")
        except BaseException as error:
            raise RenewalUnsettled("H48_ROTATION_ROLLBACK_NEEDS_RECONCILIATION") from error
        raise


def repair_projection(source, plan_hash, goal, run, proof, token):
    maintenance_until(source, goal, gate._now_ms())
    inspect_capacity_sources(source, proof, renewing=True)
    paths = authority_paths(source)
    baseline = snapshot(paths)
    applied = ROTATIONS / f"apply-{PROJECTION_REPAIR_APPLY_RUN}"
    gate.trusted_dir(ROTATIONS, 0o700)
    gate.trusted_dir(applied, 0o700)
    committed = snapshot({name: applied / (name + ".next.json") for name in paths})
    gate.require(committed == baseline, "H48_ROTATION_COMMITTED_PACKET_MISMATCH")
    previous = snapshot({"receipt": applied / "receipt.before.json"})["receipt"][1]
    new_receipt = baseline["receipt"][1]
    public = projected_receipt(source)
    projection, needs_repair = projection_to_repair(public, previous, new_receipt)
    plan = boot.load_plan(paths["boot"])
    hold = current_hold_digest(source)
    boot.verify_shared(plan)
    states = boot.verify_units(plan)
    pins = {row["scope"]: row["sha"] for row in plan["runners"]}
    gate.require(pins.get(SCOPE) == source and pins.get("V12_V4") == proof["sourceSha"]
                 and all(state["ActiveState"] == "active" and state["SubState"] == "running"
                         and int(state["MainPID"]) > 0 for scope, state in states.items() if scope != "V12_V4"),
                 "H48_ROTATION_REPAIR_PEER_CHANGED")
    verify_runtime_receipts(source, states, projection["projection"][1])
    gate._wait_for_live_dd_observer(source, "HYPE")
    with renewal_lease(run, companion_v4=proof["sourceSha"]) as lease:
        verify_flat_state(source)
        signed = gate._safe_flat_get(gate.RELEASE_ROOT / source)
        verify_flat_state(source)
        exact = bundled_program(source, plan_hash, goal, run, "verify-projection-owner", token)
        gate.require(exact == {"sourceSha": source, "planSha256": plan_hash, "approvalId": goal},
                     "H48_ROTATION_REPAIR_OWNER_MISMATCH")
        gate.require(boot.verify_units(plan) == states and snapshot(paths) == baseline
                     and current_hold_digest(source) == hold and 0 <= gate._now_ms() - signed["observedAt"] <= 120_000,
                     "H48_ROTATION_REPAIR_STATE_CHANGED")

        def verify():
            gate.require(boot.verify_units(plan) == states and snapshot(paths) == baseline
                         and current_hold_digest(source) == hold, "H48_ROTATION_REPAIR_STATE_CHANGED")
            boot.verify_shared(plan)
            verify_runtime_receipts(source, states, new_receipt)

        if needs_repair:
            commit_rotation({"projection": public}, projection, {"projection": new_receipt}, verify, lease)
        else:
            verify()
    return {"status": "H48_STOP8_ISSUANCE_PROJECTION_RECONCILED", "sourceSha": source, "planSha256": plan_hash,
            "appliedRunId": PROJECTION_REPAIR_APPLY_RUN, "receiptSha256": gate.sha256(new_receipt),
            "certificateSha256": baseline["certificate"][0]["sha256"],
            "certificateExpiresAt": json.loads(baseline["certificate"][1])["expiresAt"],
            "permitExpiresAt": json.loads(baseline["permit"][1])["expiresAt"],
            "bootPlanSha256": baseline["boot"][0]["sha256"], "killSwitchSha256": hold,
            "pid": int(states[SCOPE]["MainPID"]), "projectionChanged": needs_repair, "signedFlat": signed,
            **ZERO_MUTATIONS}


def rotate(mode, source, plan_hash, goal, run, proof, token, preparation_run):
    # These exact V4 releases have the same bounded retry for a partially published H48 certificate.
    gate.require(mode != "apply" or proof.get("sourceSha") in (
        V4_H48_CERTIFICATE_RETRY, V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY),
                 "H48_ROTATION_V4_READER_NOT_READY")
    now = gate._now_ms()
    until = maintenance_until(source, goal, now)
    inspect_capacity_sources(source, proof, renewing=True)
    paths = {**authority_paths(source), "projection": projected_receipt(source)}
    baseline = snapshot(paths)
    prior_certificate = json.loads(baseline["certificate"][1])
    prior_permit = json.loads(baseline["permit"][1])
    gate.require(prior_certificate["expiresAt"] > now
                 and prior_certificate["expiresAt"] - now <= 4 * 86_400_000
                 and prior_permit["expiresAt"] <= until,
                 "H48_ROTATION_NOT_DUE_OR_AUTHORIZATION_WINDOW_ENDING")
    plan = boot.load_plan(paths["boot"])
    hold = current_hold_digest(source)
    boot.verify_shared(plan)
    states = boot.verify_units(plan)
    require_running_renewal_pair(plan, states, source, proof["sourceSha"])
    verify_runtime_receipts(source, states, baseline["receipt"][1])
    gate._wait_for_live_dd_observer(source, "HYPE")
    with renewal_lease(run, companion_v4=proof["sourceSha"]) as lease:
        verify_flat_state(source)
        signed = gate._safe_flat_get(gate.RELEASE_ROOT / source)
        verify_flat_state(source)
        gate.require(snapshot(paths) == baseline and current_hold_digest(source) == hold,
                     "H48_ROTATION_PREDECESSOR_CHANGED")
        maintenance_until(source, goal, gate._now_ms())
        if mode == "prepare":
            packet = bundled_program(source, plan_hash, goal, run, "stage-certificate", token)
            certificate = base64.b64decode(packet["certificateBytes"], validate=True)
            receipt = base64.b64decode(packet["receiptBytes"], validate=True)
            document = json.loads(certificate)
            assert_certificate_extension(prior_certificate, document, source, plan_hash, goal, gate._now_ms())
            stage = {"sourceSha": source, "planSha256": plan_hash, "goalId": goal, "runId": run,
                     "predecessorCertificateSha256": baseline["certificate"][0]["sha256"],
                     "certificateSha256": gate.sha256(certificate), "receiptSha256": gate.sha256(receipt)}
            lease.assert_held()
            write_packet(ROTATIONS / f"prepare-{run}", {"certificate.json": certificate, "receipt.json": receipt,
                                                         "stage.json": gate.canonical(stage)})
            return {"status": "H48_STOP8_CERTIFICATE_RENEWAL_PREPARED", **stage,
                    "certificateExpiresAt": document["expiresAt"], "ordersEnabled": False, "signedFlat": signed, **ZERO_MUTATIONS}

        certificate, receipt, expiry = read_packet(preparation_run, source, plan_hash, goal, baseline, gate._now_ms())
        prepared = bundled_program(source, plan_hash, goal, run, "use-staged-certificate", token, preparation_run)
        permit = preserve_permit_window(prior_permit, json.loads(base64.b64decode(prepared["permitBytes"], validate=True)),
                                        gate.sha256(certificate), gate._now_ms())
        gate.require(expiry >= prior_permit["expiresAt"] + EXIT_RESERVE_MS, "H48_ROTATION_EXIT_PROTECTION_INSUFFICIENT")
        replacement = {"certificate": certificate, "receipt": receipt, "permit": permit}
        successor = rebind_certificate_artifacts(plan, source, {
            name: (baseline[name][0]["sha256"], gate.sha256(raw)) for name, raw in replacement.items()
        })
        replacement["projection"] = receipt
        replacement["boot"] = gate.canonical(successor)
        gate.require(boot.verify_units(plan) == states and snapshot(paths) == baseline and current_hold_digest(source) == hold,
                     "H48_ROTATION_PREDECESSOR_CHANGED")
        verify_flat_state(source)
        gate.require(0 <= gate._now_ms() - signed["observedAt"] <= 120_000, "H48_ROTATION_SIGNED_FLAT_STALE")
        maintenance_until(source, goal, gate._now_ms())
        write_packet(ROTATIONS / f"apply-{run}", {
            **{name + ".before.json": baseline[name][1] for name in replacement},
            **{name + ".next.json": raw for name, raw in replacement.items()},
        })

        def verify():
            gate.require(boot.verify_units(successor) == states and current_hold_digest(source) == hold,
                         "H48_ROTATION_POST_COMMIT_BOOT_INVALID")
            boot.verify_shared(successor)
            readback = bundled_program(source, plan_hash, goal, run, "verify-rotated-certificate")
            gate.require(readback == {"certificateSha256": gate.sha256(certificate),
                                      "expiresAt": prior_permit["expiresAt"], "killSwitchSha256": hold},
                         "H48_ROTATION_POST_COMMIT_CERTIFICATE_INVALID")
            verify_runtime_receipts(source, states, receipt)

        commit_rotation(paths, baseline, replacement, verify, lease)
    return {"status": "H48_STOP8_CERTIFICATE_RENEWED", "sourceSha": source, "planSha256": plan_hash,
            "certificateSha256": gate.sha256(certificate), "permitSha256": gate.sha256(permit),
            "previousCertificateExpiresAt": prior_certificate["expiresAt"], "certificateExpiresAt": expiry,
            "permitExpiresAt": prior_permit["expiresAt"], "preparationRunId": preparation_run,
            "bootPlanSha256": gate.sha256(replacement["boot"]), "killSwitchSha256": hold,
            "pid": int(states[SCOPE]["MainPID"]), "signedFlat": signed, **ZERO_MUTATIONS}


def interrupted(_signum, _frame):
    raise InterruptedError("H48_ROTATION_INTERRUPTED")


if __name__ == "__main__":
    try:
        mode, source, plan, goal, run, proof, preparation_run = sys.argv[1:]
        stage = boot.OPS / "h48-stop8-certificate-staging" / run
        gate.require(os.geteuid() == 0 and mode in ("prepare", "apply", "repair-projection") and re.fullmatch(r"[0-9]{1,20}", run)
                     and Path(__file__).parent == stage and re.fullmatch(r"[a-f0-9]{64}", plan)
                     and (not preparation_run if mode != "apply" else
                          bool(re.fullmatch(r"[0-9]{1,20}", preparation_run)) and preparation_run != run),
                     "H48_ROTATION_INVOCATION_INVALID")
        gate.trusted_dir(stage, 0o700)
        token = sys.stdin.buffer.read(16_385)
        gate.require(0 < len(token) <= 16_384, "H48_ROTATION_TOKEN_INVALID")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        boot.trusted(gate.EXECUTION_LOCK)
        with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
            acquire_deployment_lock(lock.fileno(), timeout=15)
            args = (source, plan, goal, run, json.loads(proof), token)
            result = repair_projection(*args) if mode == "repair-projection" else rotate(mode, *args, preparation_run)
            print(json.dumps(result), flush=True)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,130}", reason) else "H48_ROTATION_TRANSACTION_BLOCKED")
