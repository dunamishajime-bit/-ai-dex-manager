"""Recover one pinned, incident-bound Q102 pending record under a no-order token."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_dd30_monitor_cutover as monitor
from disdex_v4_companion_dd import OWNER_KEY, ROOT, read_current_hold_digest, read_trusted, require, verify

RUNNER = "QUALITY102_CAUSAL_V1"
SCHEMA = "disdex-q102-flat-pending-recovery/v1"
GUARD_SCHEMA = "disdex-q102-flat-pending-recovery/v2"
GUARD_RUNTIME = "b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba"
GUARD_GOAL = "5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89"
GUARD_DIGESTS = {"runnerPlanSha256", "bundlePlanSha256", "permitSha256", "activationSha256"}
STAGING = ROOT / "q102-flat-pending-recovery"
STATE = Path("/var/lib/disdex/quality102-causal-v1/state.json")
SYSTEMCTL = "/usr/bin/systemctl"
COUNTERS = ("ordersSent", "cancelsSent", "positionChangesSent")
SOURCE_FILES = ("lib/disdex-quality102-pending-recovery.ts", "scripts/disdex-quality102-pending-order-recovery.ts")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def failure_code(error):
    reason = str(error).split(":", 1)[0]
    if re.fullmatch(r"[A-Z][A-Z_0-9]{3,160}", reason):
        return reason
    approved_messages = {
        "approval target mismatch": "Q102_REPAIR_APPROVAL_TARGET_MISMATCH",
        "approval outside permitted time window": "Q102_REPAIR_APPROVAL_EXPIRED",
        "malformed approval": "Q102_REPAIR_APPROVAL_MALFORMED",
        "signature verification failed": "Q102_REPAIR_APPROVAL_SIGNATURE_FAILED",
    }
    if str(error) in approved_messages:
        return approved_messages[str(error)]
    if isinstance(error, BlockingIOError):
        return "Q102_REPAIR_DEPLOYMENT_LOCK_BUSY"
    if isinstance(error, FileNotFoundError):
        names = {"plan.json": "PLAN", "recovery.cjs": "RECOVERY_BUNDLE",
                 "state.json": "STATE", "owner-approval-public.pem": "OWNER_KEY"}
        label = names.get(Path(error.filename).name) if error.filename else None
        return "Q102_REPAIR_MISSING_" + (label or "ROOT_INPUT")
    if isinstance(error, json.JSONDecodeError):
        return "Q102_REPAIR_INVALID_JSON"
    if isinstance(error, subprocess.TimeoutExpired):
        return "Q102_REPAIR_LOCAL_DEADLINE"
    if isinstance(error, KeyError):
        return "Q102_REPAIR_REQUIRED_FIELD_MISSING"
    return "Q102_REPAIR_BLOCKED"


def load_plan(raw):
    plan = json.loads(raw)
    keys = {"schema", "runner", "runtimeSha", "ordersEnabled", "pendingStateSha256", "killSwitchSha256", "sourceSha256"}
    guard = plan.get("schema") == GUARD_SCHEMA
    runtime = GUARD_RUNTIME if guard else gate.PINNED_SOURCE_BY_RUNNER[RUNNER]
    if guard:
        keys |= GUARD_DIGESTS
    require(set(plan) == keys and plan["schema"] in (SCHEMA, GUARD_SCHEMA) and plan["runner"] == RUNNER
            and plan["ordersEnabled"] is False and plan["runtimeSha"] == runtime
            and set(plan["sourceSha256"]) == set(SOURCE_FILES)
            and all(gate.SHA256_RE.fullmatch(str(value)) for value in
                    (plan["pendingStateSha256"], plan["killSwitchSha256"], *plan["sourceSha256"].values(),
                     *(plan[key] for key in GUARD_DIGESTS if guard))),
            "Q102_REPAIR_PLAN_INVALID")
    return plan


def require_pending(raw, plan):
    require(digest(raw) == plan["pendingStateSha256"], "Q102_REPAIR_STATE_CHANGED")
    value = json.loads(raw)
    pending = value.get("pending") or {}
    require(value.get("strategyId") == RUNNER and value.get("mode") == "LIVE"
            and value.get("runtimeCommitSha") == plan["runtimeSha"] and not value.get("position")
            and pending.get("phase") == "manual_review" and pending.get("reduceOnly") is False
            and pending.get("side") == "SELL"
            and pending.get("lastError") == "Q102_RECONCILED_RESULT_IDENTITY_MISMATCH",
            "Q102_REPAIR_INCIDENT_NOT_CURRENT")
    if plan["schema"] == GUARD_SCHEMA:
        require(pending.get("symbol") == "FETUSDT" and not pending.get("reservationId"),
                "Q102_REPAIR_INCIDENT_NOT_CURRENT")


def require_recovered_state(raw, archived, plan):
    require_pending(archived, plan)
    prior = json.loads(archived)
    pending = prior.pop("pending")
    current = json.loads(raw)
    completion = current.get("lastReconciledAt")
    updated = current.get("updatedAt")
    require(type(completion) is int and type(updated) is int
            and type(pending.get("createdAt")) is int and type(pending.get("referenceTs")) is int
            and pending["createdAt"] <= completion <= updated <= gate._now_ms()
            and isinstance(pending.get("idempotencyKey"), str) and pending["idempotencyKey"],
            "Q102_REPAIR_COMPLETION_TIMESTAMPS_INVALID")
    prior.update(lastCompletedIdempotencyKey=pending["idempotencyKey"],
                 lastProcessedReferenceTs=max(prior.get("lastProcessedReferenceTs") or 0, pending["referenceTs"]),
                 lastReconciledAt=completion, updatedAt=updated)
    require(prior == current, "Q102_REPAIR_RECOVERED_STATE_MISMATCH")


def archived_pending(plan):
    directory = STATE.parent / "recovery-archive"
    meta = directory.lstat()
    require(stat.S_ISDIR(meta.st_mode) and meta.st_uid in (0, 1000) and not meta.st_mode & 0o077,
            "Q102_REPAIR_ARCHIVE_UNTRUSTED")
    pattern = "*-" + plan["runtimeSha"][:12] + "-pending-recovery.json"
    for path in sorted(directory.glob(pattern), reverse=True)[:32]:
        raw = read_trusted(path, 2_000_000)
        if digest(raw) == plan["pendingStateSha256"]:
            return raw
    raise ValueError("Q102_REPAIR_ORIGINAL_ARCHIVE_NOT_FOUND")


def validate_receipt(value, applied):
    require(value.get("status") == ("NO_EXPOSURE_PENDING_RECOVERED" if applied else "VERIFY_ONLY_PASS")
            and value.get("rounds") == 3
            and all(type(value.get(key)) is int and value[key] == 0 for key in COUNTERS),
            "Q102_REPAIR_RECEIPT_INVALID")


def evidence(stage, release, target, applied):
    package = stage / "recovery.cjs"
    read_trusted(package, 4_000_000)
    command = (
        "set -ae; for envfile in /etc/disdex/disdex-v13d-v11eq-v96.env "
        "/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-quality102-causal-v1.env; "
        "do . \"$envfile\"; done; set +a; "
        "export NODE_PATH=\"$1/node_modules\" "
        "QUALITY102_CAUSAL_V1_STATE_PATH=/var/lib/disdex/quality102-causal-v1/state.json "
        "QUALITY102_CAUSAL_V1_RECOVERY_ARCHIVE=/var/lib/disdex/quality102-causal-v1/recovery-archive "
        "DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock "
        "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; "
        "shift; exec /usr/bin/node \"$@\""
    )
    args = ["/bin/bash", "-c", command, "q102-recovery", str(release), str(package), "--sha", target,
            "--recover-sell-reconciliation-mismatch"]
    if applied:
        args += ["--apply", "--ack", "I_ACK_Q102_NO_EXPOSURE_PENDING_RECOVERY_AFTER_THREE_READONLY_ROUNDS"]
    response = subprocess.run(args, cwd=release, capture_output=True, text=True, timeout=160)
    if response.returncode:
        for line in reversed(response.stderr.splitlines()):
            try:
                failure = json.loads(line)
            except ValueError:
                continue
            reason = str(failure.get("message", "")) if isinstance(failure, dict) else ""
            if re.fullmatch(r"(?:Q102_PENDING_RECOVERY|ASTER_GLOBAL_RATE_BUDGET)_[A-Z0-9_:]{1,100}", reason):
                raise ValueError(reason)
        raise ValueError("Q102_REPAIR_SIGNED_RECONCILIATION_FAILED")
    value = json.loads(response.stdout)
    validate_receipt(value, applied)


def existing_authority(target, unit, expected_hold, repair_plan=None):
    pins = json.loads(read_trusted(monitor.PINS, 131_072))
    pin = pins["runners"][RUNNER]
    require(pin.get("sha") == target and pin.get("serviceUnit") == unit and pin.get("stopOwner") == "Q102_PRIMARY"
            and pin.get("releaseRoot") == str(gate.RELEASE_ROOT / target), "Q102_REPAIR_PIN_CHANGED")
    hold, _, hold_digest = gate._read_hold_for_source(target)
    require(hold_digest == expected_hold == read_current_hold_digest(), "Q102_REPAIR_HOLD_CHANGED")
    guard = repair_plan is not None and repair_plan["schema"] == GUARD_SCHEMA
    permit_file = gate.permit_path(RUNNER, target)
    bundle_plan = repair_plan["bundlePlanSha256"] if guard else gate.BUNDLE_PLAN_SHA256
    activation_file = (gate.PERMIT_ROOT / "bundles" / (bundle_plan + ".active.json")
                       if guard else gate._bundle_activation_path())
    if guard:
        gate.root_immutable(permit_file, mode=0o444)
        gate.root_immutable(activation_file, mode=0o444)
    permit_raw = read_trusted(permit_file, 32_768)
    permit = json.loads(permit_raw)
    activation_raw = read_trusted(activation_file, 65_536)
    activation = json.loads(activation_raw)
    plan = repair_plan["runnerPlanSha256"] if guard else gate.PINNED_PLAN_BY_RUNNER[RUNNER]
    approval = activation.get("approvalId")
    if guard:
        require(digest(permit_raw) == repair_plan["permitSha256"]
                and digest(activation_raw) == repair_plan["activationSha256"]
                and approval == GUARD_GOAL and permit.get("schema") == gate.BUNDLE_PERMIT_SCHEMA,
                "Q102_REPAIR_SCOPED_AUTHORITY_CHANGED")
    gate.validate_runner_permit(permit, runner=RUNNER, source_sha=target, plan_sha256=plan, scope=RUNNER,
                                operation=f"{RUNNER}_SCOPED_ORDER_ENABLE", approval_id=approval,
                                kill_switch=hold, kill_switch_sha256=hold_digest, now_ms=gate._now_ms(),
                                bundle_plan_sha256=bundle_plan)
    require(activation.get("active") is True and activation.get("executionPlanSha256") == bundle_plan
            and activation.get("killSwitchSha256") == hold_digest
            and type(activation.get("expiresAt")) is int and activation["expiresAt"] > gate._now_ms()
            and {"runner": RUNNER, "sourceSha": target, "planSha256": plan} in activation["runners"],
            "Q102_REPAIR_EXISTING_AUTHORITY_INVALID")
    gate._validate_shared_safety()
    gate._validate_live_dd_observer(target, "Q102")
    return digest(permit_raw), digest(activation_raw)


def authority_after_recovery(target, unit, hold, plan=None):
    # The signed DD observer may publish one unreconciled mark during Aster
    # contention. Wait briefly for a new reconciled mark, retaining all gates.
    for attempt in range(13):
        try:
            return existing_authority(target, unit, hold, plan)
        except ValueError as error:
            if str(error) != "LIVE_DD_LEDGER_NOT_RECONCILED" or attempt == 12:
                raise
            time.sleep(2)


def quiesce_failed_unit(unit, plan):
    deadline = time.monotonic() + 45
    while True:
        require_pending(read_trusted(STATE, 2_000_000, owners=(0, 1000)), plan)
        state = monitor.unit_state(unit)
        if (state[0] in ("failed", "inactive") or state == ("activating", "auto-restart")) \
                and monitor.unit_property(unit, "MainPID") == "0":
            monitor.stop_unit(unit)
            return
        require(time.monotonic() < deadline, "Q102_REPAIR_DAEMON_DID_NOT_QUIESCE")
        time.sleep(1)


def recover(stage, control, token, apply):
    plan_raw = read_trusted(stage / "plan.json", 32_768)
    plan = load_plan(plan_raw)
    target = plan["runtimeSha"]
    unit = gate.RUNNER_SPECS[RUNNER]["unit_template"].format(sha=target)
    hold = plan["killSwitchSha256"]
    read_trusted(OWNER_KEY, 16_384)
    authorization = verify(token, OWNER_KEY, gate.REPO, control, "FULL_PROJECT", gate.OWNER, digest(plan_raw),
                           nonce_dir=ROOT / "nonces" if apply else None, orders_enabled=False)
    gate._validate_candidate_source(target)
    release = gate.RELEASE_ROOT / target
    require(release.resolve() == release and monitor.unit_property(unit, "WorkingDirectory") == str(release),
            "Q102_REPAIR_RELEASE_MISMATCH")
    raw = read_trusted(STATE, 2_000_000, owners=(0, 1000))
    resumed = apply and not json.loads(raw).get("pending")
    authority = (authority_after_recovery(target, unit, hold, plan) if resumed
                 else existing_authority(target, unit, hold, plan))
    if resumed:
        require_recovered_state(raw, archived_pending(plan), plan)
        require(monitor.unit_property(unit, "MainPID") == "0"
                and monitor.unit_property(unit, "ActiveState") in ("inactive", "failed"),
                "Q102_REPAIR_RESUME_UNIT_NOT_STOPPED")
        for _ in range(3):
            gate._safe_flat_get(release)
        require(read_trusted(STATE, 2_000_000, owners=(0, 1000)) == raw, "Q102_REPAIR_STATE_CHANGED")
    else:
        require_pending(raw, plan)
        evidence(stage, release, target, False)
    if apply and not resumed:
        # Stop only the affected unit to keep its preflight from racing the state backup.
        # A failed proof keeps the unit stopped with its original order authority intact.
        quiesce_failed_unit(unit, plan)
        require_pending(read_trusted(STATE, 2_000_000, owners=(0, 1000)), plan)
        require(existing_authority(target, unit, hold, plan) == authority, "Q102_REPAIR_EXISTING_AUTHORITY_CHANGED")
        evidence(stage, release, target, True)
    if apply:
        require(authority_after_recovery(target, unit, hold, plan) == authority, "Q102_REPAIR_EXISTING_AUTHORITY_CHANGED")
        require(not monitor.run(SYSTEMCTL, "list-units", "--type=service", "--state=active,activating",
                                "--plain", "--no-legend", "disdex-quality102-causal-v1@*.service"),
                "Q102_REPAIR_OTHER_WRITER_ACTIVE")
        require(gate._now_ms() < authorization["expiresAt"] * 1000, "Q102_REPAIR_TOKEN_EXPIRED_BEFORE_START")
        monitor.run(SYSTEMCTL, "start", "--no-block", unit, timeout=30)
    return {"status": "Q102_FLAT_PENDING_REPAIR_STARTED" if apply else "Q102_FLAT_PENDING_REPAIR_PREFLIGHT_PASS",
            "sourceSha": target, "ordersEnabled": False, "existingAuthorityPreserved": True, "resumedAfterRecovery": resumed,
            **dict.fromkeys(COUNTERS, 0)}


if __name__ == "__main__":
    import fcntl

    try:
        packet, control, mode = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", packet)
                and gate.SHA_RE.fullmatch(control) and mode in ("preflight", "execute"), "Q102_REPAIR_ROOT_ARGS_INVALID")
        stage = STAGING / packet
        meta = stage.lstat()
        require(stage.resolve() == stage and stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0
                and stat.S_IMODE(meta.st_mode) == 0o700, "Q102_REPAIR_STAGE_UNTRUSTED")
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require(0 < len(token) <= 16_384, "Q102_REPAIR_TOKEN_LENGTH")
        fd = os.open(ROOT / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(recover(stage, control, token, mode == "execute"), sort_keys=True))
        finally:
            os.close(fd)
    except Exception as error:
        sys.exit(failure_code(error))
