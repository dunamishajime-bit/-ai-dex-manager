"""Restore only the exact, flat IDLE read-timeout latch under existing authority."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

from disdex_aster_capacity_account_lease import account_lease
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_dd30_monitor_cutover as monitor
from disdex_v4_companion_dd import OWNER_KEY, ROOT, digest, read_trusted, require, verify

RUNNER = "IDLE_PRIORITY_SHORT"
RUNTIME = gate.BUNDLE_SOURCE_SHA
UNIT = gate.RUNNER_SPECS[RUNNER]["unit_template"].format(sha=RUNTIME)
REVIEW = "IDLE_RUNNER_FAIL_CLOSED:Aster request timeout after 10000ms"
FETCH_SCHEMA = "disdex-idle-flat-fetch-review-recovery/v1"
FETCH_RUNTIME = "ff2922f0fbd7857d861817bf24796e3a594e18cc"
FETCH_V4 = "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"
FETCH_INCIDENT_AT = 1797183568513
CURRENT_FETCH_INCIDENT_AT = 1797794725069
FETCH_TARGETS = {
    FETCH_INCIDENT_AT: (FETCH_RUNTIME, FETCH_V4),
    CURRENT_FETCH_INCIDENT_AT: ("4a5718805a0935c9d86d36cddf7010e4a760ca5d", "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"),
}
FETCH_REVIEW = "IDLE_RUNNER_FAIL_CLOSED:fetch failed"
FETCH_SYMBOLS = ("TAOUSDT", "TIAUSDT", "DOTUSDT", "JUPUSDT", "RENDERUSDT")
STAGING = ROOT / "idle-flat-read-timeout"
ARCHIVE = ROOT / "idle-flat-read-timeout-backup"
STATE = Path("/var/lib/disdex/idle-priority/state.json")
RESIDUAL = STATE.with_name("residual-long-state.json")


def fetch_target(plan):
    target = FETCH_TARGETS.get(plan.get("incidentAt"))
    require(target is not None and plan.get("runtimeSha") == target[0], "IDLE_FETCH_REVIEW_INCIDENCE_CHANGED")
    return target


def recoverable_state(state, plan=None):
    fetch_review = plan is not None and plan["schema"] == FETCH_SCHEMA
    runtime = fetch_target(plan)[0] if fetch_review else RUNTIME
    review = FETCH_REVIEW if fetch_review else REVIEW
    require(state.get("schema") == "disdex-idle-priority-state/v2"
            and state.get("runtimeSha") == runtime and state.get("positions") == []
            and "pending" in state and state["pending"] is None
            and state.get("manualReview") == review
            and (not fetch_review or state.get("updatedAt") == plan["incidentAt"]),
            "IDLE_EXACT_FLAT_READ_TIMEOUT_REQUIRED")
    return {**state, "manualReview": None}


def load_plan(raw):
    result = json.loads(raw)
    fetch_review = result.get("schema") == FETCH_SCHEMA
    keys = {"schema", "scope", "runtimeSha", "killSwitchSha256", "coreStateSha256", "ordersEnabled"}
    runtime = RUNTIME
    if fetch_review:
        keys |= {"incidentAt", "bootPlanSha256"}
        runtime, _ = fetch_target(result)
        require(re.fullmatch(r"[a-f0-9]{64}", result.get("bootPlanSha256", "")),
                "IDLE_FETCH_REVIEW_INCIDENCE_CHANGED")
    require(set(result) == keys
            and result["schema"] in ("disdex-idle-flat-read-timeout-recovery/v1", FETCH_SCHEMA)
            and result["scope"] == RUNNER and result["runtimeSha"] == runtime
            and result["ordersEnabled"] is False
            and all(re.fullmatch(r"[a-f0-9]{64}", result[key]) for key in ("killSwitchSha256", "coreStateSha256")),
            "IDLE_TIMEOUT_RECOVERY_PLAN_INVALID")
    return result


def existing_authority(plan, release):
    if plan["schema"] == FETCH_SCHEMA:
        import disdex_stable4_pinned_boot_restore as boot

        idle_source, v4_source = fetch_target(plan)
        path = boot.INSTALL / "plan.json"
        current = boot.load_plan(path)
        require(digest(read_trusted(path, 262_144)) == plan["bootPlanSha256"]
                and current["holdSha256"] == plan["killSwitchSha256"], "IDLE_FETCH_REVIEW_BOOT_CHANGED")
        rows = {row["scope"]: row for row in current["runners"]}
        require(rows[RUNNER]["sha"] == idle_source and rows["V12_V4"]["sha"] == v4_source
                and release == gate.RELEASE_ROOT / idle_source, "IDLE_FETCH_REVIEW_PINS_CHANGED")
        boot.verify_shared(current)
        states = boot.inspect_units(current)
        require(states[RUNNER]["OrderPermitCurrent"], "IDLE_RECOVERY_EXISTING_AUTHORITY_INVALID")
        gate._validate_live_dd_observer(idle_source, "IDLE")
        return plan["bootPlanSha256"], plan["killSwitchSha256"]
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
    revised = recoverable_state(json.loads(core), plan)
    residual = json.loads(read_trusted(RESIDUAL, 2_000_000, owners=(1000,)))
    require(residual.get("schema") == "disdex-idle-residual-long-state/v1"
            and residual.get("runtimeSha") == plan["runtimeSha"]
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


def stop_and_verify_writer(release, unit=UNIT):
    snapshot = gate._service_runtime_snapshot(unit)
    if snapshot["activeState"] == "active":
        gate._validate_service_before(unit, release)
        gate.systemctl("stop", unit)
        snapshot = gate._service_runtime_snapshot(unit)
    exit_status = monitor.unit_property(unit, "ExecMainStatus")
    control_pid = monitor.unit_property(unit, "ControlPID")
    group = monitor.unit_property(unit, "ControlGroup")
    processes = []
    if group:
        relative = Path(group.lstrip("/"))
        require(relative.parts[0] == "system.slice" and relative.name == unit and ".." not in relative.parts,
                "IDLE_RECOVERY_CGROUP_IDENTITY_INVALID")
        events = Path("/sys/fs/cgroup") / relative / "cgroup.events"
        if events.exists() and "populated 0" not in events.read_text(encoding="ascii").splitlines():
            processes = ["populated"]
    require(writer_quiesced(snapshot, exit_status, control_pid, processes), "IDLE_RECOVERY_WRITER_STILL_RUNNING")


def verify_fetch_review_history(plan=None):
    """Require signed, complete zero-fill history across this incident's IDLE routes."""
    _, v4_source = fetch_target(plan) if plan is not None else (FETCH_RUNTIME, FETCH_V4)
    release = gate.RELEASE_ROOT / v4_source
    start = (plan["incidentAt"] if plan is not None else FETCH_INCIDENT_AT) - 300_000
    end = gate._now_ms()
    require(0 < end - start <= 24 * 60 * 60_000, "IDLE_FETCH_REVIEW_HISTORY_WINDOW_INVALID")
    gate._validate_candidate_source(v4_source)
    source = r"""
import {AsterV3Client} from "./lib/aster-v3-client.ts";
const [from,to,...symbols]=process.argv.slice(1);
const readOnly=(input,init)=>{
 const url=new URL(String(input));
 if(init?.method!=="GET"||init.body||url.origin!=="https://fapi.asterdex.com"||
    url.pathname!=="/fapi/v3/userTrades"||!url.searchParams.has("signature")||
    !symbols.includes(url.searchParams.get("symbol")))throw Error("IDLE_SIGNED_HISTORY_GET_ONLY");
 return fetch(input,{...init,redirect:"error"});
};
const client=new AsterV3Client({baseUrl:process.env.ASTER_FUTURES_BASE_URL,userAddress:process.env.ASTER_USER_ADDRESS,
 privateKey:process.env.ASTER_API_PRIVATE_KEY,readOnlyRateLimitMaxRetries:0,requestTimeoutMs:10000,fetchImpl:readOnly});
async function trades(symbol){
 for(let i=0;;i++){
  try{return await client.getUserTrades(symbol,{startTime:Number(from),endTime:Number(to),limit:1000});}
  catch(error){
   const wait=/^ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})$/.exec(String(error?.message??""));
   if(!wait||i===2||Number(wait[1])>8000)throw error;
   await new Promise(resolve=>setTimeout(resolve,Number(wait[1])+600));
  }
 }
}
(async()=>{
 if(!client.hasTradingCredentials())throw Error("SIGNED_HISTORY_AUTH_REQUIRED");
 for(const symbol of symbols){
  const result=await trades(symbol);
  if(!Array.isArray(result)||result.length!==0)throw Error("SIGNED_HISTORY_NOT_EMPTY");
 }
 console.log("IDLE_FETCH_REVIEW_SIGNED_HISTORY_FLAT");
})().catch(()=>{process.exitCode=1});
"""
    command = (
        'set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env '
        '/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . "$f"; done; set +a; '
        'export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; '
        'exec /usr/bin/node node_modules/tsx/dist/cli.mjs -e "$@"'
    )
    receipt = subprocess.run(["/bin/bash", "-c", command, "idle-history", source,
                              str(start), str(end), *FETCH_SYMBOLS], cwd=release, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, timeout=70, check=False)
    require(receipt.returncode == 0 and receipt.stdout.strip() == "IDLE_FETCH_REVIEW_SIGNED_HISTORY_FLAT",
            "IDLE_FETCH_REVIEW_HISTORY_UNVERIFIED")


def recover(packet, control, mode, token, run=None):
    plan_raw = read_trusted(packet / "plan.json", 32_768)
    plan = load_plan(plan_raw)
    read_trusted(OWNER_KEY, 16_384)
    execute = mode == "execute"
    verify(token, OWNER_KEY, gate.REPO, control, "FULL_PROJECT", gate.OWNER, digest(plan_raw),
           nonce_dir=ROOT / "nonces" if execute else None, orders_enabled=False)
    runtime = plan["runtimeSha"]
    gate._validate_candidate_source(runtime)
    release = gate.RELEASE_ROOT / runtime
    authority = existing_authority(plan, release)
    read_flat_state(plan)
    if plan["schema"] == FETCH_SCHEMA:
        verify_fetch_review_history(plan)
        gate._safe_flat_get(release)
        if execute:
            require(isinstance(run, str) and gate.RUN_ID_RE.fullmatch(run), "IDLE_RECOVERY_RUN_INVALID")
            unit = gate.RUNNER_SPECS[RUNNER]["unit_template"].format(sha=runtime)
            with account_lease(fetch_target(plan)[1], run) as lease:
                try:
                    require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
                    original, _ = read_flat_state(plan)
                    lease.assert_held()
                    verify_fetch_review_history(plan)
                    lease.assert_held()
                    gate._safe_flat_get(release)
                    lease.assert_held()
                    was_active = gate._service_runtime_snapshot(unit)["activeState"] == "active"
                    try:
                        stop_and_verify_writer(release, unit)
                        verify(token, OWNER_KEY, gate.REPO, control, "FULL_PROJECT", gate.OWNER, digest(plan_raw),
                               orders_enabled=False)
                        require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
                        replace_state(plan, packet.name)
                        require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
                        gate.systemctl("start", "--no-block", unit)
                    except Exception:
                        if (was_active and gate._service_runtime_snapshot(unit)["pid"] == 0
                                and read_trusted(STATE, 2_000_000, owners=(1000,)) == original
                                and existing_authority(plan, release) == authority):
                            gate.systemctl("start", "--no-block", unit)
                        raise
                finally:
                    lease.release()
    else:
        gate._safe_flat_get(release)
    if execute and plan["schema"] != FETCH_SCHEMA:
        stop_and_verify_writer(release)
        require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
        gate._safe_flat_get(release)
        replace_state(plan, packet.name)
        require(existing_authority(plan, release) == authority, "IDLE_RECOVERY_EXISTING_AUTHORITY_CHANGED")
        gate.systemctl("start", "--no-block", UNIT)
    return {"status": "IDLE_FLAT_TIMEOUT_REPAIRED" if execute else "IDLE_FLAT_TIMEOUT_PREFLIGHT_PASS",
            "sourceSha": runtime, "existingAuthorityPreserved": True, "ordersEnabled": False,
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


if __name__ == "__main__":
    import fcntl

    try:
        ident, control, mode, *run = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", ident)
                and gate.SHA_RE.fullmatch(control) and mode in ("preflight", "execute"), "IDLE_RECOVERY_INVALID_ARGS")
        packet = STAGING / ident
        gate.trusted_dir(packet, mode=0o700)
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require(0 < len(token) <= 16_384, "IDLE_RECOVERY_TOKEN_INVALID")
        lock = os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(len(run) <= 1, "IDLE_RECOVERY_INVALID_ARGS")
            print(json.dumps(recover(packet, control, mode, token, run[0] if run else None)))
        finally:
            os.close(lock)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,110}", reason) else "IDLE_READ_TIMEOUT_RECOVERY_BLOCKED")
