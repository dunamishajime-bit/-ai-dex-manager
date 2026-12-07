"""Restore only the exact, flat IDLE read-timeout latch under existing authority."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_dd30_monitor_cutover as monitor
from disdex_v4_companion_dd import OWNER_KEY, ROOT, digest, read_trusted, require, verify

RUNNER = "IDLE_PRIORITY_SHORT"
RUNTIME = gate.BUNDLE_SOURCE_SHA
UNIT = gate.RUNNER_SPECS[RUNNER]["unit_template"].format(sha=RUNTIME)
REVIEW = "IDLE_RUNNER_FAIL_CLOSED:Aster request timeout after 10000ms"
STAGING = ROOT / "idle-flat-read-timeout"
ARCHIVE = ROOT / "idle-flat-read-timeout-backup"
STATE = Path("/var/lib/disdex/idle-priority/state.json")
RESIDUAL = STATE.with_name("residual-long-state.json")


def recoverable_state(state):
    require(state.get("schema") == "disdex-idle-priority-state/v2"
            and state.get("runtimeSha") == RUNTIME and state.get("positions") == []
            and "pending" in state and state["pending"] is None
            and state.get("manualReview") == REVIEW,
            "IDLE_EXACT_FLAT_READ_TIMEOUT_REQUIRED")
    return {**state, "manualReview": None}


def load_plan(raw):
    result = json.loads(raw)
    require(set(result) == {"schema", "scope", "runtimeSha", "killSwitchSha256", "coreStateSha256", "ordersEnabled"}
            and result["schema"] == "disdex-idle-flat-read-timeout-recovery/v1"
            and result["scope"] == RUNNER and result["runtimeSha"] == RUNTIME
            and result["ordersEnabled"] is False
            and all(re.fullmatch(r"[a-f0-9]{64}", result[key]) for key in ("killSwitchSha256", "coreStateSha256")),
            "IDLE_TIMEOUT_RECOVERY_PLAN_INVALID")
    return result


def existing_authority(plan, release):
    pin = json.loads(read_trusted(monitor.PINS, 131_072))["runners"][RUNNER]
    require(pin.get("sha") == RUNTIME and pin.get("serviceUnit") == UNIT
            and pin.get("releaseRoot") == str(release)
            and monitor.unit_property(UNIT, "WorkingDirectory") == str(release),
            "IDLE_RECOVERY_PIN_MISMATCH")
    hold, _, hold_hash = gate._read_hold_for_source(RUNTIME)
    require(hold_hash == plan["killSwitchSha256"], "IDLE_RECOVERY_HOLD_CHANGED")
    permit_raw = read_trusted(gate.permit_path(RUNNER, RUNTIME), 32_768)
    marker_raw = read_trusted(gate._bundle_activation_path(), 65_536)
    permit, marker = json.loads(permit_raw), json.loads(marker_raw)
    route_plan = gate.PINNED_PLAN_BY_RUNNER[RUNNER]
    now = gate._now_ms()
    gate.validate_runner_permit(permit, runner=RUNNER, source_sha=RUNTIME, plan_sha256=route_plan,
                                scope=RUNNER, operation=f"{RUNNER}_SCOPED_ORDER_ENABLE",
                                approval_id=marker.get("approvalId"), kill_switch=hold,
                                kill_switch_sha256=hold_hash, now_ms=now)
    require(marker.get("active") is True and marker.get("executionPlanSha256") == gate.BUNDLE_PLAN_SHA256
            and marker.get("killSwitchSha256") == hold_hash and type(marker.get("expiresAt")) is int
            and marker["expiresAt"] > now and {"runner": RUNNER, "sourceSha": RUNTIME,
            "planSha256": route_plan} in marker.get("runners", ()), "IDLE_RECOVERY_EXISTING_AUTHORITY_INVALID")
    gate._validate_shared_safety()
    gate._validate_live_dd_observer(RUNTIME, "IDLE")
    return digest(permit_raw), digest(marker_raw)


def read_flat_state(plan):
    core = read_trusted(STATE, 2_000_000, owners=(1000,))
    require(digest(core) == plan["coreStateSha256"], "IDLE_RECOVERY_STATE_CHANGED")
    revised = recoverable_state(json.loads(core))
    residual = json.loads(read_trusted(RESIDUAL, 2_000_000, owners=(1000,)))
    require(residual.get("schema") == "disdex-idle-residual-long-state/v1"
            and residual.get("runtimeSha") == RUNTIME
            and all(key in residual and residual[key] is None
                    for key in ("position", "pending", "manualReview")),
            "IDLE_RESIDUAL_NOT_FLAT")
    return core, revised


def replace_state(plan, backup_id):
    original, revised = read_flat_state(plan)
    info = STATE.lstat()
    require(stat.S_IMODE(info.st_mode) == 0o600 and (info.st_uid, info.st_gid) == (1000, 1000),
            "IDLE_RECOVERY_STATE_METADATA_INVALID")
    ARCHIVE.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(ARCHIVE, mode=0o700)
    gate.install_exact(ARCHIVE / (backup_id + ".json"), original, mode=0o400)
    fd, name = tempfile.mkstemp(prefix=".idle-timeout-", dir=STATE.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(gate.canonical(revised))
            output.flush()
            os.fchown(output.fileno(), info.st_uid, info.st_gid)
            os.fsync(output.fileno())
        require(STATE.read_bytes() == original, "IDLE_RECOVERY_WRITE_CONFLICT")
        os.replace(temporary, STATE)
        directory = os.open(STATE.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        require(json.loads(STATE.read_bytes()) == revised, "IDLE_RECOVERY_READBACK_MISMATCH")
    finally:
        temporary.unlink(missing_ok=True)


def writer_quiesced(snapshot, exit_status, control_pid, processes):
    terminal = snapshot["activeState"] == "inactive" or (
        snapshot["activeState"] == "failed" and exit_status == "143"
    )
    return terminal and snapshot["pid"] == 0 and control_pid == "0" and not processes


def stop_and_verify_writer(release):
    snapshot = gate._service_runtime_snapshot(UNIT)
    if snapshot["activeState"] == "active":
        gate._validate_service_before(UNIT, release)
        gate.systemctl("stop", UNIT)
        snapshot = gate._service_runtime_snapshot(UNIT)
    exit_status = monitor.unit_property(UNIT, "ExecMainStatus")
    control_pid = monitor.unit_property(UNIT, "ControlPID")
    group = monitor.unit_property(UNIT, "ControlGroup")
    processes = []
    if group:
        relative = Path(group.lstrip("/"))
        require(relative.parts[0] == "system.slice" and relative.name == UNIT and ".." not in relative.parts,
                "IDLE_RECOVERY_CGROUP_IDENTITY_INVALID")
        events = Path("/sys/fs/cgroup") / relative / "cgroup.events"
        if events.exists() and "populated 0" not in events.read_text(encoding="ascii").splitlines():
            processes = ["populated"]
    require(writer_quiesced(snapshot, exit_status, control_pid, processes), "IDLE_RECOVERY_WRITER_STILL_RUNNING")


def recover(packet, control, mode, token):
    plan_raw = read_trusted(packet / "plan.json", 32_768)
    plan = load_plan(plan_raw)
    read_trusted(OWNER_KEY, 16_384)
    execute = mode == "execute"
    verify(token, OWNER_KEY, gate.REPO, control, "FULL_PROJECT", gate.OWNER, digest(plan_raw),
           nonce_dir=ROOT / "nonces" if execute else None, orders_enabled=False)
    gate._validate_candidate_source(RUNTIME)
    release = gate.RELEASE_ROOT / RUNTIME
    authority = existing_authority(plan, release)
    read_flat_state(plan)
    gate._safe_flat_get(release)
    if execute:
        stop_and_verify_writer(release)
        require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
        gate._safe_flat_get(release)
        replace_state(plan, packet.name)
        require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
        gate.systemctl("start", "--no-block", UNIT)
    return {"status": "IDLE_FLAT_TIMEOUT_REPAIRED" if execute else "IDLE_FLAT_TIMEOUT_PREFLIGHT_PASS",
            "sourceSha": RUNTIME, "existingAuthorityPreserved": True, "ordersEnabled": False,
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


if __name__ == "__main__":
    import fcntl

    try:
        ident, control, mode = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", ident)
                and gate.SHA_RE.fullmatch(control) and mode in ("preflight", "execute"), "IDLE_RECOVERY_INVALID_ARGS")
        packet = STAGING / ident
        gate.trusted_dir(packet, mode=0o700)
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require(0 < len(token) <= 16_384, "IDLE_RECOVERY_TOKEN_INVALID")
        lock = os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(recover(packet, control, mode, token)))
        finally:
            os.close(lock)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,110}", reason) else "IDLE_READ_TIMEOUT_RECOVERY_BLOCKED")
