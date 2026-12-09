"""Restore V4 monitoring through a bound, signed daemon-only projection."""
import json
import os
from pathlib import Path
import re
import signal
import sys

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one
from disdex_h48_stop8_permit_renewal import RenewalUnsettled, renewal_lease
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_aave_unsent_reconcile import BOOT_PATH, HOLD, RELEASE, SCOPE, SOURCE, UNIT
from disdex_v4_budget_protocol_recovery import BROKER, V4_CONFIG, new_boot, observe_cycles, verify_shared_safety, verify_unchanged_peers
from disdex_v4_budget_repair_live import COUNTERS, active, authorize, emit, interrupted, quiescent, read_token, verify_runtime_permit


MODE = "repair-v4-peer-observation"
PREFLIGHT_MODE = "preflight-v4-peer-observation"
READY = "V4_PEER_OBSERVATION_READY_FOR_SIGNATURE"
STATUS = "V4_PEER_OBSERVATION_RESTORED"
PREFLIGHT = "V4_PEER_OBSERVATION_PREFLIGHT_PASS"
EXECUTOR = "disdex_v4_peer_observation_recovery.py"
PLAN_ROOT = Path("docs/implementation/v4-peer-observation-recovery")
DAEMON = "scripts/v12-v4-production-runner.ts"
PAYLOAD = "v12-v4-production-runner.ts"
ARTIFACTS = Path("/etc/disdex/v4-peer-observation-projection")
OPS = boot.OPS / "v4-peer-observation-recovery"
STATE = Path("/var/lib/disdex/v12-v4/orders.json")


def prove_local_flat():
    _, raw = read_known_file(STATE, 1000)
    doc = json.loads(raw)
    gate.require(doc["releaseSha"] == SOURCE and doc.get("schema") == 2
                 and not doc["state"].get("executionReview")
                 and not any(intent.get("stage") != "TERMINAL" for intent in doc["intents"].values())
                 and not any(float(leg.get("qty") or 0) != 0 or leg.get("status") in ("PENDING_ENTRY", "PENDING_EXIT", "OPEN")
                             for leg in doc["state"]["legs"].values())
                 and all(protection.get("phase") == "CLOSED" for protection in doc["protections"].values()),
                 "V4_PEER_OBSERVATION_LOCAL_EXPOSURE_OR_INTENT")


def verify_baseline(cfg):
    states = boot.verify_units(cfg)
    gate.require(cfg["holdSha256"] == HOLD and quiescent(UNIT) and states[SCOPE]["ActiveState"] == "failed"
                 and all(active(value) for name, value in states.items() if name != SCOPE)
                 and active(boot.run_state(BROKER))
                 and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                     "disdex-v12-v4-monitor@*.service"),
                 "V4_PEER_OBSERVATION_BASELINE_NOT_READY")
    prove_local_flat()
    verify_runtime_permit()
    verify_shared_safety(cfg)
    return states


def render(config, directory, source):
    path = directory / (PAYLOAD + ".src")
    sums = directory / "sha256sums"
    target = RELEASE / DAEMON
    gate.require(b"\n[Service]\n" in config and b"v12-v4-production-runner.ts.src:" not in config,
                 "V4_PEER_OBSERVATION_DAEMON_ALREADY_PROJECTED")
    patched = config.rstrip(b"\n") + (f"\n\n[Service]\nBindReadOnlyPaths={path}:{target}\n"
                                      f"ExecStartPre=/usr/bin/sha256sum --strict --check {sums}\n").encode()
    return patched, {path: source, sums: f"{gate.sha256(source)}  {path}\n".encode()}


def verify_daemon(pid, payload):
    effective = (Path("/proc") / str(pid) / "root" / (RELEASE / DAEMON).relative_to("/")).read_bytes()
    gate.require(effective == payload, "V4_PEER_OBSERVATION_MOUNT_MISMATCH")


def install(plan, payload, original, cfg, before, run, bind):
    path = ARTIFACTS / plan["patchSourceSha"]
    config, artifacts = render(original[V4_CONFIG][1], path, payload)
    next_cfg = new_boot(cfg, original[V4_CONFIG][1], {V4_CONFIG: config, **artifacts})
    changes = {V4_CONFIG: config, BOOT_PATH: gate.canonical(next_cfg)}
    paths = list(changes)
    expected = {p: {**original[p][0], "sha256": gate.sha256(data)} for p, data in changes.items()}
    changed = False
    try:
        with renewal_lease(run) as lease:
            verify_unchanged_peers(before, verify_baseline(cfg))
            lease.assert_held()
            bind()
            gate.require(all(read_known_file(p, 0) == original[p] for p in paths),
                         "V4_PEER_OBSERVATION_BASELINE_CHANGED")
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
                    gate.require(immutable_bytes(artifact, 0o444) == data, "V4_PEER_OBSERVATION_PAYLOAD_CHANGED")
                else:
                    gate.install_exact(artifact, data, mode=0o444)
            changed = True
            broker = boot.run_state(BROKER)
            for config_path, data in changes.items():
                restore_one(config_path, data, original[config_path][0])
                gate.require(read_known_file(config_path, 0) == (expected[config_path], data), "V4_PEER_OBSERVATION_WRITE_FAILED")
            boot.sysctl("daemon-reload")
            gate.require(boot.verify_units(next_cfg)[SCOPE]["OrderPermitCurrent"], "V4_PEER_OBSERVATION_PERMIT_NOT_CURRENT")
            began = boot.now()
            boot.sysctl("start", UNIT)
        cycles, pid = observe_cycles(next_cfg, began, broker, {})
        verify_daemon(pid, payload)
        verify_unchanged_peers(before, boot.verify_units(next_cfg))
        verify_runtime_permit()
        verify_shared_safety(next_cfg)
    except BaseException:
        if changed:
            with renewal_lease(run) as lease:
                try:
                    verify_shared_safety(cfg)
                    prove_local_flat()
                    lease.assert_held()
                    boot.sysctl("stop", UNIT)
                    gate.require(quiescent(UNIT), "V4_PEER_OBSERVATION_NOT_QUIESCENT")
                    restore_known_files(snapshot, paths, digest, expected, 0)
                    boot.sysctl("daemon-reload")
                    boot.verify_units(cfg)
                except BaseException as error:
                    raise RenewalUnsettled("V4_PEER_OBSERVATION_ROLLBACK_REQUIRES_AUDIT") from error
        raise
    emit(STATUS, sourceSha=SOURCE, ordersEnabled=True, pid=pid, cycles=cycles, snapshotSha256=digest,
         patchSourceSha=plan["patchSourceSha"], bootSha256=gate.sha256(changes[BOOT_PATH]), holdSha256=HOLD, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and mode in (MODE, PREFLIGHT_MODE) and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(k) for k in (run, ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V4_PEER_OBSERVATION_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    payload = immutable_bytes(stage / PAYLOAD, 0o400)
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v4-peer-observation-recovery/v1"
                 and plan.get("operation") == MODE and plan.get("scope") == SCOPE
                 and plan.get("sourceSha") == SOURCE and plan.get("ordersEnabled") is True
                 and plan.get("killSwitchSha256") == HOLD and gate.SHA_RE.fullmatch(plan["patchSourceSha"])
                 and EXECUTOR in plan["executorsSha256"]
                 and gate.sha256(payload) == plan["filesSha256"][PAYLOAD], "V4_PEER_OBSERVATION_PLAN_INVALID")
    for key in ("bootSha256", "runnerConfigSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V4_PEER_OBSERVATION_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest,
                     "V4_PEER_OBSERVATION_EXECUTOR_CHANGED")
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as guard:
        acquire_deployment_lock(guard.fileno())
        names = {V4_CONFIG: "runnerConfigSha256", BOOT_PATH: "bootSha256"}
        original = {p: read_known_file(p, 0) for p in names}
        gate.require(all(meta and meta["sha256"] == plan[names[p]] and meta["mode"] == 0o444
                         for p, (meta, _) in original.items()), "V4_PEER_OBSERVATION_BASELINE_CHANGED")
        cfg = boot.load_plan(BOOT_PATH)
        states = verify_baseline(cfg)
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
                 else "V4_PEER_OBSERVATION_BLOCKED_" + type(error).__name__.upper())
