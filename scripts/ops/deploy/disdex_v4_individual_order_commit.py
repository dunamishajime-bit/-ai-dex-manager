"""Publish one V4 order grant while preserving the existing peer grants."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import signal
import stat
import subprocess
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_dd30_monitor_cutover as monitor
import disdex_v4_scoped_refresh_schedule as refresh
from disdex_v4_companion_dd import OWNER_KEY, ROOT, digest, read_trusted, require, verify

RUNNER = "V12_V4"
OPERATION = "V12_V4_SCOPED_ORDER_ENABLE"
RUNTIME = "c23a63e8e89c9869869c42de1df0a90d9261b23b"
OLD = gate.BUNDLE_SOURCE_SHA
GOAL = "1131b085-bddb-4089-a711-ca840d0d92ef"
TRANSACTIONS = ROOT / "v4-individual-order"
OWNER_STORE = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
CERTIFICATE = Path("/etc/disdex/v12-v4-production-certification.json")
SCHEMA = "disdex-v4-individual-order-commit/v1"
COUNTERS = ("ordersSent", "cancelsSent", "positionChangesSent")
WARMUP_ARTIFACTS = ("overlay_source", "permit_module", "env", "dropin", "permit")
WARMUP_LIMIT_MS = 16 * 60_000


def bound_members(bundle, existing, plan):
    require(bundle.get("schema") == "STABLE4_RUNNER_BUNDLE_MANIFEST_V1"
            and bundle.get("sourceSha") == RUNTIME and bundle.get("scope") == gate.BUNDLE_SCOPE
            and bundle.get("ordersEnabled") is True and bundle.get("operation") == gate.BUNDLE_OPERATION
            and bundle.get("safety", {}).get("globalHold") == "must_remain_active"
            and bundle.get("safety", {}).get("residentStop") == "preserve"
            and bundle.get("safety", {}).get("h48") == "separate_exact_scope", "V4_ORDER_BUNDLE_INVALID")
    members = [{key: row[key] for key in ("runner", "sourceSha", "planSha256")} for row in bundle["runners"]]
    old_rows = [{key: row[key] for key in ("runner", "sourceSha", "planSha256")} for row in gate.BUNDLE_ENTRIES]
    require(sorted(existing, key=lambda row: row["runner"]) == sorted(old_rows, key=lambda row: row["runner"]),
            "V4_ORDER_EXISTING_BUNDLE_INVALID")
    expected = [{**row, "sourceSha": RUNTIME, "planSha256": plan["runnerPlanSha256"]}
                if row["runner"] == RUNNER else row for row in old_rows]
    require(sorted(members, key=lambda row: row["runner"]) == sorted(expected, key=lambda row: row["runner"]),
            "V4_ORDER_BUNDLE_MEMBER_MISMATCH")
    return members


def valid_ready_tick(tick):
    status, reason = tick.get("status"), tick.get("reason", "")
    return ((status in ("observing", "no-change") and reason in
             ("NO_NATIVE_ENTRY_CANDIDATES", "NO_FRESH_NON_DUPLICATE_CANDIDATE", "V4_NO_SIGNAL"))
            or status == "blocked" and reason == "SHARED_KILL_SWITCH_ACTIVE:" + gate.HOLD_REASON)


def plan_from_packet(packet):
    plan_raw = read_trusted(packet / "plan.json", 65_536)
    plan = json.loads(plan_raw)
    hashes = {"bundlePlanSha256", "runnerPlanSha256", "killSwitchSha256", "certificateSha256",
              "previousPermitSha256", "previousActivationSha256"}
    require(set(plan) == {"schema", "sourceSha", "scope", "operation", "ordersEnabled", "previousSourceSha"} | hashes
            and plan.get("schema") == SCHEMA and plan.get("sourceSha") == RUNTIME
            and plan.get("previousSourceSha") == OLD and plan.get("scope") == RUNNER
            and plan.get("operation") == OPERATION and plan.get("ordersEnabled") is True
            and all(gate.SHA256_RE.fullmatch(str(plan[key])) for key in hashes), "V4_ORDER_PLAN_INVALID")
    bundle_raw = read_trusted(packet / "bundle-plan.json", 65_536)
    require(digest(bundle_raw) == plan["bundlePlanSha256"], "V4_ORDER_PLAN_BUNDLE_CHANGED")
    return plan_raw, plan, json.loads(bundle_raw)


def claim(control, campaign_sha, run, active, *, expired=False):
    value = json.loads(read_trusted(OWNER_STORE, 8_000_000, owners=(0, 1000)))
    rows = [row for row in value if row.get("id") == GOAL]
    require(len(rows) == 1, "V4_ORDER_OWNER_GOAL_NOT_UNIQUE")
    row = rows[0]
    goal = row.get("goal") or {}
    status = "DISPATCHED" if active else "APPROVED"
    require(row.get("status") == status and goal.get("kind") == "RESTORE_RUNNER_LIVE"
            and goal.get("operation") == OPERATION and goal.get("scope") == goal.get("subject") == RUNNER
            and goal.get("ordersEnabled") is True, "V4_ORDER_OWNER_GOAL_NOT_APPROVED")
    if active:
        lease = row.get("goalActiveClaim") or {}
        claimed_at = lease.get("claimedAt")
        age = gate._now_ms() - claimed_at if type(claimed_at) is int else -1
        require(lease.get("candidateSha") == control and lease.get("planSha256") == campaign_sha
                and lease.get("runId") == run and lease.get("ordersEnabled") is True
                and (age > 300_000 if expired else 0 <= age <= 300_000),
                "V4_ORDER_OWNER_CLAIM_CHANGED")
    else:
        require(not row.get("goalActiveClaim"), "V4_ORDER_OWNER_CLAIM_CHANGED")


def current_authority(plan, bundle):
    activation_path = gate._bundle_activation_path()
    old_permit_path = gate.permit_path(RUNNER, OLD)
    authority = {activation_path: read_trusted(activation_path, 65_536),
                 old_permit_path: read_trusted(old_permit_path, 65_536)}
    require(digest(authority[activation_path]) == plan["previousActivationSha256"]
            and digest(authority[old_permit_path]) == plan["previousPermitSha256"], "V4_ORDER_EXISTING_GRANT_CHANGED")
    hold, hold_raw, hold_digest = gate._read_hold_for_source(RUNTIME)
    require(hold_digest == plan["killSwitchSha256"], "V4_ORDER_HOLD_CHANGED")
    activation = json.loads(authority[activation_path])
    require(activation.get("active") is True and activation.get("executionPlanSha256") == gate.BUNDLE_PLAN_SHA256
            and activation.get("killSwitchSha256") == hold_digest
            and type(activation.get("expiresAt")) is int and activation["expiresAt"] > gate._now_ms(),
            "V4_ORDER_EXISTING_BUNDLE_INVALID")
    members = bound_members(bundle, activation["runners"], plan)
    old_id = activation.get("approvalId")
    for row in gate.BUNDLE_ENTRIES:
        runner = row["runner"]
        path = gate.permit_path(runner, row["sourceSha"])
        raw = read_trusted(path, 65_536)
        gate.validate_runner_permit(
            json.loads(raw), runner=runner, source_sha=row["sourceSha"], plan_sha256=row["planSha256"],
            scope=runner, operation=gate.RUNNER_SPECS[runner]["operation"], approval_id=old_id,
            kill_switch=hold, kill_switch_sha256=hold_digest, now_ms=gate._now_ms())
        require(path not in authority or authority[path] == raw, "V4_ORDER_EXISTING_GRANT_CHANGED")
        authority[path] = raw
    return members, authority, hold, hold_raw


def validate_certificate_binding(plan):
    raw = read_trusted(CERTIFICATE, 262_144)
    require(digest(raw) == plan["certificateSha256"], "V4_ORDER_CERTIFICATE_CHANGED")
    certificate = json.loads(raw)
    require(certificate.get("schema") == "disdex-v12-v4-production-certification/v5"
            and certificate.get("approvedSha") == RUNTIME
            and certificate.get("scopedHold") == {key: plan[key] for key in
                                                ("bundlePlanSha256", "runnerPlanSha256", "killSwitchSha256")},
            "V4_ORDER_CERTIFICATE_BINDING_MISMATCH")


def validate_certificate(plan):
    validate_certificate_binding(plan)
    gate._validate_v4_live_evidence(gate.RELEASE_ROOT / RUNTIME, RUNTIME)


def wait_for_ready(state, token_deadline, hold_sha=None):
    last = 0
    ticks = []
    while gate._now_ms() < token_deadline - 15_000:
        if hold_sha:
            require(gate._read_hold_for_source(RUNTIME)[2] == hold_sha, "V4_ORDER_EXISTING_GRANTS_OR_HOLD_CHANGED")
        current = gate._service_runtime_snapshot(state["unit"])
        require(current["activeState"] == "active" and current["subState"] == "running"
                and current["pid"] == state["postActivationPid"]
                and current["nRestarts"] == state["postActivationNRestarts"], "V4_ORDER_RUNTIME_CHANGED")
        checked = gate._read_bundle_live_tick(state)
        if checked and checked["lastTickAt"] > last:
            last = checked["lastTickAt"]
            raw = monitor.read_json(monitor.evidence_paths(RUNTIME)[RUNNER])
            if raw.get("tickCompletedAt") == last and valid_ready_tick(raw):
                gate._validate_shared_safety()
                gate._safe_flat_get(gate.RELEASE_ROOT / RUNTIME)
                ticks.append(checked)
                if len(ticks) == 3:
                    return ticks
        time.sleep(4)
    raise ValueError("V4_ORDER_THREE_HEALTHY_CYCLES_NOT_PROVEN")


def verify_installed_runtime(state, plan):
    release = state["locations"]["release"]
    tsx = gate._validate_tsx_runtime_for_release(release=release, tsx=release / "node_modules/.bin/tsx")
    probe = """
import { readRunnerOrderPermit } from "./lib/runner-order-permit.ts";
import { assertV4ScopedHoldPermit } from "./lib/v12-v4-scoped-hold-evidence.ts";
async function main() {
  const binding = JSON.parse(process.env.V4_EXPECTED_BINDING);
  const permit = await readRunnerOrderPermit({runtimeSha:process.env.V4_EXPECTED_SHA,runner:"V12_V4",
    scope:"V12_V4",operation:"V12_V4_SCOPED_ORDER_ENABLE",planSha256:binding.runnerPlanSha256,
    approvalId:process.env.V4_EXPECTED_APPROVAL});
  assertV4ScopedHoldPermit(permit,binding);
  console.log("V4_SCOPED_ORDER_PATH_VERIFIED");
}
main().catch(() => process.exitCode=1);
"""
    env = {"PATH": "/usr/bin:/bin", "V4_EXPECTED_SHA": RUNTIME, "V4_EXPECTED_APPROVAL": GOAL,
           "V4_EXPECTED_BINDING": json.dumps({key: plan[key] for key in
                                            ("bundlePlanSha256", "runnerPlanSha256", "killSwitchSha256")})}
    result = subprocess.run(["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(tsx), "-e", probe],
                            cwd=release, env=env, capture_output=True, text=True, timeout=25)
    require(result.returncode == 0 and result.stdout.strip() == "V4_SCOPED_ORDER_PATH_VERIFIED",
            "V4_ORDER_RUNTIME_AUTHORITY_READBACK_FAILED")
    current = gate._service_runtime_snapshot(state["unit"])
    require(current["pid"] == state["postActivationPid"] and current["activeState"] == "active"
            and current["nRestarts"] == state["postActivationNRestarts"], "V4_ORDER_RUNTIME_CHANGED")


def activate(packet, control, campaign_sha, run, mode, token):
    plan_raw, plan, bundle = plan_from_packet(packet)
    if mode == "reconcile":
        return verify_cancelled_warmup_rollback(plan, control, campaign_sha, run)
    execute = mode != "preflight"
    if execute:
        read_trusted(OWNER_KEY, 16_384)
        signed = verify(token, OWNER_KEY, gate.REPO, control, RUNNER, gate.OWNER, digest(plan_raw),
                        nonce_dir=ROOT / "nonces", orders_enabled=True)
    claim(control, campaign_sha, run, execute)
    release = gate.RELEASE_ROOT / RUNTIME
    unit = gate.RUNNER_SPECS[RUNNER]["unit_template"].format(sha=RUNTIME)
    old_unit = gate.RUNNER_SPECS[RUNNER]["unit_template"].format(sha=OLD)
    refresh.assert_root_mask(old_unit)
    pins = json.loads(read_trusted(monitor.PINS, 131_072))["runners"]
    pin = pins[RUNNER]
    require(pin.get("sha") == RUNTIME and pin.get("serviceUnit") == unit and pin.get("monitorOnly") is True
            and pin.get("releaseRoot") == str(release), "V4_ORDER_MONITOR_PIN_CHANGED")
    release_raw = gate._validate_candidate_source(RUNTIME)
    pid = gate._validate_service_before(unit, release)
    validate_service_phase(unit, mode)
    monitor.verify_running_gross_env(unit, RUNNER)
    gate._validate_common_wiring(unit, RUNNER)
    gate._validate_shared_safety()
    gate._validate_live_dd_observer(RUNTIME, "V4")
    validate_certificate_binding(plan)
    members, previous, hold, hold_raw = current_authority(plan, bundle)
    venue = gate._safe_flat_get(release)
    locations = gate._permit_locations(RUNNER, RUNTIME)
    activation = gate.PERMIT_ROOT / "bundles" / (plan["bundlePlanSha256"] + ".active.json")
    ready = TRANSACTIONS / (plan["bundlePlanSha256"] + ".ready.json")
    if mode == "commit":
        validate_certificate(plan)
        return commit_warmed_order(ready, activation, locations, unit, plan, members, control, campaign_sha, run, signed)
    require(not ready.exists() and not ready.is_symlink(), "V4_ORDER_ALREADY_WARMED")
    for path in (activation, *(locations[key] for key in
                  ("overlay_source", "v96_overlay", "permit_module", "env", "dropin", "permit", "receipt"))):
        require(not path.exists() and not path.is_symlink(), "V4_ORDER_TARGET_AUTHORITY_ALREADY_PRESENT")
    if mode == "recover-lease":
        return restore_monitor_after_lease_recovery(plan, release, unit, run, signed)
    validate_certificate(plan)
    if not execute:
        return {"status": "V4_INDIVIDUAL_ORDER_PREFLIGHT_PASS", "sourceSha": RUNTIME,
                "ordersEnabled": False, **dict.fromkeys(COUNTERS, 0)}
    try:
        if mode == "warmup":
            recover_previous_v4_lock(release, unit, run)
        return install_order_authority(plan, bundle, members, previous, hold, hold_raw, venue, release_raw, locations,
                                       activation, unit, old_unit, pid, control, campaign_sha, run, signed,
                                       ready=ready if mode == "warmup" else None)
    except Exception:
        # If reconciliation could not finish after stopping V4, restore the
        # unchanged monitor entrypoint. Never restart after a marker exists.
        if mode == "warmup" and not activation.exists() and not activation.is_symlink() and not monitor.unit_active(unit):
            gate.systemctl("start", unit)
        raise


def validate_service_phase(unit, mode):
    if mode != "commit":
        monitor.verify_environment(unit, RUNNER)
        return
    settings = shlex.split(gate._service_property(unit, "Environment"))
    for key, value in (("V12_V4_OPERATION_MODE", "CERTIFIED"), ("V12_V4_ORDERS_ENABLED", "true")):
        require([item for item in settings if item.startswith(key + "=")] == [f"{key}={value}"],
                "V4_COMMIT_STAGED_ENVIRONMENT_MISMATCH")


def verify_cancelled_warmup_rollback(plan, control, campaign_sha, run):
    claim(control, campaign_sha, run, True, expired=True)
    locations = gate._permit_locations(RUNNER, RUNTIME)
    activation = gate.PERMIT_ROOT / "bundles" / (plan["bundlePlanSha256"] + ".active.json")
    ready = TRANSACTIONS / (plan["bundlePlanSha256"] + ".ready.json")
    paths = (activation, ready, locations["receipt"], locations["v96_overlay"],
             *(locations[key] for key in WARMUP_ARTIFACTS))
    require(all(not path.exists() and not path.is_symlink() for path in paths),
            "V4_CANCELLED_WARMUP_ROLLBACK_NOT_PROVEN")
    unit = str(locations["unit"])
    gate._validate_service_before(unit, locations["release"])
    require(gate._read_hold_for_source(RUNTIME)[2] == plan["killSwitchSha256"], "V4_ORDER_HOLD_CHANGED")
    return {"status": "V4_CANCELLED_WARMUP_ROLLED_BACK", "sourceSha": RUNTIME,
            "ordersEnabled": False, **dict.fromkeys(COUNTERS, 0)}


def restore_monitor_after_lease_recovery(plan, release, unit, run, signed):
    require(gate._now_ms() < signed["expiresAt"] * 1000, "V4_ORDER_TOKEN_EXPIRED_BEFORE_RECOVERY")
    try:
        require(recover_previous_v4_lock(release, unit, run), "V4_EXPIRED_LOCK_RECOVERY_NOT_PROVEN")
    finally:
        if not monitor.unit_active(unit):
            gate.systemctl("start", unit)
    gate._validate_service_before(unit, release)
    require(gate._read_hold_for_source(RUNTIME)[2] == plan["killSwitchSha256"], "V4_ORDER_HOLD_CHANGED")
    return {"status": "V4_EXPIRED_LEASE_RECOVERED_NO_AUTHORITY", "sourceSha": RUNTIME,
            "ordersEnabled": False, **dict.fromkeys(COUNTERS, 0)}


def is_expired_v4_lock(value, now):
    expiry = value.get("expiresAt")
    return (value.get("schema") == "disdex-account-lock/v1" and value.get("accountScope") == "ASTER_FUTURES"
            and value.get("ownerId") == "V12_V4_RUNNER" and type(expiry) is int and 0 < expiry <= now
            and value.get("reservations") == [])


def recover_previous_v4_lock(release, unit, run):
    try:
        raw = read_trusted(monitor.ACCOUNT_LOCK, 262_144, owners=(0, 1000))
    except FileNotFoundError:
        return False
    if not is_expired_v4_lock(json.loads(raw), gate._now_ms()):
        return False
    _, baseline = monitor.signed_get()
    require(monitor.recover_expired_account_lock(release, run, old_v4_unit=unit,
                                                baseline_inventory=baseline),
            "V4_EXPIRED_LOCK_RECOVERY_NOT_PROVEN")
    print("V4_EXPIRED_LEASE_ARCHIVED_AFTER_THREE_SIGNED_GETS", file=sys.stderr, flush=True)
    return True


def build_activation_dropin(unit, locations):
    dropin = gate.build_dropin(unit=unit, runner=RUNNER, source_sha=RUNTIME,
                               overlay_source=locations["overlay_source"], base_target=locations["common"],
                               env_file=locations["env"], gross_environment=monitor.adopted_gross_env(RUNNER))
    mount = f"BindReadOnlyPaths={gate.H48_RUNTIME_EVIDENCE_ROOT}:{gate.H48_PRIVATE_EVIDENCE_ROOT}\n"
    return dropin + mount.encode("ascii")


def validate_running_hold_path(pid):
    fields = (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    require(all([part for part in fields if part.startswith((key + "=").encode("ascii"))]
                == [f"{key}={gate.HOLD_PATH.as_posix()}".encode("ascii")] for key in gate.V4_HOLD_PATH_ENV),
            "V4_CANONICAL_HOLD_PATH_NOT_ACTIVE")


def validate_warmed_process(receipt, snapshot, run, now):
    cycles = receipt.get("cycles")
    started, observed = receipt.get("startedAt"), receipt.get("observedAt")
    require(type(started) is int and type(observed) is int and 0 <= now - observed <= 300_000
            and snapshot.get("activeState") == "active" and snapshot.get("subState") == "running"
            and type(receipt.get("pid")) is int and receipt["pid"] > 0 and receipt["pid"] == snapshot["pid"]
            and receipt.get("nRestarts") == snapshot["nRestarts"] and receipt.get("runId") != run
            and isinstance(cycles, list) and len(cycles) == 3, "V4_WARMUP_PROOF_INVALID")
    stamps = [cycle.get("lastTickAt") for cycle in cycles]
    require(all(type(stamp) is int for stamp in stamps) and started <= stamps[0] < stamps[1] < stamps[2] <= observed,
            "V4_WARMUP_PROOF_INVALID")


def revalidate_warmed_cycles(receipt, snapshot, run, now, tick, process_started_at):
    # The original Root proof still attests three actual cycles. Reuse only
    # the two newest cycles after independently proving one newer cycle from
    # the same continuously running unit. Never renew proof by age alone.
    validate_warmed_process(receipt, snapshot, run, receipt["observedAt"])
    previous = receipt["cycles"]
    newest = tick["lastTickAt"]
    require(receipt["startedAt"] - 1500 <= process_started_at <= previous[0]["lastTickAt"]
            and previous[-1]["lastTickAt"] < newest <= now and now - newest <= 150_000,
            "V4_WARMUP_NEW_CYCLE_NOT_PROVEN")
    refreshed = {**receipt, "observedAt": now, "cycles": previous[-2:] + [tick]}
    validate_warmed_process(refreshed, snapshot, run, now)
    return refreshed["cycles"]


def publish_activation(activation, state, plan, members, permit, control, campaign_sha, run, signed, ticks):
    claim(control, campaign_sha, run, True)
    now = gate._now_ms()
    require(now < signed["expiresAt"] * 1000, "V4_ORDER_TOKEN_EXPIRED_BEFORE_COMMIT")
    raw = gate.canonical({"schema": "disdex-runner-bundle-activation/v1",
        "operator": "disdex-runner-bundle-order-enable", "scope": gate.BUNDLE_SCOPE,
        "executionPlanSha256": plan["bundlePlanSha256"], "approvalId": GOAL,
        "killSwitchSha256": plan["killSwitchSha256"], "active": True, "issuedAt": now,
        "expiresAt": permit["expiresAt"], "runners": members})
    try:
        # Existing siblings keep resolving to the previous bundle.
        gate._publish_bundle_activation(activation, raw, plan_sha256=plan["bundlePlanSha256"])
        verify_installed_runtime(state, plan)
    except Exception:
        if not activation.is_file() or activation.read_bytes() != raw:
            raise
        return {"status": "V4_ORDER_COMMITTED_REQUIRES_AUDIT", "sourceSha": RUNTIME,
                "ordersEnabled": True, **dict.fromkeys(COUNTERS, 0)}
    return {"status": "V4_INDIVIDUAL_ORDER_COMMITTED", "sourceSha": RUNTIME, "ordersEnabled": True,
            "activationSha256": digest(raw), "pid": state["postActivationPid"],
            "processingCycles": ticks, **dict.fromkeys(COUNTERS, 0)}


def commit_warmed_order(ready, activation, locations, unit, plan, members, control, campaign_sha, run, signed):
    require(not activation.exists() and not activation.is_symlink(), "V4_ORDER_TARGET_AUTHORITY_ALREADY_PRESENT")
    ready_proof = json.loads(read_trusted(ready, 16_384))
    require(ready_proof.get("schema") == "disdex-v4-preactivation-evidence/v1"
            and ready_proof.get("sourceSha") == RUNTIME and ready_proof.get("control") == control
            and ready_proof.get("campaignSha") == campaign_sha
            and ready_proof.get("bundlePlanSha256") == plan["bundlePlanSha256"], "V4_WARMUP_IDENTITY_MISMATCH")
    expected = ready_proof.get("artifacts")
    artifact_hashes = {key: digest(read_trusted(locations[key], 262_144)) for key in WARMUP_ARTIFACTS}
    require(artifact_hashes == expected, "V4_WARMUP_ARTIFACTS_CHANGED")
    snapshot = gate._service_runtime_snapshot(unit)
    observed_at = ready_proof.get("observedAt")
    now = gate._now_ms()
    require(type(observed_at) is int and 0 < observed_at <= now, "V4_WARMUP_PROOF_INVALID")
    expired = now - observed_at > 300_000
    validate_warmed_process(ready_proof, snapshot, run, observed_at if expired else now)
    pid = ready_proof["pid"]
    monitor.verify_running_gross_env(unit, RUNNER)
    validate_running_hold_path(pid)
    require(gate._namespace_hash(pid, locations["overlay_source"]) == artifact_hashes["overlay_source"],
            "V4_ORDER_OVERLAY_NOT_ACTIVE")
    state = {"unit": unit, "sourceSha": RUNTIME, "runner": RUNNER, "locations": locations,
             "postActivationPid": pid, "postActivationNRestarts": ready_proof["nRestarts"],
             "liveStartRequestedAt": ready_proof["startedAt"]}
    tick = gate._read_bundle_live_tick(state)
    raw_tick = monitor.read_json(monitor.evidence_paths(RUNTIME)[RUNNER])
    now = gate._now_ms()
    require(tick is not None and tick["lastTickAt"] >= ready_proof["cycles"][-1]["lastTickAt"]
            and 0 <= now - tick["lastTickAt"] <= 150_000 and raw_tick.get("tickCompletedAt") == tick["lastTickAt"]
            and raw_tick.get("newOrdersAllowed") is False and valid_ready_tick(raw_tick),
            "V4_WARMUP_CURRENT_TICK_NOT_PROVEN")
    cycles = ready_proof["cycles"]
    if expired:
        current_start = gate._service_property(unit, "ExecMainStartTimestampMonotonic")
        require(re.fullmatch(r"[1-9][0-9]{0,19}", current_start), "V4_WARMUP_PROCESS_START_UNATTESTED")
        started_at = now - (time.monotonic_ns() // 1000 - int(current_start)) // 1000
        cycles = revalidate_warmed_cycles(ready_proof, gate._service_runtime_snapshot(unit), run, now, tick, started_at)
    permit = json.loads(read_trusted(locations["permit"], 32_768))
    require(digest(gate.canonical(permit)) == artifact_hashes["permit"], "V4_WARMUP_PERMIT_CHANGED")
    return publish_activation(activation, state, plan, members, permit, control, campaign_sha, run, signed, cycles)


def install_order_authority(plan, bundle, members, previous, hold, hold_raw, venue, release_raw, locations,
                            activation, unit, old_unit, pid, control, campaign_sha, run, signed, *, ready=None):
    require(gate._now_ms() < signed["expiresAt"] * 1000, "V4_ORDER_TOKEN_EXPIRED_BEFORE_STAGE")
    gate.prepare_h48_runtime_evidence()
    lineage = gate._migrate_v4_execution_lineage_if_needed(source_sha=RUNTIME, venue=venue)
    issued_at = gate._now_ms()
    permit = gate.build_runner_permit(
        approval_record={"id": GOAL, "ordersEnabled": True}, runner=RUNNER, source_sha=RUNTIME,
        plan_sha256=plan["runnerPlanSha256"], scope=RUNNER, operation=OPERATION, kill_switch=hold,
        kill_switch_sha256=plan["killSwitchSha256"], nonce_sha256=digest(signed["nonce"].encode()),
        issued_at=issued_at, expires_at=issued_at + 30 * 86_400_000)
    permit.update(schema=gate.BUNDLE_PERMIT_SCHEMA, bundleActivationPlanSha256=plan["bundlePlanSha256"])
    overlay = gate.build_common_kill_switch_overlay(release_raw, runner=RUNNER,
                                                  permit_module_path=str(locations["permit_module"]))
    module = locations["release"] / "lib/runner-order-permit.ts"
    gate.root_immutable(module)
    env = gate.build_env(runner=RUNNER, source_sha=RUNTIME, plan_sha256=plan["runnerPlanSha256"],
                         approval_id=GOAL, permit=locations["permit"])
    dropin = build_activation_dropin(unit, locations)
    for directory in (locations["overlay_dir"], locations["dropin_dir"], locations["receipt"].parent):
        if not directory.exists():
            directory.mkdir(mode=0o755, parents=True)
        gate.trusted_dir(directory)
    paths = {"overlay_source": overlay, "permit_module": module.read_bytes(), "env": env,
             "dropin": dropin, "permit": gate.canonical(permit)}
    installed = []
    restarted = False
    state = {"unit": unit, "sourceSha": RUNTIME, "runner": RUNNER, "locations": locations}
    try:
        for key, data in paths.items():
            gate.install_exact(locations[key], data)
            installed.append(locations[key])
        gate.systemctl("daemon-reload")
        state["liveStartRequestedAt"] = gate._now_ms()
        restarted = True
        state["postActivationPid"] = gate._restart_service_and_wait(unit, pid)
        state["postActivationNRestarts"] = gate._service_runtime_snapshot(unit)["nRestarts"]
        monitor.verify_running_gross_env(unit, RUNNER)
        validate_running_hold_path(state["postActivationPid"])
        public_key = "owner-approval-public.pem"
        mounted_key = Path(f"/proc/{state['postActivationPid']}/root") / str(gate.H48_PRIVATE_EVIDENCE_ROOT).lstrip("/") / public_key
        require(mounted_key.read_bytes() == (gate.H48_RUNTIME_EVIDENCE_ROOT / public_key).read_bytes(),
                "V4_H48_PUBLIC_EVIDENCE_MOUNT_MISMATCH")
        require(gate._namespace_hash(state["postActivationPid"], locations["overlay_source"]) == digest(overlay),
                "V4_ORDER_OVERLAY_NOT_ACTIVE")
        deadline = signed["expiresAt"] * 1000
        # The permit and process are staged while signed authority is fresh.
        # Waiting past expiry only observes a process whose active marker is absent.
        ticks = wait_for_ready(state, gate._now_ms() + WARMUP_LIMIT_MS if ready else deadline,
                               plan["killSwitchSha256"])
        refresh.assert_root_mask(old_unit)
        validate_certificate(plan)
        gate._validate_live_dd_observer(RUNTIME, "V4")
        _, unchanged, _, current_hold = current_authority(plan, bundle)
        require(unchanged == previous and hold_raw == current_hold, "V4_ORDER_EXISTING_GRANTS_OR_HOLD_CHANGED")
        if ready:
            require(not activation.exists() and not activation.is_symlink(), "V4_ORDER_TARGET_AUTHORITY_ALREADY_PRESENT")
            record = {"schema": "disdex-v4-preactivation-evidence/v1", "sourceSha": RUNTIME,
                      "control": control, "campaignSha": campaign_sha, "bundlePlanSha256": plan["bundlePlanSha256"],
                      "pid": state["postActivationPid"], "nRestarts": state["postActivationNRestarts"],
                      "startedAt": state["liveStartRequestedAt"], "observedAt": gate._now_ms(), "runId": run,
                      "cycles": ticks, "artifacts": {key: digest(raw) for key, raw in paths.items()}}
            gate.install_exact(ready, gate.canonical(record))
            return {"status": "V4_INDIVIDUAL_ORDER_WARMED_NO_AUTHORITY", "sourceSha": RUNTIME,
                    "ordersEnabled": False, "processingCycles": ticks, "pid": record["pid"], **dict.fromkeys(COUNTERS, 0)}
        result = publish_activation(activation, state, plan, members, permit, control, campaign_sha, run, signed, ticks)
        return {**result, "lineage": lineage}
    except Exception:
        require(not activation.exists() and not activation.is_symlink(), "V4_ORDER_ACTIVATION_REQUIRES_AUDIT")
        for path in reversed(installed):
            gate._remove_exact(path)
        if restarted:
            gate.systemctl("daemon-reload")
            current_pid = gate._service_runtime_snapshot(unit)["pid"]
            gate._restart_service_and_wait(unit, current_pid, timeout=90)
        raise

if __name__ == "__main__":
    import fcntl

    try:
        key, control, campaign_sha, run, mode = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", key)
                and gate.SHA_RE.fullmatch(control) and gate.SHA256_RE.fullmatch(campaign_sha)
                and gate.RUN_ID_RE.fullmatch(run)
                and mode in ("preflight", "reconcile", "recover-lease", "execute", "warmup", "commit"),
                "V4_ORDER_ROOT_ARGS_INVALID")
        packet = TRANSACTIONS / key
        metadata = packet.lstat()
        require(packet.resolve() == packet and stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0
                and stat.S_IMODE(metadata.st_mode) == 0o700, "V4_ORDER_PACKET_UNTRUSTED")
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require((0 < len(token) <= 16_384) if mode not in ("preflight", "reconcile") else not token, "V4_ORDER_TOKEN_LENGTH")
        def interrupted(_signal, _frame):
            raise RuntimeError("V4_ORDER_INTERRUPTED")
        for name in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            signal.signal(name, interrupted)
        fd = os.open(ROOT / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(activate(packet, control, campaign_sha, run, mode, token), sort_keys=True))
        finally:
            os.close(fd)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:-]{3,160}", reason) else "V4_ORDER_TRANSACTION_BLOCKED")
