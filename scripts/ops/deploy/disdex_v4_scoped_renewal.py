"""Signed, expiry-only renewal of the currently committed V4 runtime."""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_native_transition import v4_public_paths
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_h48_stop8_permit_renewal import PENDING, RenewalUnsettled, renewal_lease
from disdex_owner_approval import acquire_deployment_lock
from disdex_aster_capacity_native_transition import V4_GUARD_RECOVERY, V4_LOCK_SHORTENED
from disdex_v4_budget_repair_live import (
    BOOT_PATH, BUNDLE_GOAL, COUNTERS, HOLD, SCOPE, STATE, V4Transition, active, admission,
    authorize, boot, emit, gate, interrupted, quiescent, read_token, stable_identity,
    verify_running_gross_env, verify_runtime_permit as verify_transition_permit,
)


TRANSITION = V4Transition(
    V4_LOCK_SHORTENED, V4_GUARD_RECOVERY,
    "59dd5620592fccaf82cc56d0da58eef7eb4c1fcf5deee9b259ca3fbe8b0099b6",
    "3af20297d38919a40465222a5ebbdbfd916c33da47ddb41290c2fff40f7bcf3e",
    "51636a33c5e9edee2628e119159031bcc8ebe631ea8c8014857a192b300bbdd4",
    "22edd790726d8f4e23f3e4d489c52e3d4708914d",
)
SOURCE = TRANSITION.source
BUNDLE = TRANSITION.bundle
CHILD_PLAN = TRANSITION.child_plan
OLD_UNIT = TRANSITION.old_unit
UNIT = TRANSITION.unit
RELEASE = TRANSITION.release
REFRESH = TRANSITION.refresh
MARKER = TRANSITION.marker
PERMIT = gate.permit_path(SCOPE, SOURCE)
PUBLIC = v4_public_paths(SOURCE)
LEASE = PUBLIC["refreshLease"]
TRANSACTIONS = boot.OPS / "v4-scoped-renewals"
WINDOW_MS = 9 * 3_600_000
LIFETIME_MS = 86_400_000
MIN_REMAINING_MS = 120_000
RENEWAL_MODES = {"renew-permit", "renew-evidence"}
MODES = RENEWAL_MODES | {"rebind-guard"}
PLAN_ROOT = Path("docs/implementation/v4-scoped-renewal")
EXECUTOR = Path(__file__).name
RECEIPTS = {"renew-preflight": "V4_RENEW_PREFLIGHT_PASS", "renew-permit": "V4_ORDER_PERMIT_RENEWED",
            "renew-evidence": "V4_TIME37_REFRESH_LEASE_RENEWED",
            "rebind-guard": "V4_GUARD_REBIND_APPLIED"}


def renewal_expiry(previous, now, certificate_until):
    gate.require(type(previous) is int and MIN_REMAINING_MS < previous - now <= WINDOW_MS,
                 "V4_RENEW_OUTSIDE_VALID_WINDOW")
    expiry = min(now + LIFETIME_MS, certificate_until)
    gate.require(expiry > previous, "V4_RENEW_CERTIFICATE_WINDOW_INSUFFICIENT")
    return expiry


def renew_order_documents(permit, marker, now, certificate_until, nonce):
    gate.require(permit["ordersEnabled"] is True and marker["active"] is True
                 and permit["expiresAt"] == marker["expiresAt"], "V4_RENEW_ORDER_WINDOW_MISMATCH")
    expiry = renewal_expiry(permit["expiresAt"], now, certificate_until)
    nonce_digest = gate.sha256(nonce.encode("ascii"))
    gate.require(nonce_digest != permit["approvalNonceSha256"], "V4_RENEW_NONCE_REUSED")
    return ({**permit, "issuedAt": now, "expiresAt": expiry, "approvalNonceSha256": nonce_digest},
            {**marker, "issuedAt": now, "expiresAt": expiry})


def renew_evidence_lease(prior, now, certificate_until, token, plan_digest):
    gate.require(prior.get("ordersEnabled") is False and token.get("ordersEnabled") is False,
                 "V4_RENEW_EVIDENCE_ORDER_AUTHORITY")
    expiry = renewal_expiry(prior["expiresAt"] * 1000, now, certificate_until) // 1000
    gate.require(expiry > prior["expiresAt"], "V4_RENEW_CERTIFICATE_WINDOW_INSUFFICIENT")
    digest = gate.sha256(token["nonce"].encode("ascii"))
    gate.require(digest != prior["approvalNonceDigest"], "V4_RENEW_NONCE_REUSED")
    return {**prior, "approvedAt": now // 1000, "expiresAt": expiry, "planSha256": plan_digest,
            "approvalNonceDigest": digest, "leaseId": digest[:32],
            "approvalIssuedAt": token["issuedAt"], "approvalExpiresAt": token["expiresAt"]}


def rebind_boot(plan, replacements):
    gate.require(set(replacements) == {PERMIT, MARKER}, "V4_RENEW_BOOT_TARGETS_INVALID")
    result = deepcopy(plan)
    rows = [row for row in result["runners"] if row["scope"] == SCOPE]
    gate.require(len(rows) == 1 and rows[0]["sha"] == SOURCE and rows[0]["unit"] == UNIT,
                 "V4_RENEW_BOOT_IDENTITY_CHANGED")
    row = rows[0]
    for path, (before, after) in replacements.items():
        path_text = path.as_posix()
        gate.require(not any(a[0] == path_text for peer in result["runners"] if peer is not row
                             for a in peer["artifacts"]), "V4_RENEW_PEER_ARTIFACT_COLLISION")
        gate.require([a for a in row["artifacts"] if a[0] == path_text] == [[path_text, before]],
                     "V4_RENEW_BOOT_ARTIFACT_CHANGED")
        row["artifacts"][row["artifacts"].index([path_text, before])] = [path_text, after]
    return result


def validate_plan(raw, stage):
    plan = json.loads(raw)
    expected = {"schema": "disdex-v4-scoped-renewal/v1", "sourceSha": SOURCE, "scope": SCOPE,
                "runnerPlanSha256": CHILD_PLAN, "bundlePlanSha256": BUNDLE, "killSwitchSha256": HOLD}
    fields = {"operation", "ordersEnabled", "executorsSha256"}
    if plan.get("operation") == "rebind-guard":
        hashes = {"bootSha256", "unitFileSha256", "legacyGuardSha256"}
        gate.require(all(gate.SHA256_RE.fullmatch(str(plan.get(k))) for k in hashes),
                     "V4_GUARD_REBIND_PREDECESSOR_NOT_PINNED")
        fields |= hashes
    gate.require(set(plan) == set(expected) | fields
                 and all(plan[k] == v for k, v in expected.items()) and plan["operation"] in MODES
                 and plan["ordersEnabled"] is (plan["operation"] == "renew-permit"), "V4_RENEW_PLAN_INVALID")
    executors = plan["executorsSha256"]
    gate.require(EXECUTOR in executors and len(executors) <= 40, "V4_RENEW_EXECUTOR_MANIFEST_INVALID")
    for name, digest in executors.items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name) and gate.SHA256_RE.fullmatch(digest)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest,
                     "V4_RENEW_EXECUTOR_HASH_MISMATCH")
    return plan


def verify_isolated_marker():
    # An activation marker must not extend authority for any other permit,
    # including a currently inactive or superseded permit on disk.
    files = list(gate.PERMIT_ROOT.glob("*/*.order-enable.json"))
    gate.require(len(files) <= 512, "V4_RENEW_PERMIT_INVENTORY_TOO_LARGE")
    references = []
    for path in files:
        _, raw = read_known_file(path, 0)
        if raw is not None and json.loads(raw).get("bundleActivationPlanSha256") == BUNDLE:
            references.append(path)
    gate.require(references == [PERMIT], "V4_RENEW_MARKER_NOT_EXCLUSIVE")


def flat_local_state():
    _, raw = read_known_file(STATE, 1000)
    state = json.loads(raw)
    pending, content = gate.read_json(PENDING)
    captured = pending.get("updatedAt")
    gate.require(state.get("schema") == 2 and state.get("releaseSha") == SOURCE
                 and not state["state"].get("executionReview")
                 and pending.get("schema") == "disdex-pending-exposure/v1"
                 and pending.get("accountScope") == "ASTER_FUTURES" and type(captured) is int
                 and 0 <= gate._now_ms() - captured <= 900_000 and isinstance(pending.get("entries"), list)
                 and all(row.get("status") == "RELEASED" for row in pending["entries"]),
                 "V4_RENEW_LOCAL_EXPOSURE_NOT_FLAT")
    return gate.sha256(raw), gate.sha256(content)


def root_document(path, mode, gid=0):
    meta, raw = read_known_file(path, 0)
    gate.require(meta and meta["mode"] == mode and meta["gid"] == gid and raw,
                 "V4_RENEW_ARTIFACTS_NOT_ROOT_PROTECTED")
    return meta, raw


def verify_runtime_permit():
    verify_transition_permit(TRANSITION)


def snapshot():
    files = {path: root_document(path, 0o444) for path in (PERMIT, MARKER, BOOT_PATH)}
    files[LEASE] = root_document(LEASE, 0o600)
    plan = boot.load_plan(BOOT_PATH)
    gate.require(plan == json.loads(files[BOOT_PATH][1]) and plan["holdSha256"] == HOLD,
                 "V4_RENEW_BOOT_CHANGED")
    boot.verify_shared(plan)
    states = boot.verify_units(plan)
    gate.require(all(active(state) for state in states.values()) and quiescent(OLD_UNIT)
                 and boot.sysctl("is-active", REFRESH + ".timer") == "active"
                 and boot.sysctl("is-enabled", REFRESH + ".timer") == "enabled", "V4_RENEW_UNITS_NOT_READY")
    admission.capacity.verify_reservation_off()
    gate._validate_live_dd_observer(SOURCE, "V4")
    verify_running_gross_env(UNIT, SCOPE)
    gate._validate_v4_live_evidence(RELEASE, SOURCE)
    verify_runtime_permit()
    verify_isolated_marker()
    permit, marker, lease = (json.loads(files[path][1]) for path in (PERMIT, MARKER, LEASE))
    cert = json.loads(root_document(PUBLIC["certificate"], 0o644)[1])
    binding = cert["scopedHold"]
    gate.require(permit.get("bundleActivationPlanSha256") == BUNDLE and permit.get("planSha256") == CHILD_PLAN
                 and permit.get("approvalId") == BUNDLE_GOAL and permit.get("killSwitchSha256") == HOLD
                 and marker.get("expiresAt") == permit.get("expiresAt")
                 and lease.get("schema") == "disdex-v4-evidence-refresh-lease/v2"
                 and lease.get("approvedSha") == cert.get("approvedSha") == SOURCE
                 and lease.get("approvedRunner") == SCOPE and lease.get("approvedRunners") == [SCOPE]
                 and lease.get("approvedShaByRunner") == {SCOPE: SOURCE}
                 and lease.get("scope") == "V4_EVIDENCE_REFRESH_ONLY" and lease.get("ordersEnabled") is False
                 and lease.get("signatureVerified") is True and lease.get("authorizationMethod") == "OWNER_SIGNED_TOKEN"
                 and lease.get("scopedHold") == binding and binding["runnerPlanSha256"] == CHILD_PLAN
                 and binding["bundlePlanSha256"] == BUNDLE and binding["killSwitchSha256"] == HOLD,
                 "V4_RENEW_AUTHORITY_BINDING_CHANGED")
    until = int(datetime.fromisoformat(cert["validUntil"].replace("Z", "+00:00")).timestamp() * 1000)
    return files, plan, states, permit, marker, lease, until


def replace_verified(path, before, after):
    gate.require(read_known_file(path, 0) == before, "V4_RENEW_PREDECESSOR_CHANGED")
    restore_one(path, after, before[0])
    gate.require(read_known_file(path, 0) == ({**before[0], "sha256": gate.sha256(after)}, after),
                 "V4_RENEW_WRITE_NOT_VERIFIED")


def rollback(files, replacements):
    for path, after in reversed(tuple(replacements.items())):
        before = files[path]
        current = root_document(path, before[0]["mode"], before[0]["gid"])[1]
        if current != before[1]:
            gate.require(current == after, "V4_RENEW_ROLLBACK_CONFLICT")
            restore_one(path, before[1], before[0])
        gate.require(read_known_file(path, 0) == before, "V4_RENEW_ROLLBACK_NOT_VERIFIED")


def save_recovery(run, files, replacements):
    TRANSACTIONS.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(TRANSACTIONS, 0o700)
    dest = TRANSACTIONS / run
    dest.mkdir(mode=0o700)
    manifest = {}
    for number, (path, after) in enumerate(replacements.items()):
        gate.install_exact(dest / f"{number}.before.json", files[path][1], mode=0o400)
        gate.install_exact(dest / f"{number}.next.json", after, mode=0o400)
        manifest[str(number)] = {"path": path.as_posix(), "before": files[path][0], "after": gate.sha256(after)}
    gate.install_exact(dest / "manifest.json", gate.canonical(manifest), mode=0o400)
    sync_directory(dest)
    sync_directory(TRANSACTIONS)


def verify_refreshed_evidence(new_lease):
    # The service itself retains its existing exclusive collector lock and
    # generates the signed GET evidence using the replacement read-only lease.
    subprocess.run(["/usr/bin/systemctl", "start", REFRESH + ".service"], check=True, timeout=80,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    latest = json.loads(immutable_bytes(PUBLIC["refreshCommit"], 0o444))
    gate.require(latest.get("sha") == SOURCE and latest.get("leaseId") == new_lease["leaseId"]
                 and latest.get("planSha256") == new_lease["planSha256"]
                 and latest.get("leaseExpiresAt") == new_lease["expiresAt"]
                 and latest.get("ordersEnabled") is False and latest.get("authorizesTrading") is False,
                 "V4_RENEW_EVIDENCE_REFRESH_NOT_VERIFIED")
    gate._validate_v4_live_evidence(RELEASE, SOURCE)


def renew(run, signed_plan, mode, sign):
    files, plan, states, permit, marker, lease, until = snapshot()
    now = gate._now_ms()
    expires = permit["expiresAt"] if mode == "renew-permit" else lease["expiresAt"] * 1000
    gate.require(now + MIN_REMAINING_MS < expires, "V4_RENEW_PRIOR_AUTHORITY_EXPIRED_OR_TOO_CLOSE")
    if expires - now > WINDOW_MS:
        emit("V4_RENEW_NOT_DUE", sourceSha=SOURCE, operation=mode, previousExpiresAt=expires,
             ordersEnabled=False, **COUNTERS)
        return
    renewal_expiry(expires, now, until)
    with renewal_lease(run) as account:
        local = flat_local_state()
        venue = gate._safe_flat_get(RELEASE)
        gate.require(flat_local_state() == local and boot.verify_units(plan) == states
                     and gate._read_hold_for_source(SOURCE)[2] == HOLD, "V4_RENEW_STATE_CHANGED")
        account.assert_held()
        token = sign()
        now = gate._now_ms()
        gate.require(0 <= now - venue["observedAt"] <= 120_000, "V4_RENEW_SIGNED_GET_STALE")
        if mode == "renew-permit":
            new_permit, new_marker = renew_order_documents(permit, marker, now, until, token["nonce"])
            changes = {PERMIT: gate.canonical(new_permit), MARKER: gate.canonical(new_marker)}
            successor = rebind_boot(plan, {path: (files[path][0]["sha256"], gate.sha256(raw))
                                           for path, raw in changes.items()})
            changes[BOOT_PATH] = gate.canonical(successor)
            expiry = new_permit["expiresAt"]
        else:
            new_lease = renew_evidence_lease(lease, now, until, token, signed_plan)
            changes = {LEASE: gate.canonical(new_lease)}
            successor = plan
            expiry = new_lease["expiresAt"] * 1000
        save_recovery(run, files, changes)
        gate.require(all(read_known_file(path, 0) == previous for path, previous in files.items())
                     and flat_local_state() == local and gate._read_hold_for_source(SOURCE)[2] == HOLD,
                     "V4_RENEW_PREDECESSOR_CHANGED")
        account.assert_held()
        try:
            for path, raw in changes.items():
                replace_verified(path, files[path], raw)
            boot.verify_shared(successor)
            gate.require(boot.verify_units(successor) == states, "V4_RENEW_RUNTIME_CHANGED")
            verify_runtime_permit()
            account.assert_held()
        except BaseException:
            try:
                account.assert_held()
                rollback(files, changes)
                boot.verify_shared(plan)
                gate.require(boot.verify_units(plan) == states, "V4_RENEW_ROLLBACK_NOT_VERIFIED")
            except BaseException as error:
                raise RenewalUnsettled("V4_RENEW_ROLLBACK_REQUIRES_RECONCILIATION") from error
            raise
    if mode == "renew-evidence":
        try:
            verify_refreshed_evidence(new_lease)
        except BaseException:
            # The lease grants signed reads only. Restore the predecessor lease
            # without changing the source, other evidence files or the timer.
            rollback(files, changes)
            raise
    gate.require(gate._read_hold_for_source(SOURCE)[2] == HOLD
                 and stable_identity(boot.run_state(UNIT)) == stable_identity(states[SCOPE]),
                 "V4_RENEW_FINAL_STATE_REQUIRES_AUDIT")
    emit(RECEIPTS[mode], sourceSha=SOURCE, operation=mode, ordersEnabled=mode == "renew-permit",
         previousExpiresAt=expires, expiresAt=expiry, pid=int(states[SCOPE]["MainPID"]), holdSha256=HOLD,
         bootSha256=gate.sha256(immutable_bytes(BOOT_PATH, 0o444)), signedFlat=venue, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(candidate) and gate.RUN_ID_RE.fullmatch(run)
                 and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign)
                 and mode in RECEIPTS, "V4_RENEW_ROOT_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    config = validate_plan(raw, stage)
    gate.require(mode == "renew-preflight" or config["operation"] == mode, "V4_RENEW_PLAN_MODE_MISMATCH")
    digest = gate.sha256(raw)

    def sign():
        emit("V4_RENEW_READY_FOR_SIGNATURE", sourceSha=SOURCE, operation=mode)
        return authorize(read_token(), candidate, run, ci, campaign, digest, consume=True,
                         orders_enabled=config["ordersEnabled"])

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    lock_path = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock_path)
    with os.fdopen(os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        if config["operation"] == "rebind-guard":
            import disdex_v4_guard_rebind as guard
            if mode == "rebind-guard":
                guard.execute(config, run, sign)
                return
            _, _, current = guard.snapshot(config)
            flat_local_state()
            venue = gate._safe_flat_get(RELEASE)
            emit(RECEIPTS[mode], sourceSha=SOURCE, ordersEnabled=False, operation="rebind-guard",
                 pid=int(current[SCOPE]["MainPID"]), signedFlat=venue, **COUNTERS)
            return
        if mode == "renew-preflight":
            _, _, states, permit, _, lease, until = snapshot()
            flat_local_state()
            venue = gate._safe_flat_get(RELEASE)
            emit(RECEIPTS[mode], sourceSha=SOURCE, ordersEnabled=False, permitExpiresAt=permit["expiresAt"],
                 evidenceLeaseExpiresAt=lease["expiresAt"] * 1000, certificateValidUntil=until,
                 pid=int(states[SCOPE]["MainPID"]), signedFlat=venue, **COUNTERS)
        else:
            renew(run, digest, mode, sign)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        reason = str(exc).split(":")[0]
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z0-9_]{3,125}", reason) else "V4_RENEW_ROOT_BLOCKED")
