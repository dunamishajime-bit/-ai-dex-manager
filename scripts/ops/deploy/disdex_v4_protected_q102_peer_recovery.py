"""Renew running V4 evidence or recover stopped V4 with a signed, protected Q102 peer."""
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

import disdex_v4_protected_q102_peer_isolation as iso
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
RENEW = "renew-evidence"
RUNNING_BOOT = "5143e2ecb907b928118c85075f8b06640176ef9cad40cc9bd7499f01a580b7e1"
BUNDLE = "f1d2f44ee6be3422af4972beef82172bc47b92bf2017989c68b2cdf16d28d411"
CHILD = "48c282e26d43c5f75fc3d046c9170a4b9744c764f8697edf41e11e4ecce83cb6"
WINDOW = 9 * 3600
ROUND_PHASE = "restore-rounding"
ROUND_PATCH_CANDIDATE = "3b5891b3402beaede92a2d0ab15746724bba168a"
ROUND_PATCH_SHA = "c85e01e9198158e7ab2d46baeddb2ca3fd488eb411a61dfd07bc879855b2d8ef"
ROUND_BOOT_SHA = "efea9a41b3dfe3a53cf3ae6ec3c13dad734eb2e077cc9b8eb02f1cc3584172f0"
ROUND_LEASE_SHA = "945aa87dfa8b0eaac3dd2b7294f421417646eb54089b5bc19bb8a1bde7ef9138"
ROUND_LEDGER_SHA = "ca3bd614272252c01a96f43611b13c4dd62af3f39ed06ef10cda18b00567e157"
ROUND_DIR = Path("/etc/disdex/v4-inj-protected-cutover/4403532a14a9f8972c9cb2759a2f16ec0a5720a1ea1845302d9605c4e44f2dcf")
ROUND_ORDER_CYCLE = Path("/etc/disdex/v4-inj-protected-cutover/226307793b19c7e8f718722b632ce38ec7d9b8fcae474a721940afd259b8aff4/v12-v4-order-cycle.ts.src")


RECHECK = "restore-peer-recheck"
RECHECK_BOOT = "e7e691f5cc51f8f06f0c8e9d6d6291661911b75c622992b05e226f91c97d4b85"
RECHECK_CANDIDATE = "7380215fd67a52b956f09378cbc8af5597616daa"
RECHECK_SHA = "3c90698e4e7f96a3d191b1adb431d258590d8c4a8a2923a7f4de890ae28e6bdd"
RECHECK_LEDGER = "a3fc222c3c4b0e8cbbde955db63540f4145d513baf5a6b3b205045ee25966e48"
RECHECK_PREVIOUS = ARTIFACTS / "49cac99c7abd4b9cfdecbe5c84039edd42cf9ce79ac1207af130acb714ba6758"


def overlay_contract(phase):
    if phase == RECHECK:
        return {**overlay_contract(ROUND_PHASE),
                "dropinSha": "8bfeed764e55da2fa1cc6f923be48459aadbad6c004f2e1f6b55a349bff2d5aa",
                "oldSource": RECHECK_PREVIOUS / "v12-v4-runner-engine.ts.src",
                "oldSourceSha": ROUND_PATCH_SHA, "oldSums": RECHECK_PREVIOUS / "sha256sums",
                "oldSumsSha": "49ae92abccff1183562c134d18cf29c8a984f385153e67fd33afb4fcea949f41",
                "patchSha": RECHECK_SHA}
    if phase == ROUND_PHASE:
        return {
            "dropin": DROPIN.with_name("zzzzzzzzzzzz-inj-entry-reconciliation.conf"),
            "dropinSha": "5a134e1afc4b781dd8e78df8f1ac2beff3992d7adcf217c4e3b3d7b4e7b15a87",
            "target": RELEASE / "lib/v12-v4-runner-engine.ts",
            "oldSource": ROUND_DIR / "v12-v4-runner-engine.ts.src",
            "oldSourceSha": "7c2babe614964a3a2dddc5b941e6edda8c05b220714df8b3ad6a3032aeef4e74",
            "oldSums": ROUND_DIR / "sha256sums",
            "oldSumsSha": "4c6f20a19ba16fdf4a92a6e9f24cab6360b4caa120dadcea9b91b343a8112564",
            "retained": ROUND_ORDER_CYCLE,
            "retainedSha": "3b4f08578f5da05ea87b05c8a3378888dd3b9960e6fcab1e8213755998462ae0",
            "patchSha": ROUND_PATCH_SHA,
        }
    return {"dropin": DROPIN, "dropinSha": OLD_DROPIN, "target": TARGET,
            "oldSource": OLD_DIR / (NAME + ".src"), "oldSourceSha": OLD_RUNNER,
            "oldSums": OLD_DIR / "sha256sums", "oldSumsSha": OLD_SUMS,
            "retained": PEER, "retainedSha": PEER_SHA, "patchSha": PATCH_SHA}



def expected_plan(phase):
    if phase in (iso.V, iso.Q, iso.RV, iso.RQ):
        return iso.plan(sys.modules[__name__], phase)
    gate.require(phase in ("reissue", "restore", ROUND_PHASE, RECHECK, RENEW), "V4_Q102_PROTECTED_PHASE_INVALID")
    plan = {"schema": "disdex-v4-protected-q102-peer/v1", "phase": phase, "scope": SCOPE,
            "runtimeSha": SHA, "bootPlanSha256": BOOT_SHA, "holdSha256": q102.HOLD_SHA,
            "q102CutoverRun": Q102_CUTOVER_RUN, "q102RuntimeSha": q102.Q102_SHA,
            "q102PatchSha256": q102.PATCH_SHA, "oldLeaseSha256": EXPIRED_SHA,
            "certificateSha256": CERT_SHA, "patchCandidateSha": PATCH_CANDIDATE,
            "patchSha256": PATCH_SHA, "ordersEnabled": phase == "restore",
            "existingOrderAuthorityOnly": True}
    if phase in (ROUND_PHASE, RECHECK):
        overlay = overlay_contract(phase)
        plan.update(bootPlanSha256=ROUND_BOOT_SHA, oldLeaseSha256=ROUND_LEASE_SHA,
                    patchCandidateSha=ROUND_PATCH_CANDIDATE, patchSha256=ROUND_PATCH_SHA,
                    ordersEnabled=True, v4LedgerSha256=ROUND_LEDGER_SHA,
                    predecessorModuleSha256=overlay["oldSourceSha"],
                    predecessorDropinSha256=overlay["dropinSha"])
    if phase == RECHECK:
        plan.update(bootPlanSha256=RUNNING_BOOT, patchCandidateSha=RECHECK_CANDIDATE, patchSha256=RECHECK_SHA,
                    v4LedgerSha256=RECHECK_LEDGER, requireNoPending=True, requireV4Flat=True,
                    signedProtectedPeerOnly=True, orderCycleSha256=overlay_contract(phase)["retainedSha"])
    if phase == RENEW:
        plan.update(bootPlanSha256=RECHECK_BOOT, oldLeaseSha256=ROUND_LEASE_SHA,
                    engineSha256=RECHECK_SHA, orderCycleSha256=overlay_contract(ROUND_PHASE)["retainedSha"],
                    bundlePlanSha256=BUNDLE, runnerPlanSha256=CHILD, renewWindowSeconds=WINDOW,
                    minimumRemainingSecondsExclusive=120, maxLeaseSeconds=86400, allowRestart=False,
                    signedProtectedPeerOnly=True, requireNoPending=True, requireV4Flat=True)
    return plan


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
    allowed = expected_plan(args.phase)["ordersEnabled"]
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


def exact_v4_predecessor(phase):
    o = overlay_contract(phase)
    config = immutable_bytes(o["dropin"], 0o444)
    gate.require(gate.sha256(config) == o["dropinSha"] and q102.bind_target(UNIT, o["target"]) == o["oldSource"],
                 "V4_Q102_PREDECESSOR_DROPIN_CHANGED")
    for key in ("oldSource", "retained", "oldSums"):
        gate.require(gate.sha256(immutable_bytes(o[key], 0o444)) == o[key + "Sha"],
                     "V4_Q102_PREDECESSOR_RUNTIME_CHANGED")
    return config


def render(old, module, sums, phase="restore"):
    o = overlay_contract(phase)
    old_target = f'{o["oldSource"]}:{o["target"]}\n'.encode()
    old_checks = f'--check {o["oldSums"]}\n'.encode()
    gate.require(old.count(old_target) == old.count(old_checks) == 1, "V4_Q102_DROPIN_ANCHOR_MISMATCH")
    return old.replace(old_target, f'{module}:{o["target"]}\n'.encode()).replace(old_checks, f"--check {sums}\n".encode())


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
    pair = gate.sha256(gate.canonical(config)) == iso.Q_BOOT
    q102.mounted(int(q["MainPID"]), iso.Q_SHA if pair else q102.PATCH_SHA)
    if require_stopped:
        q102.stopped(UNIT)
    boot.verify_shared(config)
    return state


def renewal_document(old, token, now, cert_end, digest):
    # Same time bounds as scoped renewal. This path cannot issue an expired lease.
    end = old["expiresAt"]
    gate.require(type(end) is int and type(old["approvedAt"]) is int and 0 < old["approvedAt"] <= now
                 and 120 < end - now <= WINDOW and end - old["approvedAt"] <= 86400,
                 "V4_RENEW_OUTSIDE_VALID_WINDOW")
    gate.require(old["ordersEnabled"] is token["ordersEnabled"] is False
                 and token["issuedAt"] <= now < token["expiresAt"], "V4_RENEW_TOKEN_INVALID")
    expiry = min(now + 86400, cert_end)
    nonce = gate.sha256(token["nonce"].encode("ascii"))
    gate.require(expiry > end and nonce != old["approvalNonceDigest"], "V4_RENEW_WINDOW_OR_NONCE_INVALID")
    return {**old, "approvedAt": now, "expiresAt": expiry, "planSha256": digest, "leaseId": nonce[:32],
            "approvalNonceDigest": nonce, "approvalIssuedAt": token["issuedAt"],
            "approvalExpiresAt": token["expiresAt"]}


def check_live_authority():
    from disdex_aster_capacity_cutover_preflight import verify_reservation_off
    from disdex_stable4_dd30_monitor_cutover import verify_running_gross_env
    verify_reservation_off()
    verify_running_gross_env(UNIT, SCOPE)
    gate._validate_v4_live_evidence(RELEASE, SHA)
    permit_path = gate.permit_path(SCOPE, SHA)
    permit = json.loads(trusted_read(permit_path, 0o444)[1])
    marker = json.loads(trusted_read(gate.PERMIT_ROOT / "bundles" / (BUNDLE + ".active.json"), 0o444)[1])
    gate.require(permit["approvalId"] == BUNDLE_GOAL and permit["planSha256"] == CHILD
                 and permit["bundleActivationPlanSha256"] == BUNDLE and marker["expiresAt"] == permit["expiresAt"]
                 and marker["active"] is True, "V4_RENEW_AUTHORITY_CHANGED")
    paths = list(gate.PERMIT_ROOT.glob("*/*.order-enable.json"))
    gate.require(len(paths) <= 512 and [p for p in paths if
                 json.loads(read_known_file(p, 0)[1]).get("bundleActivationPlanSha256") == BUNDLE] == [permit_path],
                 "V4_RENEW_MARKER_NOT_EXCLUSIVE")
    tsx = gate._validate_tsx_runtime_for_release(release=RELEASE, tsx=RELEASE / "node_modules/.bin/tsx")
    script = """
import {readRunnerOrderPermit} from "./lib/runner-order-permit.ts";
const [runtimeSha,planSha256,approvalId] = process.argv.slice(1);
readRunnerOrderPermit({runtimeSha,planSha256,approvalId,runner:"V12_V4",scope:"V12_V4",
 operation:"V12_V4_SCOPED_ORDER_ENABLE"}).then(()=>console.log("VALID")).catch(()=>{process.exitCode=1});
"""
    result = subprocess.run(["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(tsx),
                             "-e", script, SHA, CHILD, BUNDLE_GOAL], cwd=RELEASE, env={"PATH": "/usr/bin:/bin"},
                            text=True, capture_output=True, timeout=20)
    gate.require(result.returncode == 0 and result.stdout.strip() == "VALID", "V4_RENEW_RUNTIME_PERMIT_INVALID")


def running_identity(config):
    current = gate.sha256(immutable_bytes(q102.BOOT, 0o444))
    gate.require(current == gate.sha256(gate.canonical(config))
                 and current in (RECHECK_BOOT, iso.V_BOOT, iso.Q_BOOT),
                 "V4_RENEW_BOOT_CHANGED")
    states = verify_units(config, require_stopped=False)
    for row in config["runners"]:
        key = row["scope"]
        state = states[key]
        pid = int(state["MainPID"])
        gate.require(state["ActiveState"] == "active" and state["SubState"] == "running" and pid > 0,
                     "V4_RENEW_RUNNER_NOT_RUNNING")
        # A disabled H48 peer cannot grant authority. Require fresh proof of its denial.
        if key in (SCOPE, q102.Q102) or not state["OrderPermitCurrent"]:
            tick = boot.read_obj(boot.TICKS / (boot.TAGS[key] + ".json"))
            gate.require(boot.verified_completed_tick(row, pid, 0, tick)
                         and (state["OrderPermitCurrent"] or
                              (key == "HYPE_TREND_LONG" and tick.get("newOrdersAllowed") is False)),
                         "V4_RENEW_PEER_TICK_OR_AUTHORITY_INVALID")
            if key == q102.Q102:
                gate.require(tick.get("status") == "held" and tick.get("reason") == "QUALITY102_CAUSAL_V1_POSITION_HELD",
                             "V4_RENEW_NO_HELD_TICK")
    root = Path("/proc") / states[SCOPE]["MainPID"] / "root" / RELEASE.relative_to("/")
    for rel, expected in (("scripts/" + NAME, PATCH_SHA), ("lib/v12-v4-runner-engine.ts", RECHECK_SHA if current == RECHECK_BOOT else iso.V_SHA),
                          ("lib/v12-v4-order-cycle.ts", overlay_contract(ROUND_PHASE)["retainedSha"])):
        gate.require(gate.sha256((root / rel).read_bytes()) == expected, "V4_RENEW_MOUNT_MISMATCH")
    broker = boot.run_state(BROKER)
    gate.require(broker["ActiveState"] == "active" and broker["SubState"] == "running"
                 and int(broker["MainPID"]) > 0 and broker["WorkingDirectory"] == str(RELEASE)
                 and broker["FragmentPath"] == "/etc/systemd/system/" + BROKER
                 and boot.sysctl("is-active", REFRESH + ".timer") == "active"
                 and boot.sysctl("is-enabled", REFRESH + ".timer") == "enabled", "V4_RENEW_BROKER_OR_TIMER")
    fields = (Path("/proc") / broker["MainPID"] / "environ").read_bytes().split(b"\0")
    for item in (b"DISDEX_V4_BUDGET_BROKER_MODE=LIVE", b"DISDEX_RELEASE_SHA=" + SHA.encode()):
        gate.require([f for f in fields if f.startswith(item.split(b"=")[0] + b"=")] == [item],
                     "V4_RENEW_BROKER_CHANGED")
    return {k: q102.scope_identity(s) + (s["ExecMainStartTimestampMonotonic"], s.get("OrderPermitCurrent"))
            for k, s in {**states, "broker": broker}.items()}


def check_commit(lease):
    commit = json.loads(immutable_bytes(COMMIT, 0o444))
    gate.require(commit["sha"] == SHA and commit["leaseId"] == lease["leaseId"]
                 and commit["leaseExpiresAt"] == lease["expiresAt"] and commit["planSha256"] == lease["planSha256"]
                 and commit["ordersEnabled"] is False and commit["authorizesTrading"] is False,
                 "V4_RENEW_COMMIT_MISMATCH")


def locked_proof(book, config, identity):
    pending_current()
    proof = q102.account_proof(book, config)[0]
    gate.require(proof[-2] == 0 and proof[-1] == "NEW", "V4_RENEW_STOP_IN_TRANSITION")
    gate.require(type(proof[1]) is int and 0 < proof[1] <= boot.now(), "V4_RENEW_POSITION_TIME_INVALID")
    local = v4_local_digest()
    pending_current()
    gate.require(running_identity(config) == identity, "V4_RENEW_IDENTITY_CHANGED")
    gate._validate_live_dd_observer(SHA, "V4")
    book.assert_held()
    return proof, local


def renew_running(args, config, digest):
    previous, old, until = lease_and_certificate()
    now = boot.now() // 1000
    remaining = old["expiresAt"] - now
    phase = getattr(args, "phase", RENEW)
    predecessor = ROUND_LEASE_SHA if phase == RENEW else iso.LEASE_SHA
    gate.require((previous[0]["sha256"] == predecessor or old["planSha256"] == digest)
                 and old["scopedHold"]["runnerPlanSha256"] == CHILD and old["scopedHold"]["bundlePlanSha256"] == BUNDLE
                 and 0 < old["approvedAt"] <= now and remaining > 120 and until > old["expiresAt"],
                 "V4_RENEW_PREDECESSOR_INVALID")
    gate.require(args.mode == "preflight" or remaining <= WINDOW, "V4_RENEW_OUTSIDE_VALID_WINDOW")
    identity = running_identity(config)
    check_commit(old)
    check_live_authority()
    gate._wait_for_live_dd_observer(SHA, "V4")
    receipt = {**q102.COUNTS, "phase": phase, "ordersEnabled": False, "pid": int(identity[SCOPE][2]),
               "previousExpiresAt": old["expiresAt"], "windowOpensAt": old["expiresAt"] - WINDOW}
    attempted = False
    try:
        with account_lease(SHA, args.run) as book:
            try:
                prior = locked_proof(book, config, identity)
                gate.require(read_known_file(LEASE, 0) == previous, "V4_RENEW_LEASE_CHANGED")
                if args.mode == "preflight":
                    left = old["expiresAt"] - boot.now() // 1000
                    gate.require(left > 120, "V4_RENEW_OUTSIDE_VALID_WINDOW")
                    return {**receipt, "status": "V4_Q102_RENEW_READY", "windowOpen": left <= WINDOW}
                token = authorize(args, digest)
                BACKUPS.mkdir(mode=0o700, exist_ok=True)
                gate.trusted_dir(BACKUPS, 0o700)
                capture_known_files(BACKUPS / args.run, (LEASE,), 0)
                gate.require(locked_proof(book, config, identity) == prior and read_known_file(LEASE, 0) == previous,
                             "V4_RENEW_EXPOSURE_OR_LEASE_CHANGED")
                check_commit(old)
                proposed = renewal_document(old, token, boot.now() // 1000, until, digest)
                content = gate.canonical(proposed)
                written = ({**previous[0], "sha256": gate.sha256(content)}, content)
                book.assert_held()
                attempted = True
                restore_one(LEASE, content, previous[0])
            finally:
                book.release()
        # The collector takes its own lock. Release before refreshing.
        gate.require(read_known_file(LEASE, 0) == written, "V4_RENEW_WRITE_NOT_VERIFIED")
        refresh(proposed)
        check_live_authority()
        with account_lease(SHA, args.run) as book:
            try:
                gate.require(locked_proof(book, config, identity) == prior
                             and read_known_file(LEASE, 0) == written, "V4_RENEW_POSTCHECK_CHANGED")
                check_commit(proposed)
            finally:
                book.release()
    except BaseException:
        if not attempted:
            raise
        actual = read_known_file(LEASE, 0)
        if actual == previous:
            raise
        gate.require(actual == written, "V4_RENEW_ROLLBACK_CONFLICT")
        restore_one(LEASE, previous[1], previous[0])
        gate.require(read_known_file(LEASE, 0) == previous, "V4_RENEW_ROLLBACK_NOT_VERIFIED")
        refresh(old)
        raise
    return {**receipt, "status": "V4_Q102_TIME37_RENEWED", "expiresAt": proposed["expiresAt"]}


def execute(args, config, boot_raw, patch, digest):
    if args.phase in (iso.V, iso.Q):
        return iso.execute(sys.modules[__name__], args, config, boot_raw, patch, digest)
    if args.phase in (RENEW, iso.RV, iso.RQ):
        return renew_running(args, config, digest)
    states = verify_units(config, require_stopped=True)
    peer_states = {k: q102.scope_identity(v) for k, v in states.items() if k not in {q102.Q102, SCOPE}}
    q_state = q102.scope_identity(states[q102.Q102])
    gate.require(boot.sysctl("is-active", REFRESH + ".timer") == "active"
                 and boot.sysctl("is-active", BROKER) == "active", "V4_Q102_EVIDENCE_SERVICE_UNAVAILABLE")
    if args.phase == RECHECK:
        for row in config["runners"]:
            state = states[row["scope"]]
            if row["scope"] == SCOPE:
                continue
            gate.require(state["ActiveState"] == "active" and state["SubState"] == "running"
                         and int(state["MainPID"]) > 0, "V4_RECHECK_PEER_NOT_RUNNING")
            if not state["OrderPermitCurrent"]:
                tick = boot.read_obj(boot.TICKS / (boot.TAGS[row["scope"]] + ".json"))
                gate.require(row["scope"] == "HYPE_TREND_LONG" and tick.get("newOrdersAllowed") is False
                             and boot.verified_completed_tick(row, int(state["MainPID"]), 0, tick),
                             "V4_RECHECK_PEER_NOT_DENIED")
    old_config = exact_v4_predecessor(args.phase)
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
            if args.phase in (ROUND_PHASE, RECHECK):
                gate.require(file[0]["sha256"] == ROUND_LEASE_SHA
                             and prior[1] == expected_plan(args.phase)["v4LedgerSha256"]
                             and (args.phase != RECHECK or prior[0][0][-2:] == (0, "NEW")),
                             "V4_Q102_ROUNDING_PREDECESSOR_CHANGED")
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
    if args.phase != "reissue":
        return observe_successor(args, started, prior)
    # The collector signs its normal read-only evidence and takes its own lock.
    refresh(proposed)
    return {"status": "V4_Q102_TIME37_REISSUED", "phase": "reissue", "expiresAt": proposed["expiresAt"],
            "ordersEnabled": False, **q102.COUNTS}


def restore_runtime(args, book, config, boot_raw, patch, digest, prior, peers, old_config):
    # The existing V4 and Q102 permits remain byte-for-byte unchanged.
    o = overlay_contract(args.phase)
    target, dropin_path, patch_sha = o["target"], o["dropin"], o["patchSha"]
    ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
    gate.trusted_dir(ARTIFACTS)
    stage = ARTIFACTS / digest
    stage.mkdir(mode=0o755)
    gate.trusted_dir(stage)
    module, sums = stage / (target.name + ".src"), stage / "sha256sums"
    checksums = f'{o["retainedSha"]}  {o["retained"]}\n{patch_sha}  {module}\n'.encode()
    gate.install_exact(module, patch)
    gate.install_exact(sums, checksums)
    dropin = render(old_config, module, sums, args.phase)
    after = deepcopy(config)
    row = next(r for r in after["runners"] if r["scope"] == SCOPE)
    row["artifacts"] = [[p, gate.sha256(dropin) if p == str(dropin_path) else d] for p, d in row["artifacts"]]
    row["artifacts"] += [[str(module), patch_sha], [str(sums), gate.sha256(checksums)]]
    boot_next = gate.canonical(after)
    if args.phase == RECHECK:
        gate.require(gate.sha256(boot_next) == RECHECK_BOOT, "V4_Q102_RECHECK_SUCCESSOR_NOT_BOUND")
    original = {p: read_known_file(p, 0) for p in (dropin_path, q102.BOOT)}
    expected = {p: {**original[p][0], "sha256": gate.sha256(data)}
                for p, data in ((dropin_path, dropin), (q102.BOOT, boot_next))}
    prior_path = BACKUPS / args.run
    backup = capture_known_files(prior_path, (dropin_path, q102.BOOT), 0)
    gate.require(original[dropin_path][1] == old_config and original[q102.BOOT][1] == boot_raw
                 and state_proof(book, config, peers) == prior, "V4_Q102_RESTORE_PREDECESSOR_CHANGED")
    try:
        q102.stopped(UNIT)
        restore_one(dropin_path, dropin, original[dropin_path][0])
        restore_one(q102.BOOT, boot_next, original[q102.BOOT][0])
        boot.sysctl("daemon-reload")
        gate.require(q102.bind_target(UNIT, target) == module, "V4_Q102_SUCCESSOR_BIND_NOT_EFFECTIVE")
        book.assert_held()
        action_start = boot.now()
        boot.sysctl("start", UNIT)
        observed = verify_units(after, require_stopped=False)[SCOPE]
        pid = int(observed["MainPID"])
        gate.require(observed["ActiveState"] == "active" and observed["SubState"] == "running" and pid > 0,
                     "V4_Q102_SUCCESSOR_NOT_RUNNING")
        mounted = Path("/proc") / str(pid) / "root" / target.relative_to("/")
        gate.require(gate.sha256(mounted.read_bytes()) == patch_sha
                     and state_proof(book, after, peers) == prior, "V4_Q102_SUCCESSOR_OR_PROTECTION_CHANGED")
        return {"status": "V4_Q102_RESTORE_SIGNED_PASS", "phase": args.phase, "pid": pid,
                "actionStartedAt": action_start, "bootSha256": gate.sha256(boot_next), **q102.COUNTS}
    except BaseException:
        book.assert_held()
        boot.sysctl("stop", UNIT)
        q102.stopped(UNIT)
        pending_current()
        gate.require((q102.account_proof(book, config), v4_local_digest()) == prior,
                     "V4_Q102_ROLLBACK_EXPOSURE_CHANGED")
        restore_known_files(prior_path, (dropin_path, q102.BOOT), backup, expected, 0)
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
    parser.add_argument("--phase", choices=("reissue", "restore", ROUND_PHASE, RECHECK, RENEW, iso.V, iso.Q, iso.RV, iso.RQ), required=True)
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
    plan = expected_plan(args.phase)
    gate.require(json.loads(manifest) == plan and gate.sha256(patch) == plan["patchSha256"],
                 "V4_Q102_PLAN_OR_PAYLOAD_CHANGED")
    with os.fdopen(os.open(boot.OPS / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        baseline = immutable_bytes(q102.BOOT, 0o444)
        config = boot.load_plan(q102.BOOT)
        gate.require(gate.sha256(baseline) == plan["bootPlanSha256"] and config["holdSha256"] == q102.HOLD_SHA,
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
