"""Reissue the stopped V4 evidence lease and recover V4 with a signed, protected Q102 peer."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import disdex_q102_protected_stop_cutover as q102
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS, NONCES, PUBLIC_KEY
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one
from disdex_owner_approval import acquire_deployment_lock, unique_json, verify


SCOPE = "V12_V4"
SHA = q102.V4_SHA
RELEASE = gate.RELEASE_ROOT / SHA
UNIT = f"disdex-v12-v4@{SHA}.service"
REFRESH = f"disdex-v4-dynamic-evidence-refresh@{SHA}"
BROKER = f"disdex-v4-rate-budget-broker@{SHA}.service"
CERT = Path("/etc/disdex/v12-v4-production-certification.json")
LEASE = boot.OPS / "refresh-leases" / "v4" / f"{SHA}.json"
COMMIT = Path("/etc/disdex/v12-v4-evidence/refresh-commit.json")
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")
V4_STATE = Path("/var/lib/disdex/v12-v4/orders.json")
OLD_DIR = Path("/etc/disdex/v4-ltc-recovery/c0db4bf7beeb6a59ad8b3bc3bce952fc03cc6670")
ARTIFACTS = Path("/etc/disdex/v4-protected-q102-peer")
BACKUPS = boot.OPS / "v4-protected-q102-peer"
DROPIN = Path("/etc/systemd/system") / (UNIT + ".d") / "zzzzzzzzzzz-aster-capacity-v4.conf"
NAME = "v12-v4-production-runner.ts"
TARGET = RELEASE / "scripts" / NAME
PEER = OLD_DIR / "v12-v4-hype-native-peer.ts.src"
PEER_SHA = "90f94a7d14da39b39af2f273272bc3657045dee9b21f8243965857c03c1d4a4f"
OLD_RUNNER = "96c1f63f44cca459a7dc97ef883b7cb2caa4c7dc0dedc6a0daa6765fd6a77826"
OLD_DROPIN = "e3d9272a07791c4ba4f7053cc7e5f82df66066f7af2827efe3d8c423dfed28eb"
OLD_SUMS = "74e7b6752e158bb15047e59a07fb667d33e21fec92e080e7fd8ec1c98a6b9cf3"
CERT_SHA = "31ead5919567cea8cafc29e1e7677ce784f399e90572a6facd29557d3a65a126"
EXPIRED_SHA = "9b680e6f7039f3e609d5bea6df03005776bf485e1258004fd66634995afc1b79"
BOOT_SHA = "edce9025edc98cf4e101e87eec7ec956bbfd6a83fd00281565cf483cf33e0378"
PATCH_CANDIDATE = "673bda0a5ffd7c930199cf35bf5fc47a2864dd3c"
PATCH_SHA = "4157995fbcadd292107a01b00a07a100ab4912439a4ce360613206254e421409"
Q102_CUTOVER_RUN = "51272440718"


def expected_plan(phase):
    gate.require(phase in ("reissue", "restore"), "V4_Q102_PROTECTED_PHASE_INVALID")
    return {"schema": "disdex-v4-protected-q102-peer/v1", "phase": phase, "scope": SCOPE,
            "runtimeSha": SHA, "bootPlanSha256": BOOT_SHA, "holdSha256": q102.HOLD_SHA,
            "q102CutoverRun": Q102_CUTOVER_RUN, "q102RuntimeSha": q102.Q102_SHA,
            "q102PatchSha256": q102.PATCH_SHA, "oldLeaseSha256": EXPIRED_SHA,
            "certificateSha256": CERT_SHA, "patchCandidateSha": PATCH_CANDIDATE,
            "patchSha256": PATCH_SHA, "ordersEnabled": phase == "restore",
            "existingOrderAuthorityOnly": True}


def trusted_read(path, mode):
    meta, raw = read_known_file(path, 0)
    gate.require(meta and meta["gid"] == 0 and meta["mode"] == mode, "V4_Q102_ROOT_FILE_NOT_TRUSTED")
    return meta, raw


def lease_and_certificate():
    meta, raw = trusted_read(LEASE, 0o600)
    cert_meta, cert_raw = trusted_read(CERT, 0o644)
    gate.require(cert_meta["sha256"] == CERT_SHA, "V4_Q102_CERTIFICATE_CHANGED")
    lease, cert = json.loads(raw), json.loads(cert_raw)
    binding = cert["scopedHold"]
    gate.require(cert["schema"] == "disdex-v12-v4-production-certification/v5" and cert["approvedSha"] == SHA
                 and binding["killSwitchSha256"] == q102.HOLD_SHA and lease["scopedHold"] == binding
                 and lease["schema"] == "disdex-v4-evidence-refresh-lease/v2"
                 and lease["approvedSha"] == SHA and lease["approvedRunner"] == SCOPE
                 and lease["approvedRunners"] == [SCOPE] and lease["approvedShaByRunner"] == {SCOPE: SHA}
                 and lease["scope"] == "V4_EVIDENCE_REFRESH_ONLY" and lease["ordersEnabled"] is False
                 and lease["signatureVerified"] is True and lease["authorizationMethod"] == "OWNER_SIGNED_TOKEN"
                 and lease["repository"] == gate.REPO and lease["route"] == "GITHUB_ACTIONS"
                 and lease["deploymentTarget"] == gate.DEPLOYMENT_TARGET,
                 "V4_Q102_LEASE_OR_CERTIFICATE_BOUNDARY_CHANGED")
    until = int(datetime.fromisoformat(cert["validUntil"].replace("Z", "+00:00")).timestamp())
    return (meta, raw), lease, until


def reissue_document(prior, signed, now, until, digest):
    gate.require(type(prior["approvedAt"]) is int and type(prior["expiresAt"]) is int
                 and 0 < prior["approvedAt"] < prior["expiresAt"] <= now
                 and prior["ordersEnabled"] is signed["ordersEnabled"] is False,
                 "V4_Q102_REISSUE_REQUIRES_EXPIRED_NO_ORDER_LEASE")
    nonce = gate.sha256(signed["nonce"].encode("ascii"))
    gate.require(nonce != prior["approvalNonceDigest"], "V4_Q102_REISSUE_NONCE_REUSED")
    end = min(now + 86_400, until)
    gate.require(end > now + 240, "V4_Q102_CERTIFICATE_WINDOW_INSUFFICIENT")
    return {**prior, "approvedAt": now, "expiresAt": end, "planSha256": digest, "leaseId": nonce[:32],
            "approvalNonceDigest": nonce, "approvalIssuedAt": signed["issuedAt"],
            "approvalExpiresAt": signed["expiresAt"]}


def authorize(args, digest):
    now = boot.now()
    meta, raw = read_known_file(q102.APPROVALS, 1000)
    gate.require(meta is not None, "V4_Q102_OWNER_STORE_UNAVAILABLE")
    rows = [r for r in unique_json(raw) if isinstance(r, dict) and r.get("id") == BUNDLE_GOAL]
    gate.require(len(rows) == 1, "V4_Q102_OWNER_GOAL_NOT_UNIQUE")
    row = rows[0]
    claim = row.get("goalActiveClaim") or {}
    allowed = args.phase == "restore"
    claimed = claim.get("claimedAt")
    gate.require(row.get("goal") == CHARTERS[BUNDLE_GOAL] and row.get("status") == "DISPATCHED"
                 and row.get("requestActor") == gate.OWNER and row.get("ordersEnabled") is True
                 and claim.get("candidateSha") == args.candidate and claim.get("runId") == args.run
                 and claim.get("ciRunId") == args.ci and claim.get("planSha256") == args.campaign
                 and claim.get("ordersEnabled") is allowed and type(claimed) is int
                 and 0 <= now - claimed <= 300_000, "V4_Q102_OWNER_CLAIM_CHANGED")
    gate.root_immutable(PUBLIC_KEY)
    token = sys.stdin.readline(16386).strip()
    data = verify(token, PUBLIC_KEY, gate.REPO, args.candidate, gate.BUNDLE_SCOPE, gate.OWNER, digest,
                  orders_enabled=allowed, now=now//1000)
    gate.require(data["issuedAt"] >= claimed//1000, "V4_Q102_OWNER_SIGNATURE_PREDATES_CLAIM")
    verify(token, PUBLIC_KEY, gate.REPO, args.candidate, gate.BUNDLE_SCOPE, gate.OWNER, digest,
           orders_enabled=allowed, now=now//1000, nonce_dir=NONCES)
    return data


def v4_local_digest():
    meta, raw = read_known_file(V4_STATE, 1000)
    gate.require(meta is not None, "V4_Q102_LOCAL_STATE_UNAVAILABLE")
    book = json.loads(raw)
    data = book["state"]
    gate.require(book["schema"] == 2 and book["releaseSha"] == SHA and not data.get("executionReview")
                 and all(leg["qty"] == 0 and leg["status"] in ("CLOSED", "CANCELLED") for leg in data["legs"].values())
                 and all(i["stage"] == "TERMINAL" for i in book["intents"].values())
                 and all(p["phase"] == "CLOSED" for p in book["protections"].values()),
                 "V4_Q102_UNSETTLED_V4_EXPOSURE")
    return meta["sha256"]


def pending_current():
    pending, _ = gate.read_json(PENDING)
    gate.require(pending.get("schema") == "disdex-pending-exposure/v1"
                 and pending.get("accountScope") == "ASTER_FUTURES"
                 and type(pending.get("updatedAt")) is int and 0 <= boot.now() - pending["updatedAt"] <= 900_000
                 and isinstance(pending.get("entries"), list)
                 and all(row["status"] == "RELEASED" for row in pending["entries"]),
                 "V4_Q102_PENDING_REGISTRY_NOT_FRESH_OR_RELEASED")


def refresh(lease):
    subprocess.run(["/usr/bin/systemctl", "start", REFRESH + ".service"],
                   capture_output=True, check=True, timeout=95)
    evidence = json.loads(immutable_bytes(COMMIT, 0o444))
    gate.require(evidence.get("sha") == SHA and evidence.get("leaseId") == lease["leaseId"]
                 and evidence.get("planSha256") == lease["planSha256"]
                 and evidence.get("leaseExpiresAt") == lease["expiresAt"]
                 and evidence.get("ordersEnabled") is False and evidence.get("authorizesTrading") is False,
                 "V4_Q102_REFRESH_COMMIT_NOT_VERIFIED")
    gate._validate_v4_live_evidence(RELEASE, SHA)


def exact_v4_predecessor():
    config = immutable_bytes(DROPIN, 0o444)
    gate.require(gate.sha256(config) == OLD_DROPIN and q102.bind_target(UNIT, TARGET) == OLD_DIR / (NAME + ".src"),
                 "V4_Q102_PREDECESSOR_DROPIN_CHANGED")
    for path, digest in ((OLD_DIR / (NAME + ".src"), OLD_RUNNER), (PEER, PEER_SHA),
                         (OLD_DIR / "sha256sums", OLD_SUMS)):
        gate.require(gate.sha256(immutable_bytes(path, 0o444)) == digest,
                     "V4_Q102_PREDECESSOR_RUNTIME_CHANGED")
    return config


def render(old, module, sums):
    old_target = f"{OLD_DIR}/{NAME}.src:{TARGET}\n".encode()
    old_checks = f"--check {OLD_DIR}/sha256sums\n".encode()
    gate.require(old.count(old_target) == old.count(old_checks) == 1, "V4_Q102_DROPIN_ANCHOR_MISMATCH")
    return old.replace(old_target, f"{module}:{TARGET}\n".encode()).replace(old_checks, f"--check {sums}\n".encode())


def state_proof(lease, config, peers):
    q102.topology(config, {k: v for k, v in peers.items() if k != SCOPE})
    pending_current()
    q_proof = q102.account_proof(lease, config)
    v_proof = v4_local_digest()
    return q_proof, v_proof


def verify_units(config, *, require_stopped):
    state = boot.inspect_units(config)
    runner, q = state[SCOPE], state[q102.Q102]
    gate.require(runner["OrderPermitCurrent"] and q["OrderPermitCurrent"]
                 and q["ActiveState"] == "active" and q["SubState"] == "running"
                 and int(q["MainPID"]) > 0, "V4_Q102_RUNNING_AUTHORITY_REQUIRED")
    q102.mounted(int(q["MainPID"]), q102.PATCH_SHA)
    if require_stopped:
        q102.stopped(UNIT)
    boot.verify_shared(config)
    return state


def execute(args, config, boot_raw, patch, digest):
    states = verify_units(config, require_stopped=True)
    peer_states = {k: q102.scope_identity(v) for k, v in states.items() if k not in {q102.Q102, SCOPE}}
    q_state = q102.scope_identity(states[q102.Q102])
    gate.require(boot.sysctl("is-active", REFRESH + ".timer") == "active"
                 and boot.sysctl("is-active", BROKER) == "active", "V4_Q102_EVIDENCE_SERVICE_UNAVAILABLE")
    old_config = exact_v4_predecessor()
    file, old_lease, until = lease_and_certificate()
    pending_current()
    q_tick = boot.read_obj(boot.TICKS / "quality102-causal-v1.json")
    q_row = next(x for x in config["runners"] if x["scope"] == q102.Q102)
    gate.require(q_tick.get("status") == "held" and q_tick.get("reason") == "QUALITY102_CAUSAL_V1_POSITION_HELD"
                 and boot.tick_identity_at(q_row, int(states[q102.Q102]["MainPID"]), 0, q_tick),
                 "V4_Q102_NORMAL_DECISION_EVIDENCE_MISSING")
    if args.phase == "reissue":
        gate.require(file[0]["sha256"] == EXPIRED_SHA and old_lease["expiresAt"] <= boot.now() // 1000,
                     "V4_Q102_EXPIRED_PREDECESSOR_CHANGED")
    else:
        gate.require(old_lease["expiresAt"] > boot.now()//1000+240
                     and old_lease["planSha256"] == args.reissue_plan, "V4_Q102_REISSUED_LEASE_NOT_BOUND")
        gate._wait_for_live_dd_observer(SHA, "V4")
        gate._validate_v4_live_evidence(RELEASE, SHA)
    with account_lease(SHA, args.run) as book:
        try:
            prior = state_proof(book, config, peer_states)
            gate.require(q102.scope_identity(boot.run_state(q102.UNIT)) == q_state, "V4_Q102_PEER_PROCESS_CHANGED")
            if args.mode == "preflight":
                return {"status": "V4_Q102_PROTECTED_PREFLIGHT_PASS", "phase": args.phase, **q102.COUNTS}
            signature = authorize(args, digest)
            BACKUPS.mkdir(mode=0o700, exist_ok=True)
            gate.trusted_dir(BACKUPS, 0o700)
            if args.phase == "reissue":
                proposed = reissue_document(old_lease, signature, boot.now()//1000, until, digest)
                capture_known_files(BACKUPS / args.run, (LEASE,), 0)
                gate.require(state_proof(book, config, peer_states) == prior and read_known_file(LEASE, 0) == file,
                             "V4_Q102_REISSUE_PREDECESSOR_CHANGED")
                content = gate.canonical(proposed)
                restore_one(LEASE, content, file[0])
                gate.require(read_known_file(LEASE, 0) == ({**file[0], "sha256": gate.sha256(content)}, content),
                             "V4_Q102_REISSUE_READBACK_CHANGED")
            else:
                started = restore_runtime(args, book, config, boot_raw, patch, digest, prior, peer_states, old_config)
        finally:
            book.release()
    if args.phase == "restore":
        return observe_successor(args, started, prior)
    # The collector signs its normal read-only evidence and takes its own lock.
    refresh(proposed)
    return {"status": "V4_Q102_TIME37_REISSUED", "phase": "reissue", "expiresAt": proposed["expiresAt"],
            "ordersEnabled": False, **q102.COUNTS}


def restore_runtime(args, book, config, boot_raw, patch, digest, prior, peers, old_config):
    # The existing V4 and Q102 permits remain byte-for-byte unchanged.
    ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
    gate.trusted_dir(ARTIFACTS)
    stage = ARTIFACTS / digest
    stage.mkdir(mode=0o755)
    gate.trusted_dir(stage)
    module, sums = stage / (NAME + ".src"), stage / "sha256sums"
    checksums = f"{PEER_SHA}  {PEER}\n{PATCH_SHA}  {module}\n".encode()
    gate.install_exact(module, patch)
    gate.install_exact(sums, checksums)
    dropin = render(old_config, module, sums)
    after = deepcopy(config)
    row = next(r for r in after["runners"] if r["scope"] == SCOPE)
    row["artifacts"] = [[p, gate.sha256(dropin) if p == str(DROPIN) else d] for p, d in row["artifacts"]]
    row["artifacts"] += [[str(module), PATCH_SHA], [str(sums), gate.sha256(checksums)]]
    boot_next = gate.canonical(after)
    original = {p: read_known_file(p, 0) for p in (DROPIN, q102.BOOT)}
    expected = {p: {**original[p][0], "sha256": gate.sha256(data)}
                for p, data in ((DROPIN, dropin), (q102.BOOT, boot_next))}
    prior_path = BACKUPS / args.run
    backup = capture_known_files(prior_path, (DROPIN, q102.BOOT), 0)
    gate.require(original[DROPIN][1] == old_config and original[q102.BOOT][1] == boot_raw
                 and state_proof(book, config, peers) == prior, "V4_Q102_RESTORE_PREDECESSOR_CHANGED")
    try:
        q102.stopped(UNIT)
        restore_one(DROPIN, dropin, original[DROPIN][0])
        restore_one(q102.BOOT, boot_next, original[q102.BOOT][0])
        boot.sysctl("daemon-reload")
        gate.require(q102.bind_target(UNIT, TARGET) == module, "V4_Q102_SUCCESSOR_BIND_NOT_EFFECTIVE")
        book.assert_held()
        action_start = boot.now()
        boot.sysctl("start", UNIT)
        observed = verify_units(after, require_stopped=False)[SCOPE]
        pid = int(observed["MainPID"])
        gate.require(observed["ActiveState"] == "active" and observed["SubState"] == "running" and pid > 0,
                     "V4_Q102_SUCCESSOR_NOT_RUNNING")
        mounted = Path("/proc") / str(pid) / "root" / TARGET.relative_to("/")
        gate.require(gate.sha256(mounted.read_bytes()) == PATCH_SHA
                     and state_proof(book, after, peers) == prior, "V4_Q102_SUCCESSOR_OR_PROTECTION_CHANGED")
        return {"status": "V4_Q102_RESTORE_SIGNED_PASS", "phase": "restore", "pid": pid,
                "actionStartedAt": action_start, "bootSha256": gate.sha256(boot_next), **q102.COUNTS}
    except BaseException:
        book.assert_held()
        boot.sysctl("stop", UNIT)
        q102.stopped(UNIT)
        pending_current()
        gate.require((q102.account_proof(book, config), v4_local_digest()) == prior,
                     "V4_Q102_ROLLBACK_EXPOSURE_CHANGED")
        restore_known_files(prior_path, (DROPIN, q102.BOOT), backup, expected, 0)
        boot.sysctl("daemon-reload")
        raise


def observe_successor(args, started, before):
    config = boot.load_plan(q102.BOOT)
    gate.require(gate.sha256(immutable_bytes(q102.BOOT, 0o444)) == started["bootSha256"],
                 "V4_Q102_SUCCESSOR_BOOT_PLAN_CHANGED")
    row = next(x for x in config["runners"] if x["scope"] == SCOPE)
    times = []
    deadline = time.monotonic() + 400
    while time.monotonic() < deadline:
        state = verify_units(config, require_stopped=False)[SCOPE]
        gate.require(int(state["MainPID"]) == started["pid"] and state["ActiveState"] == "active"
                     and state["NRestarts"] == "0", "V4_Q102_RESTORED_RUNNER_EXITED")
        captured = {}
        stamp = boot.tick_at(row, started["pid"], started["actionStartedAt"], capture=captured)
        tick = captured.get(SCOPE, {})
        if stamp and tick.get("status") == "observing" and tick.get("reason") in (
                "NO_NATIVE_ENTRY_CANDIDATES", "NO_FRESH_NON_DUPLICATE_CANDIDATE", "NO_ACTION"):
            if not times or times[-1] < stamp:
                times.append(stamp)
            if len(times) >= 3:
                with account_lease(SHA, args.run) as book:
                    try:
                        signed = q102.account_proof(book, config)
                        gate.require(signed[0] == before[0][0], "V4_Q102_POSTSTART_PROTECTION_CHANGED")
                    finally:
                        book.release()
                return {**started, "status": "V4_Q102_RESTORE_CYCLES_PASS", "tickTimes": times}
        time.sleep(5)
    raise RuntimeError("V4_Q102_RESTORE_INSTALLED_TICKS_UNCONFIRMED")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("preflight", "apply"), required=True)
    parser.add_argument("--phase", choices=("reissue", "restore"), required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--ci", required=True)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--reissue-plan", required=True)
    args = parser.parse_args()
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(args.candidate)
                 and gate.RUN_ID_RE.fullmatch(args.run) and gate.RUN_ID_RE.fullmatch(args.ci)
                 and gate.SHA256_RE.fullmatch(args.campaign) and gate.SHA256_RE.fullmatch(args.reissue_plan),
                 "V4_Q102_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    manifest = immutable_bytes(stage / "plan.json", 0o400)
    patch = immutable_bytes(stage / "runner.ts", 0o400)
    gate.require(json.loads(manifest) == expected_plan(args.phase) and gate.sha256(patch) == PATCH_SHA,
                 "V4_Q102_PLAN_OR_PAYLOAD_CHANGED")
    with os.fdopen(os.open(boot.OPS / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        baseline = immutable_bytes(q102.BOOT, 0o444)
        config = boot.load_plan(q102.BOOT)
        gate.require(gate.sha256(baseline) == BOOT_SHA and config["holdSha256"] == q102.HOLD_SHA,
                     "V4_Q102_BOOT_PLAN_CHANGED")
        receipt = execute(args, config, baseline, patch, gate.sha256(manifest))
        print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        label = str(error).split(":", 1)[0]
        print(label if re.fullmatch("[A-Z][A-Z0-9_]{3,110}", label) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
