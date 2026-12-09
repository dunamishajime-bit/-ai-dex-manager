"""Apply the signed V4 IPC compatibility repair without changing its live permit."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one
from disdex_h48_stop8_permit_renewal import RenewalUnsettled, renewal_lease
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_aave_unsent_reconcile import BOOT_PATH, HOLD, RELEASE, SCOPE, SOURCE, UNIT
from disdex_v4_budget_repair_live import COUNTERS, active, authorize, emit, interrupted, quiescent, read_token, verify_runtime_permit


MODE = "repair-v4-budget-protocol"
PREFLIGHT_MODE = "preflight-v4-budget-protocol"
READY = "V4_BUDGET_PROTOCOL_READY_FOR_SIGNATURE"
STATUS = "V4_BUDGET_PROTOCOL_RESTORED"
PREFLIGHT = "V4_BUDGET_PROTOCOL_PREFLIGHT_PASS"
EXECUTOR = "disdex_v4_budget_protocol_recovery.py"
PLAN_ROOT = Path("docs/implementation/v4-budget-protocol-recovery")
BROKER = f"disdex-v4-rate-budget-broker@{SOURCE}.service"
SYSTEMD = Path("/etc/systemd/system")
V4_CONFIG = SYSTEMD / f"{UNIT}.d/zzzzzzzzzzz-aster-capacity-v4.conf"
BROKER_CONFIG = SYSTEMD / BROKER
OPS = boot.OPS / "v4-budget-protocol-recovery"
ARTIFACTS = Path("/etc/disdex/v4-budget-projection")
BUDGET = "disdex-aster-global-rate-budget.ts"
PROXY = "disdex-v4-rate-budget-proxy.ts"
FILES = (BUDGET, PROXY)
REFRESH_TIMER = f"disdex-v4-dynamic-evidence-refresh@{SOURCE}.timer"


def verify_live_projection(pid, mounts):
    gate.require(type(pid) is int and pid > 0, "V4_BUDGET_PROTOCOL_PROCESS_MISSING")
    root = Path("/proc") / str(pid) / "root"
    for name, raw in mounts.items():
        mounted = root / (RELEASE / "lib" / name).relative_to("/")
        gate.require(gate.sha256(mounted.read_bytes()) == gate.sha256(raw),
                     "V4_BUDGET_PROTOCOL_PROCESS_MOUNT_MISMATCH")


def render(configs, directory, sources):
    old_mount = f"BindReadOnlyPaths={RELEASE}/deploy/v4-staged-overlay/files/lib/{BUDGET}.src:{RELEASE}/lib/{BUDGET}\n".encode()
    gate.require(configs[V4_CONFIG].count(old_mount) == 1, "V4_BUDGET_PROTOCOL_OLD_BIND_CHANGED")
    mounts = {name: f"BindReadOnlyPaths={directory}/{name}.src:{RELEASE}/lib/{name}\n".encode()
              for name in FILES}
    checksum_path = directory / "sha256sums"
    check = f"ExecStartPre=/usr/bin/sha256sum --strict --check {checksum_path}\n".encode()
    revised = {
        V4_CONFIG: configs[V4_CONFIG].replace(old_mount, mounts[BUDGET] + mounts[PROXY] + check),
        BROKER_CONFIG: configs[BROKER_CONFIG] + b"\n[Service]\n" + mounts[PROXY] + check,
    }
    artifacts = {directory / (name + ".src"): raw for name, raw in sources.items()}
    checks = {BROKER_CONFIG: revised[BROKER_CONFIG], **artifacts}
    artifacts[checksum_path] = "".join(f"{gate.sha256(raw)}  {p}\n" for p, raw in checks.items()).encode()
    return revised, artifacts


def new_boot(cfg, prior, successor):
    result = deepcopy(cfg)
    row = next(row for row in result["runners"] if row["scope"] == SCOPE)
    artifacts = dict(row["artifacts"])
    gate.require(len(artifacts) == len(row["artifacts"])
                 and artifacts.get(str(V4_CONFIG)) == gate.sha256(prior)
                 and not (artifacts.keys() & {str(f) for f in successor if f != V4_CONFIG}),
                 "V4_BUDGET_PROTOCOL_BOOT_ARTIFACTS_CHANGED")
    artifacts.update({str(f): gate.sha256(raw) for f, raw in successor.items()})
    row["artifacts"] = [[name, digest] for name, digest in artifacts.items()]
    return result


def verify_shared_safety(cfg):
    boot.verify_shared(cfg)
    gate._validate_v4_live_evidence(RELEASE, SOURCE)
    gate.require(boot.sysctl("is-enabled", REFRESH_TIMER) == "enabled"
                 and boot.sysctl("is-active", REFRESH_TIMER) == "active",
                 "V4_BUDGET_PROTOCOL_TIMER_INVALID")
    return gate._safe_flat_get(RELEASE)


def plan_files(raw, stage):
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v4-budget-protocol-recovery/v1"
                 and plan.get("operation") == MODE and plan.get("scope") == SCOPE
                 and plan.get("sourceSha") == SOURCE and plan.get("killSwitchSha256") == HOLD
                 and plan.get("ordersEnabled") is True and gate.SHA_RE.fullmatch(plan["patchSourceSha"]),
                 "V4_BUDGET_PROTOCOL_PLAN_INVALID")
    for key in ("bootSha256", "runnerConfigSha256", "brokerConfigSha256", "brokerSourceSha256", "brokerOldProxySha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V4_BUDGET_PROTOCOL_PLAN_INVALID")
    gate.require(plan["filesSha256"].keys() == set(FILES) and EXECUTOR in plan["executorsSha256"],
                 "V4_BUDGET_PROTOCOL_MANIFEST_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest,
                     "V4_BUDGET_PROTOCOL_EXECUTOR_CHANGED")
    payload = {}
    for name in FILES:
        payload[name] = immutable_bytes(stage / (name + ".src"), 0o400)
        gate.require(gate.sha256(payload[name]) == plan["filesSha256"][name], "V4_BUDGET_PROTOCOL_PAYLOAD_CHANGED")
    return plan, payload


def verify_unchanged_peers(before, after):
    for scope, row in before.items():
        if scope != SCOPE:
            other = after[scope]
            gate.require(active(other) and (other["MainPID"], other["NRestarts"]) == (row["MainPID"], row["NRestarts"]),
                         "V4_BUDGET_PROTOCOL_PEER_CHANGED")


def start_proof(plan, cfg):
    gate.require(cfg["holdSha256"] == HOLD, "V4_BUDGET_PROTOCOL_HOLD_CHANGED")
    states = boot.verify_units(cfg)
    row = states[SCOPE]
    gate.require(row["ActiveState"] == "failed" and row["MainPID"] == "0" and quiescent(UNIT)
                 and all(active(s) for k, s in states.items() if k != SCOPE)
                 and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                     "disdex-v12-v4-monitor@*.service"),
                 "V4_BUDGET_PROTOCOL_V4_NOT_ISOLATED")
    gate.require(active(boot.run_state(BROKER)) and not boot.run_state(BROKER)["DropInPaths"]
                 and boot.run_state(BROKER)["FragmentPath"] == str(BROKER_CONFIG),
                 "V4_BUDGET_PROTOCOL_BROKER_WIRING_CHANGED")
    for path, expected in ((RELEASE / "scripts/ops/root/disdex-v4-rate-budget-broker.ts", plan["brokerSourceSha256"]),
                           (RELEASE / "lib" / PROXY, plan["brokerOldProxySha256"])):
        immutable_bytes(path, 0o444, release_digest=expected)
    verify_runtime_permit()
    verify_shared_safety(cfg)
    return states


def wait_broker(proxy):
    socket = Path(f"/run/disdex-v4-budget-{SOURCE}/budget.sock")
    until = time.monotonic() + 12
    while time.monotonic() < until:
        state = boot.run_state(BROKER)
        if active(state) and socket.exists():
            metadata = socket.lstat()
            gate.require(stat.S_ISSOCK(metadata.st_mode) and metadata.st_uid == 1000,
                         "V4_BUDGET_PROTOCOL_BROKER_SOCKET_INVALID")
            verify_live_projection(int(state["MainPID"]), {PROXY: proxy})
            return state
        time.sleep(0.25)
    raise RuntimeError("V4_BUDGET_PROTOCOL_BROKER_START_FAILED")


def observe_cycles(cfg, started, broker_before, sources):
    row = next(r for r in cfg["runners"] if r["scope"] == SCOPE)
    cycles = []
    pid = None
    deadline = time.monotonic() + 410
    while time.monotonic() < deadline:
        states = boot.verify_units(cfg)
        broker = boot.run_state(BROKER)
        v4 = states[SCOPE]
        gate.require(active(v4) and active(broker) and broker["MainPID"] == broker_before["MainPID"]
                     and broker["NRestarts"] == broker_before["NRestarts"], "V4_BUDGET_PROTOCOL_RUNTIME_FAILED")
        current = int(v4["MainPID"])
        gate.require(v4["NRestarts"] == "0" and (pid is None or current == pid), "V4_BUDGET_PROTOCOL_RESTARTED")
        pid = current
        verify_live_projection(pid, sources)
        at = boot.tick_at(row, pid, started)
        if at and (not cycles or at > cycles[-1]):
            cycles.append(at)
            if len(cycles) == 3:
                return cycles, pid
        time.sleep(4)
    raise RuntimeError("V4_BUDGET_PROTOCOL_THREE_CYCLES_MISSING")


def install(plan, payload, original, before_cfg, before, run, bind_signature):
    directory = ARTIFACTS / plan["patchSourceSha"]
    configs, artifacts = render({p: original[p][1] for p in (V4_CONFIG, BROKER_CONFIG)}, directory, payload)
    cfg = new_boot(before_cfg, original[V4_CONFIG][1], {V4_CONFIG: configs[V4_CONFIG], **artifacts})
    file_changes = {**configs, BOOT_PATH: gate.canonical(cfg)}
    paths = list(file_changes)
    expected_after = {p: {**original[p][0], "sha256": gate.sha256(raw)} for p, raw in file_changes.items()}
    changed = False
    try:
        with renewal_lease(run) as lease:
            start_proof(plan, before_cfg)
            gate.require(all(read_known_file(p, 0) == original[p] for p in paths),
                         "V4_BUDGET_PROTOCOL_BASE_CHANGED")
            lease.assert_held()
            bind_signature()
            lease.assert_held()
            OPS.mkdir(mode=0o700, exist_ok=True)
            snapshot = OPS / run
            snapshot_digest = capture_known_files(snapshot, paths, 0)
            ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
            gate.trusted_dir(ARTIFACTS, 0o755)
            directory.mkdir(mode=0o755, exist_ok=True)
            gate.trusted_dir(directory, 0o755)
            for path, raw in artifacts.items():
                if path.exists():
                    gate.require(immutable_bytes(path, 0o444) == raw, "V4_BUDGET_PROTOCOL_PROJECTION_CHANGED")
                else:
                    gate.install_exact(path, raw, mode=0o444)
            lease.assert_held()
            changed = True
            boot.sysctl("stop", BROKER)
            gate.require(quiescent(UNIT) and quiescent(BROKER), "V4_BUDGET_PROTOCOL_UNIT_NOT_QUIESCENT")
            for path, raw in file_changes.items():
                restore_one(path, raw, original[path][0])
                gate.require(read_known_file(path, 0) == (expected_after[path], raw), "V4_BUDGET_PROTOCOL_WRITE_MISMATCH")
            boot.sysctl("daemon-reload")
            gate.require(boot.verify_units(cfg)[SCOPE]["OrderPermitCurrent"], "V4_BUDGET_PROTOCOL_PERMIT_NOT_CURRENT")
            boot.sysctl("start", BROKER)
            broker = wait_broker(payload[PROXY])
            started = boot.now()
            boot.sysctl("start", UNIT)
        cycles, pid = observe_cycles(cfg, started, broker, payload)
        verify_unchanged_peers(before, boot.verify_units(cfg))
        verify_runtime_permit()
        verify_shared_safety(cfg)
    except BaseException:
        if changed:
            with renewal_lease(run) as lease:
                try:
                    verify_shared_safety(before_cfg)
                    lease.assert_held()
                    boot.sysctl("stop", UNIT)
                    boot.sysctl("stop", BROKER)
                    gate.require(quiescent(UNIT) and quiescent(BROKER), "V4_BUDGET_PROTOCOL_UNIT_NOT_QUIESCENT")
                    restore_known_files(snapshot, paths, snapshot_digest, expected_after, 0)
                    boot.sysctl("daemon-reload")
                    boot.sysctl("start", BROKER)
                    boot.verify_units(before_cfg)
                    gate.require(active(boot.run_state(BROKER)), "V4_BUDGET_PROTOCOL_BROKER_ROLLBACK_FAILED")
                except BaseException as error:
                    raise RenewalUnsettled("V4_BUDGET_PROTOCOL_ROLLBACK_NEEDS_RECONCILIATION") from error
        raise
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=True, cycles=cycles, pid=pid,
         bootSha256=gate.sha256(file_changes[BOOT_PATH]), patchSourceSha=plan["patchSourceSha"],
         snapshotSha256=snapshot_digest, holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode in (MODE, PREFLIGHT_MODE) and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(x) for x in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V4_BUDGET_PROTOCOL_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan, payload = plan_files(raw, stage)
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as guard:
        acquire_deployment_lock(guard.fileno())
        names = {V4_CONFIG: "runnerConfigSha256", BROKER_CONFIG: "brokerConfigSha256", BOOT_PATH: "bootSha256"}
        original = {p: read_known_file(p, 0) for p in names}
        gate.require(all(meta and meta["sha256"] == plan[names[p]] and meta["mode"] == 0o444
                         for p, (meta, _) in original.items()), "V4_BUDGET_PROTOCOL_BASE_CHANGED")
        cfg = boot.load_plan(BOOT_PATH)
        before = start_proof(plan, cfg)
        if mode == PREFLIGHT_MODE:
            emit(PREFLIGHT, sourceSha=SOURCE, ordersEnabled=False, holdSha256=HOLD, **COUNTERS)
            return
        def bind_signature():
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(), candidate, run, ci, campaign, gate.sha256(raw), consume=True, orders_enabled=True)
        install(plan, payload, original, cfg, before, run, bind_signature)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        message = str(error)
        sys.exit(message if re.fullmatch(r"[A-Z][A-Z_0-9]{3,110}", message)
                 else "V4_BUDGET_PROTOCOL_BLOCKED_" + type(error).__name__.upper())
