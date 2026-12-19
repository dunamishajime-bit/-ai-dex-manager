"""Reconcile the attested LTC close and restore the incumbent V4 authority."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import (
    capture_known_files, read_known_file, restore_known_files, restore_one,
)
from disdex_h48_stop8_permit_renewal import renewal_lease
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_budget_repair_live import (
    COUNTERS, V4Transition, active, authorize, emit, interrupted,
    quiescent, read_token, stable_identity, verify_runtime_permit,
)

MODE = "execute"
PREFLIGHT_MODE = "preflight"
PREFLIGHT = "V4_LTC_RECOVERY_PREFLIGHT_PASS"
READY = "V4_LTC_RECOVERY_READY_FOR_SIGNATURE"
STATUS = "V4_LTC_RECOVERY_COMMITTED"
SOURCE = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
PATCH = "c0db4bf7beeb6a59ad8b3bc3bce952fc03cc6670"
SCOPE = "V12_V4"
HOLD = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf"
EXECUTOR = Path(__file__).name
PLAN_ROOT = Path("docs/implementation/v4-ltc-recovery")
RELEASE = gate.RELEASE_ROOT / SOURCE
UNIT = f"disdex-v12-v4@{SOURCE}.service"
BROKER = f"disdex-v4-rate-budget-broker@{SOURCE}.service"
REFRESH = f"disdex-v4-dynamic-evidence-refresh@{SOURCE}"
DD_UNIT = "disdex-stable4-live-dd-writer.service"
DD_PROOF = Path("/etc/disdex/stable4-dd-owner-manual-close.json")
DD_LEDGER = Path("/var/lib/disdex/shared/stable4-live/dd-ledger.json")
DD_BOOK = DD_LEDGER.with_name("private-book.json")
DD_RUNTIME = gate.RELEASE_ROOT / "2609d22c25e20ea048eb6eca5be477c88597ff9c"
DD_PROGRAM = gate.RELEASE_ROOT / "aabdce90ef749da59a9cdafbf35e9febf36af880" / "scripts/disdex-stable4-live-dd-writer.ts"
IDLE_REASONS = {"NO_FRESH_NON_DUPLICATE_CANDIDATE", "NO_NATIVE_ENTRY_CANDIDATES"}
CLOSE_ORDER_DIGEST = "45f30b876102c7a25f5b8ee7ced710c25bb0c29c8a5640eb706915e70ed23334"
HOLD_PATH = Path("/var/lib/disdex/shared/kill-switch.json")
LEDGER = Path("/var/lib/disdex/v12-v4/orders.json")
BOOT = boot.INSTALL / "plan.json"
CURRENT = boot.OPS / "current-plan.json"
CONFIG = Path("/etc/systemd/system") / (UNIT + ".d") / "zzzzzzzzzzz-aster-capacity-v4.conf"
OPS = boot.OPS / "v4-ltc-recovery"
ARTIFACTS = Path("/etc/disdex/v4-ltc-recovery")
PROJECTION = ARTIFACTS / PATCH
WITNESS = "disdex-v4-ltc-close-witness.ts"
PAYLOADS = {
    "v12-v4-hype-native-peer.ts": "lib/v12-v4-hype-native-peer.ts",
    "v12-v4-production-runner.ts": "scripts/v12-v4-production-runner.ts",
}
TRANSITION = V4Transition(
    "19a179afc7a882acf0d5fa12cf296520682a03bb", SOURCE,
    "f1d2f44ee6be3422af4972beef82172bc47b92bf2017989c68b2cdf16d28d411",
    "48c282e26d43c5f75fc3d046c9170a4b9744c764f8697edf41e11e4ecce83cb6",
    "5565c43d3c76b06ce0a342e048969214f184b56a8bd0579ee9a27e9e0b77f882",
    "756bf6dd72da0337cb4b01530a7402db239cc319",
)

RUN_WITNESS = """set -e
set -a
for config in /etc/disdex/disdex-v13d-v11eq-v96.env /etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do
    . "$config"
done
set +a
export HOME=/home/deploy NODE_ENV=production
export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json
exec /usr/sbin/runuser -u deploy --preserve-environment -- /usr/bin/node node_modules/tsx/dist/cli.mjs "$@"
"""


def witness(stage, plan, mode, run):
    content = immutable_bytes(stage / WITNESS, 0o400)
    gate.require(gate.sha256(content) == plan["witnessSha256"], "V4_LTC_WITNESS_CHANGED")
    with tempfile.TemporaryDirectory(prefix="disdex-v4-ltc-", dir="/run") as directory:
        path = Path(directory)
        os.chown(path, 0, 1000)
        path.chmod(0o750)
        script = path / WITNESS
        restore_one(script, content, {"uid": 0, "gid": 1000, "mode": 0o440})
        process = subprocess.run(
            ["/bin/bash", "-c", RUN_WITNESS, WITNESS, str(script), mode, run],
            cwd=RELEASE, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=150,
        )
    reason = process.stderr.strip().splitlines()
    if process.returncode:
        last = reason[-1] if reason else ""
        raise ValueError(last if re.fullmatch(r"(?:V4_|ASTER_)[A-Z0-9_:]{3,120}", last)
                         else "V4_LTC_READ_ONLY_WITNESS_FAILED")
    proof = json.loads(process.stdout)["proof"]
    gate.require(proof["schema"] == "stable4-dd-owner-manual-close/v1" and proof["symbol"] == "LTCUSDT"
                 and proof["runner"] == "V4" and proof["quantity"] == .418 and proof["side"] == "BUY"
                 and proof["atMs"] == 1797706588800 and proof["reconciliationRunId"] == run
                 and gate.sha256(proof["orderId"].encode()) == CLOSE_ORDER_DIGEST,
                 "V4_LTC_SIGNED_PROOF_INVALID")
    return proof


def merge_dd_proof(original, proof):
    if original is None:
        rows = []
    else:
        current = json.loads(original)
        rows = current["proofs"] if current.get("schema") == "stable4-dd-owner-manual-close-set/v1" else [current]
    gate.require(isinstance(rows, list) and len(rows) < 64 and all(
        row["schema"] == proof["schema"] and row["baselineAt"] == proof["baselineAt"] for row in rows
    ), "V4_LTC_PRIOR_DD_PROOF_INVALID")
    matches = [row for row in rows if row["symbol"] == proof["symbol"]
               and (row["orderId"] == proof["orderId"] or row["fillId"] == proof["fillId"])]
    if matches:
        gate.require(len(matches) == 1 and all(matches[0].get(key) == value for key, value in proof.items()
                     if key != "reconciliationRunId"), "V4_LTC_DD_PROOF_CONFLICT")
        return original
    return gate.canonical({"schema": "stable4-dd-owner-manual-close-set/v1", "proofs": [*rows, proof]})


def inspect_writer():
    state = boot.run_state(DD_UNIT)
    gate.require(active(state) and state["WorkingDirectory"] == str(DD_RUNTIME), "V4_LTC_DD_WRITER_CHANGED")
    process = Path("/proc") / state["MainPID"]
    gate.require(os.fsencode(DD_PROGRAM) in (process / "cmdline").read_bytes().split(b"\0"),
                 "V4_LTC_DD_WRITER_PROGRAM_CHANGED")
    program = (process / "root" / DD_PROGRAM.relative_to("/")).read_bytes()
    gate.require(b"readStable4ManualCloseProofs" in program and bytes(DD_PROOF) in program,
                 "V4_LTC_DD_WRITER_MANUAL_PROOF_UNAVAILABLE")
    return state


def check_authority():
    gate.require(gate.sha256(HOLD_PATH.read_bytes()) == HOLD, "V4_LTC_GLOBAL_HOLD_CHANGED")
    gate._validate_v4_live_evidence(RELEASE, SOURCE)
    verify_runtime_permit(TRANSITION)
    gate.require(boot.sysctl("is-active", REFRESH + ".timer") == "active"
                 and active(boot.run_state(BROKER)), "V4_LTC_REFRESH_OR_BROKER_INACTIVE")


def inspect_stopped(cfg):
    gate.require(cfg["holdSha256"] == HOLD and quiescent(UNIT)
                 and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                     "disdex-v12-v4-monitor@*.service"),
                 "V4_LTC_NOT_QUIESCENT")
    boot.verify_shared(cfg)
    cohort = boot.inspect_units(cfg)
    gate.require(cohort[SCOPE]["OrderPermitCurrent"] and
                 all(active(state) for scope, state in cohort.items() if scope != SCOPE),
                 "V4_LTC_PEER_OR_PERMIT_NOT_READY")
    return cohort


def verify_peers(cfg, before):
    states = boot.inspect_units(cfg)
    gate.require(all(stable_identity(states[key]) == stable_identity(before[key])
                 for key in before if key != SCOPE), "V4_LTC_PEER_RUNTIME_CHANGED")
    return states[SCOPE]


def projection(cfg, old, payloads):
    artifacts = {PROJECTION / (name + ".src"): value for name, value in payloads.items()}
    sums = PROJECTION / "sha256sums"
    artifacts[sums] = b"".join(f"{gate.sha256(raw)}  {path}\n".encode() for path, raw in artifacts.items())
    additional = "\n\n[Service]\n"
    for name, target in PAYLOADS.items():
        additional += f"BindReadOnlyPaths={PROJECTION / (name + '.src')}:{RELEASE / target}\n"
    additional += f"ExecStartPre=/usr/bin/sha256sum --strict --check {sums}\n"
    gate.require(bytes(ARTIFACTS) not in old, "V4_LTC_PROJECTION_ALREADY_PRESENT")
    changes = {CONFIG: old.rstrip(b"\n") + additional.encode()}
    updated = deepcopy(cfg)
    row = next(row for row in updated["runners"] if row["scope"] == SCOPE)
    paths = dict(row["artifacts"])
    gate.require(paths.get(str(CONFIG)) == gate.sha256(old)
                 and not paths.keys() & {str(path) for path in artifacts}, "V4_LTC_BOOT_PROJECTION_CONFLICT")
    paths.update({str(path): gate.sha256(raw) for path, raw in (artifacts | changes).items()})
    row["artifacts"] = [list(item) for item in paths.items()]
    return updated, {**changes, BOOT: gate.canonical(updated)}, artifacts


def wait_dd(proof, original_state):
    deadline = time.monotonic() + 110
    while time.monotonic() < deadline:
        try:
            gate._validate_live_dd_observer(SOURCE, "V4")
            snapshot = json.loads(DD_LEDGER.read_bytes())
            book = json.loads(DD_BOOK.read_bytes())
            key = proof["symbol"] + "|" + proof["orderId"]
            trade = book["fills"].get(proof["symbol"] + "|" + proof["fillId"])
            if (snapshot["state"]["updatedAt"] > original_state["updatedAt"] and trade
                    and str(trade["orderId"]) == proof["orderId"]
                    and key not in book.get("externalOrders", {})
                    and key not in book.get("externalReconciliation", {}).get("settledKeys", [])):
                gate.require(all(snapshot["state"]["runners"][name]["maximumDd"] >= row["maximumDd"]
                                 for name, row in original_state["runners"].items()), "V4_LTC_DD_HIGH_WATER_CHANGED")
                return
        except ValueError as error:
            if str(error) not in ("LIVE_DD_LEDGER_NOT_RECONCILED", "LIVE_DD_LEDGER_NOT_FRESH",
                                  "LIVE_DD_WRITER_RUNTIME_MISMATCH"):
                raise
        time.sleep(3)
    raise ValueError("V4_LTC_DD_SIGNED_MARK_NOT_RECONCILED")


def observe(cfg, peers, payloads, started):
    row = next(row for row in cfg["runners"] if row["scope"] == SCOPE)
    cycles = []
    pid = child = None
    deadline = time.monotonic() + 380
    while time.monotonic() < deadline:
        state = verify_peers(cfg, peers)
        gate.require(active(state) and state["NRestarts"] == "0"
                     and (pid is None or pid == int(state["MainPID"])), "V4_LTC_RESTART_DURING_VALIDATION")
        pid = int(state["MainPID"])
        captures = {}
        stamp = boot.tick_at(row, pid, started, capture=captures)
        if stamp and (not cycles or cycles[-1] < stamp):
            tick = captures[SCOPE]
            if tick["status"] != "blocked" and (tick["status"] != "observing" or tick["reason"] in IDLE_REASONS):
                gate.require(child is None or child == tick["mainPid"], "V4_LTC_NODE_PID_CHANGED")
                child = tick["mainPid"]
                root = Path("/proc") / str(child) / "root" / RELEASE.relative_to("/")
                for name, target in PAYLOADS.items():
                    gate.require((root / target).read_bytes() == payloads[name], "V4_LTC_PAYLOAD_MOUNT_CHANGED")
                cycles.append(stamp)
                if len(cycles) == 3:
                    return pid, child, cycles
        time.sleep(3)
    raise ValueError("V4_LTC_THREE_COMPLETED_TICKS_MISSING")


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(candidate) and gate.RUN_ID_RE.fullmatch(run)
                 and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign)
                 and mode in (MODE, PREFLIGHT_MODE), "V4_LTC_ROOT_ARGUMENT_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan["schema"] == "disdex-v4-ltc-manual-close-and-peer-recovery/v1"
                 and plan["sourceSha"] == SOURCE and plan["patchSourceSha"] == PATCH
                 and plan["scope"] == SCOPE and plan["ordersEnabled"] is True
                 and plan["operation"] == MODE and set(plan["filesSha256"]) == set(PAYLOADS)
                 and EXECUTOR in plan["executorsSha256"], "V4_LTC_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest, "V4_LTC_EXECUTOR_CHANGED")
    payloads = {name: immutable_bytes(stage / name, 0o400) for name in PAYLOADS}
    for name, payload in payloads.items():
        gate.require(gate.sha256(payload) == plan["filesSha256"][name]
                     and immutable_bytes(gate.RELEASE_ROOT / PATCH / PAYLOADS[name],
                                         release_digest=plan["filesSha256"][name]) == payload
                     and immutable_bytes(RELEASE / PAYLOADS[name],
                                         release_digest=plan["baseFilesSha256"][name]) != payload,
                     "V4_LTC_PAYLOAD_CHANGED")
    with os.fdopen(os.open(boot.OPS / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        for path, key in ((BOOT, "bootSha256"), (CONFIG, "runnerConfigSha256"),
                          (boot.PINS, "pinsSha256"), (CURRENT, "currentPlanSha256")):
            meta, _ = read_known_file(path, 0)
            gate.require(meta is not None and meta["sha256"] == plan[key], "V4_LTC_ROOT_BASELINE_CHANGED")
        cfg = boot.load_plan(BOOT)
        peers = inspect_stopped(cfg)
        check_authority()
        prior_writer = inspect_writer()
        next_cfg, changes, artifacts = projection(cfg, CONFIG.read_bytes(), payloads)
        prior_proof, proof_bytes = read_known_file(DD_PROOF, 0)
        proof = witness(stage, plan, PREFLIGHT_MODE, run)
        verify_peers(cfg, peers)
        merged = merge_dd_proof(proof_bytes, proof)
        target_boot = gate.sha256(changes[BOOT])
        if mode == PREFLIGHT_MODE:
            emit(PREFLIGHT, sourceSha=SOURCE, ordersEnabled=False, positions=0, openOrders=0,
                 nextBootSha256=target_boot, holdSha256=HOLD, **COUNTERS)
            return
        emit(READY, sourceSha=SOURCE)
        authorize(read_token(), candidate, run, ci, campaign, gate.sha256(raw), consume=True)
        require_writer = inspect_writer()
        gate.require(stable_identity(require_writer) == stable_identity(prior_writer), "V4_LTC_DD_WRITER_CHANGED")
        OPS.mkdir(mode=0o700, exist_ok=True)
        snapshot = OPS / run
        gate.trusted_dir(OPS, 0o700)
        backup = capture_known_files(snapshot, [*changes, DD_PROOF, LEDGER, DD_LEDGER, DD_BOOK], 1000)
        original_state = json.loads(DD_LEDGER.read_bytes())["state"]
        gate.require(read_known_file(DD_PROOF, 0) == (prior_proof, proof_bytes), "V4_LTC_DD_PROOF_RACE")
        require_flat = witness(stage, plan, "apply", run)
        gate.require(require_flat == proof, "V4_LTC_SIGNED_WITNESS_MOVED")
        if merged != proof_bytes:
            restore_one(DD_PROOF, merged, {"uid": 0, "gid": 0, "mode": 0o444})
        gate.require(immutable_bytes(DD_PROOF, 0o444) == merged, "V4_LTC_DD_PROOF_READBACK_FAILED")
        boot.sysctl("restart", DD_UNIT)
        wait_dd(proof, original_state)
        for directory in (ARTIFACTS, PROJECTION):
            directory.mkdir(mode=0o755, exist_ok=True)
            gate.trusted_dir(directory, 0o755)
        for path, data in artifacts.items():
            if path.exists():
                gate.require(immutable_bytes(path, 0o444) == data, "V4_LTC_PROJECTION_CHANGED")
            else:
                gate.install_exact(path, data, mode=0o444)
        targets = list(changes)
        before = {path: read_known_file(path, 0) for path in targets}
        expected = {path: {**before[path][0], "sha256": gate.sha256(data)} for path, data in changes.items()}
        config_snapshot = OPS / (run + "-config")
        config_digest = capture_known_files(config_snapshot, targets, 0)
        changed = False
        try:
            with renewal_lease(run) as lease:
                verify_peers(cfg, peers)
                gate._safe_flat_get(RELEASE)
                check_authority()
                lease.assert_held()
                changed = True
                for path, data in changes.items():
                    gate.require(read_known_file(path, 0) == before[path], "V4_LTC_BASELINE_MOVED")
                    restore_one(path, data, before[path][0])
                    gate.require(read_known_file(path, 0) == (expected[path], data), "V4_LTC_BOOT_WRITE_FAILED")
                boot.sysctl("daemon-reload")
                began = boot.now()
                boot.sysctl("start", UNIT)
            pid, child, cycles = observe(next_cfg, peers, payloads, began)
            check_authority()
            boot.verify_shared(next_cfg)
            gate._validate_live_dd_observer(SOURCE, "V4")
        except BaseException:
            if changed:
                with renewal_lease(run) as lease:
                    # Leave a possibly exposed patched runner in place if flatness cannot be proved.
                    gate._safe_flat_get(RELEASE)
                    lease.assert_held()
                    boot.sysctl("stop", UNIT)
                    gate.require(quiescent(UNIT), "V4_LTC_ROLLBACK_UNIT_NOT_QUIESCENT")
                    # Settlement is a witnessed historical fact and stays committed.
                    restore_known_files(config_snapshot, targets, config_digest, expected, 0)
                    boot.sysctl("daemon-reload")
                    inspect_stopped(cfg)
            raise
        emit(STATUS, sourceSha=SOURCE, ordersEnabled=True, pid=pid, nodePid=child, cycles=cycles,
             bootSha256=target_boot, patchSourceSha=PATCH, holdSha256=HOLD, snapshotSha256=backup, **COUNTERS)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z0-9_:]{3,125}", reason)
                 else "V4_LTC_ROOT_BLOCKED_" + type(error).__name__.upper())
