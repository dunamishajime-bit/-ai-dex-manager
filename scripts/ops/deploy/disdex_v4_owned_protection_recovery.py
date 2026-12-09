"""Restore V4 with the signed owned STOP and an isolated engine projection."""
import json
import os
from pathlib import Path
import re
import signal
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one
from disdex_h48_stop8_permit_renewal import RenewalUnsettled, renewal_lease
from disdex_aster_capacity_current_plan import CURRENT_PLAN
from disdex_idle_aborted_lease_archive import IDLE_SHA, MARKER as STAGED_IDLE_MARKER, verify_inventory
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_aave_unsent_reconcile import BOOT_PATH, HOLD, RELEASE, SCOPE, SOURCE, UNIT
from disdex_v4_budget_protocol_recovery import BROKER, REFRESH_TIMER, V4_CONFIG, new_boot, verify_unchanged_peers
from disdex_v4_budget_repair_live import COUNTERS, active, authorize, emit, interrupted, quiescent, read_token, verify_runtime_permit


MODE = "repair-v4-owned-protection"
PREFLIGHT_MODE = "preflight-v4-owned-protection"
READY = "V4_OWNED_PROTECTION_READY_FOR_SIGNATURE"
STATUS = "V4_OWNED_PROTECTION_RESTORED"
PREFLIGHT = "V4_OWNED_PROTECTION_PREFLIGHT_PASS"
EXECUTOR = "disdex_v4_owned_protection_recovery.py"
PLAN_ROOT = Path("docs/implementation/v4-owned-protection-recovery")
DAEMON = "lib/v12-v4-runner-engine.ts"
PAYLOAD = "v12-v4-runner-engine.ts"
ARTIFACTS = Path("/etc/disdex/v4-owned-protection-projection")
OPS = boot.OPS / "v4-owned-protection-recovery"
STATE = Path("/var/lib/disdex/v12-v4/orders.json")


def inspect_topology(cfg, plan):
    for path, key in ((boot.PINS, "pinsSha256"), (CURRENT_PLAN, "currentPlanSha256")):
        boot.trusted(path)
        gate.require(gate.sha256(path.read_bytes()) == plan[key], "V4_OWNED_PROTECTION_STAGED_PINS_CHANGED")
    gate.require(not STAGED_IDLE_MARKER.exists() and not STAGED_IDLE_MARKER.is_symlink(),
                 "V4_OWNED_PROTECTION_IDLE_AUTHORITY_CHANGED")
    states = {}
    expected_active = set()
    patterns = []
    for row in cfg["runners"]:
        name, unit, sha = row["scope"], row["unit"], row["sha"]
        patterns.append(unit.split("@",1)[0]+"@*.service")
        if name == "IDLE_PRIORITY_SHORT":
            old = boot.run_state(unit)
            gate.require(old["LoadState"] == "masked" and old["MainPID"] == "0",
                         "V4_OWNED_PROTECTION_PREVIOUS_IDLE_NOT_QUIESCENT")
            unit, sha = unit.replace(sha,IDLE_SHA), IDLE_SHA
        state = boot.run_state(unit)
        gate.require(state["LoadState"] == "loaded" and state["NeedDaemonReload"] == "no"
                     and state["WorkingDirectory"] == str(gate.RELEASE_ROOT / sha)
                     and (name == SCOPE or active(state)), "V4_OWNED_PROTECTION_PEER_NOT_ATTESTED")
        if active(state):
            expected_active.add(unit)
        states[name] = state
    actual = boot.sysctl("list-units","--plain","--no-legend","--state=active,activating,reloading",*patterns)
    gate.require({row.split()[0] for row in actual.splitlines() if row.split()} == expected_active,
                 "V4_OWNED_PROTECTION_DUPLICATE_UNIT")
    return states


def verify_shared_safety(cfg):
    boot.verify_shared(cfg)
    gate._validate_v4_live_evidence(RELEASE, SOURCE)
    gate.require(boot.sysctl("is-enabled",REFRESH_TIMER) == "enabled"
                 and boot.sysctl("is-active",REFRESH_TIMER) == "active", "V4_OWNED_PROTECTION_TIMER_INVALID")
    verify_runtime_permit()


def verify_inventory_read(count):
    _, raw = read_known_file(STATE, 1000)
    doc = json.loads(raw)
    gate.require(not doc["state"].get("executionReview"), "V4_OWNED_PROTECTION_LOCAL_REVIEW")
    readings = [gate._signed_account_get(RELEASE) for _ in range(count)]
    observations = {row["observedAt"] for row in readings}
    verified = {verify_inventory(doc, row) for row in readings}
    gate.require(len(observations) == count and len(verified) == 1 and
                 0 <= gate._now_ms() - min(observations) <= 120_000 and
                 read_known_file(STATE, 1000)[1] == raw, "V4_OWNED_PROTECTION_OWNERSHIP_CHANGED")
    return verified.pop()


def verify_baseline(cfg, plan):
    states = inspect_topology(cfg,plan)
    gate.require(cfg["holdSha256"] == HOLD and quiescent(UNIT)
                 and active(boot.run_state(BROKER))
                 and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                     "disdex-v12-v4-monitor@*.service"),
                 "V4_OWNED_PROTECTION_BASELINE_NOT_READY")
    verify_shared_safety(cfg)
    return states


def observe_owned_cycles(cfg, plan, started, broker_before, payload, initial):
    row = next(one for one in cfg["runners"] if one["scope"] == SCOPE)
    cycles = []
    pid = None
    deadline = time.monotonic()+410
    while time.monotonic() < deadline:
        states = inspect_topology(cfg, plan)
        verify_unchanged_peers(initial, states)
        broker, current = boot.run_state(BROKER), states[SCOPE]
        gate.require(active(current) and current["NRestarts"] == "0" and active(broker)
                     and broker["MainPID"] == broker_before["MainPID"], "V4_OWNED_PROTECTION_PROCESS_CHANGED")
        previous = pid
        pid = int(current["MainPID"])
        gate.require(previous is None or previous == pid, "V4_OWNED_PROTECTION_PROCESS_CHANGED")
        verify_daemon(pid, payload)
        stamp = boot.tick_at(row,pid,started)
        if stamp and (not cycles or stamp > cycles[-1]):
            cycles.append(stamp)
            if len(cycles) == 3:
                return cycles,pid
        time.sleep(4)
    raise RuntimeError("V4_OWNED_PROTECTION_THREE_CYCLES_MISSING")


def render(config, directory, source):
    path = directory / (PAYLOAD + ".src")
    sums = directory / "sha256sums"
    target = RELEASE / DAEMON
    gate.require(b"\n[Service]\n" in config and b"v12-v4-runner-engine.ts.src:" not in config,
                 "V4_OWNED_PROTECTION_DAEMON_ALREADY_PROJECTED")
    patched = config.rstrip(b"\n") + (f"\n\n[Service]\nBindReadOnlyPaths={path}:{target}\n"
                                      f"ExecStartPre=/usr/bin/sha256sum --strict --check {sums}\n").encode()
    return patched, {path: source, sums: f"{gate.sha256(source)}  {path}\n".encode()}


def verify_daemon(pid, payload):
    effective = (Path("/proc") / str(pid) / "root" / (RELEASE / DAEMON).relative_to("/")).read_bytes()
    gate.require(effective == payload, "V4_OWNED_PROTECTION_MOUNT_MISMATCH")


def install(plan, payload, original, cfg, before, run, bind):
    path = ARTIFACTS / gate.sha256(payload)
    config, artifacts = render(original[V4_CONFIG][1], path, payload)
    next_cfg = new_boot(cfg, original[V4_CONFIG][1], {V4_CONFIG: config, **artifacts})
    changes = {V4_CONFIG: config, BOOT_PATH: gate.canonical(next_cfg)}
    paths = list(changes)
    expected = {p: {**original[p][0], "sha256": gate.sha256(data)} for p, data in changes.items()}
    changed = False
    try:
        with renewal_lease(run) as lease:
            verify_unchanged_peers(before, verify_baseline(cfg, plan))
            lease.assert_held()
            verify_inventory_read(1)
            bind()
            gate.require(all(read_known_file(p, 0) == original[p] for p in paths),
                         "V4_OWNED_PROTECTION_BASELINE_CHANGED")
            lease.assert_held()
            OPS.mkdir(mode=0o700, exist_ok=True)
            snapshot = OPS / run
            digest = capture_known_files(snapshot, paths, 0)
            ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
            gate.trusted_dir(ARTIFACTS, 0o755)
            path.mkdir(mode=0o755, exist_ok=True)
            gate.trusted_dir(path, 0o755)
            for artifact, data in artifacts.items():
                if artifact.exists():
                    gate.require(immutable_bytes(artifact, 0o444) == data, "V4_OWNED_PROTECTION_PAYLOAD_CHANGED")
                else:
                    gate.install_exact(artifact, data, mode=0o444)
            changed = True
            broker = boot.run_state(BROKER)
            for config_path, data in changes.items():
                restore_one(config_path, data, original[config_path][0])
                gate.require(read_known_file(config_path, 0) == (expected[config_path], data), "V4_OWNED_PROTECTION_WRITE_FAILED")
            boot.sysctl("daemon-reload")
            verify_runtime_permit()
            began = boot.now()
            boot.sysctl("start", UNIT)
        cycles, pid = observe_owned_cycles(next_cfg, plan, began, broker, payload, before)
        verify_daemon(pid, payload)
        verify_unchanged_peers(before, inspect_topology(next_cfg, plan))
        verify_runtime_permit()
        verify_shared_safety(next_cfg)
    except BaseException:
        if changed:
            with renewal_lease(run) as lease:
                try:
                    verify_shared_safety(cfg)
                    verify_inventory_read(1)
                    lease.assert_held()
                    boot.sysctl("stop", UNIT)
                    gate.require(quiescent(UNIT), "V4_OWNED_PROTECTION_NOT_QUIESCENT")
                    restore_known_files(snapshot, paths, digest, expected, 0)
                    boot.sysctl("daemon-reload")
                    inspect_topology(cfg, plan)
                except BaseException as error:
                    raise RenewalUnsettled("V4_OWNED_PROTECTION_ROLLBACK_REQUIRES_AUDIT") from error
        raise
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=True, pid=pid, cycles=cycles, snapshotSha256=digest,
         patchSourceSha=plan["patchSourceSha"], bootSha256=gate.sha256(changes[BOOT_PATH]), holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode in (MODE, PREFLIGHT_MODE) and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(k) for k in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V4_OWNED_PROTECTION_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    payload = immutable_bytes(stage / PAYLOAD, 0o400)
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v4-owned-protection-recovery/v1"
                 and plan.get("operation") == MODE and plan.get("scope") == SCOPE
                 and plan.get("sourceSha") == SOURCE and plan.get("ordersEnabled") is True
                 and plan.get("killSwitchSha256") == HOLD and gate.SHA_RE.fullmatch(plan["patchSourceSha"])
                 and EXECUTOR in plan["executorsSha256"]
                 and gate.sha256(payload) == plan["filesSha256"][PAYLOAD], "V4_OWNED_PROTECTION_PLAN_INVALID")
    for key in ("bootSha256", "runnerConfigSha256", "pinsSha256", "currentPlanSha256", "engineBaseSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V4_OWNED_PROTECTION_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest,
                     "V4_OWNED_PROTECTION_EXECUTOR_CHANGED")
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as guard:
        acquire_deployment_lock(guard.fileno())
        names = {V4_CONFIG: "runnerConfigSha256", BOOT_PATH: "bootSha256"}
        original = {p: read_known_file(p, 0) for p in names}
        gate.require(all(meta and meta["sha256"] == plan[names[p]] and meta["mode"] == 0o444
                         for p, (meta, _) in original.items()), "V4_OWNED_PROTECTION_BASELINE_CHANGED")
        cfg = boot.load_plan(BOOT_PATH)
        engine = RELEASE / DAEMON
        gate.require(not engine.is_symlink() and gate.sha256(engine.read_bytes()) == plan["engineBaseSha256"],
                     "V4_OWNED_PROTECTION_BASE_ENGINE_CHANGED")
        states = verify_baseline(cfg, plan)
        verify_inventory_read(3 if mode == PREFLIGHT_MODE else 1)
        if mode == PREFLIGHT_MODE:
            emit(PREFLIGHT, sourceSha=SOURCE, ordersEnabled=False, holdSha256=HOLD, **COUNTERS)
            return

        def bind():
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(), candidate, run, ci, campaign, gate.sha256(raw), consume=True, orders_enabled=True)

        install(plan, payload, original, cfg, states, run, bind)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        message = str(error)
        sys.exit(message if re.fullmatch(r"[A-Z][A-Z_0-9_]{3,120}", message)
                 else "V4_OWNED_PROTECTION_BLOCKED_" + type(error).__name__.upper())
