"""Replace only the existing V4 engine mount under the protected V4 goal."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import signal
import sys
import time

import disdex_v4_inj_protected_cutover as v4


ENGINE, ORDER_CYCLE = v4.FILES
PATHS = (v4.BOOT, v4.DROPIN)


def verify_flat(lease):
    lease.assert_held()
    metadata, raw = v4.read_known_file(v4.STATE, 1000)
    ledger = json.loads(raw)
    venue = v4.read_inventory()
    state = ledger["state"]
    v4.gate.require(ledger["schema"] == 2 and ledger["releaseSha"] == v4.SOURCE
                    and not state.get("executionReview") and not state["foreign"]
                    and venue["positions"] == venue["orders"] == []
                    and all(r["qty"] == 0 and r["status"] in ("CLOSED", "CANCELLED") for r in state["legs"].values())
                    and all(r["stage"] == "TERMINAL" for r in ledger["intents"].values())
                    and all(r["phase"] == "CLOSED" for r in ledger["protections"].values()),
                    "V4_CONTENTION_FLAT_INVENTORY_NOT_PROVED")
    v4.require_fresh_pending()
    lease.assert_held()
    v4.gate.require(v4.read_known_file(v4.STATE, 1000)[0] == metadata, "V4_CONTENTION_LEDGER_CHANGED")
    v4.boot.verify_shared(v4.boot.load_plan(v4.BOOT))
    return metadata["sha256"]


def observe(plan, config, old_pid, peers, started, run):
    row = next(r for r in config["runners"] if r["scope"] == v4.SCOPE)
    deadline = time.monotonic() + 540
    stamps = []
    pair = None
    while time.monotonic() < deadline:
        state, current_peers = v4.scopes(config)
        v4.gate.require(current_peers == peers and v4.active(state) and state["NRestarts"] == "0",
                        "V4_CONTENTION_RUNTIME_CHANGED")
        pid = int(state["MainPID"])
        v4.gate.require(pid != old_pid and (pair is None or pid == pair[0]), "V4_CONTENTION_MAIN_PID_CHANGED")
        seen = {}
        stamp = v4.boot.tick_at(row, pid, started, capture=seen)
        tick = seen.get(v4.SCOPE, {})
        if stamp and (not stamps or stamp > stamps[-1]) and tick.get("status") == "observing" and tick.get("reason") in (
                "NO_NATIVE_ENTRY_CANDIDATES", "NO_FRESH_NON_DUPLICATE_CANDIDATE", "NO_ACTION"):
            child = tick["mainPid"]
            v4.gate.require(pair is None or pair == (pid, child), "V4_CONTENTION_TICK_PID_CHANGED")
            pair = pid, child
            v4.verified_mount(child, {**plan["filesSha256"], **plan["preservedSha256"]})
            v4.verify_authority(child)
            stamps.append(stamp)
            v4.emit("V4_INJ_CYCLE_VERIFIED", sourceSha=v4.SOURCE, pid=pid, producerPid=child, cycle=len(stamps), tickAt=stamp)
            if len(stamps) == 3:
                with v4.account_lease(v4.SOURCE, run) as lease:
                    try:
                        verify_flat(lease)
                        verified, others = v4.scopes(config)
                        v4.gate.require(v4.stable_identity(verified) == v4.stable_identity(state) and others == peers,
                                        "V4_CONTENTION_FINAL_RUNTIME_CHANGED")
                    finally:
                        lease.release()
                return pid, child, stamps
        time.sleep(4)
    raise RuntimeError("V4_CONTENTION_THREE_CYCLES_MISSING")


def replacement(plan, config, old_dropin, artifact_dir, engine_bytes):
    new = deepcopy(config)
    row = v4.exact_one([r for r in new["runners"] if r["scope"] == v4.SCOPE], "V4_CONTENTION_RUNNER_PIN_INVALID")
    files = dict(row["artifacts"])
    v4.gate.require(len(files) == len(row["artifacts"]) and row["sha"] == v4.SOURCE
                    and row["unit"] == v4.UNIT and files.get(str(v4.DROPIN)) == v4.gate.sha256(old_dropin),
                    "V4_CONTENTION_RUNNER_PIN_INVALID")
    expected = (Path(ENGINE).name + ".src", Path(ORDER_CYCLE).name + ".src", "sha256sums")
    old_engine, order, old_sums = [
        v4.exact_one([Path(name) for name in files if Path(name).name == filename
                      and Path(name).parent.parent == v4.ARTIFACTS], "V4_CONTENTION_OVERLAY_FILE_NOT_UNIQUE")
        for filename in expected
    ]
    v4.gate.require(old_engine.parent == order.parent == old_sums.parent
                    and files[str(old_engine)] == plan["baseSha256"][ENGINE]
                    and files[str(order)] == plan["preservedSha256"][ORDER_CYCLE],
                    "V4_CONTENTION_BASE_HASH_CHANGED")
    baseline = (f"[Service]\nBindReadOnlyPaths={old_engine}:{v4.RELEASE / ENGINE}\n"
                f"BindReadOnlyPaths={order}:{v4.RELEASE / ORDER_CYCLE}\n"
                f"ExecStartPre=/usr/bin/sha256sum --strict --check {old_sums}\n").encode()
    v4.gate.require(old_dropin == baseline, "V4_CONTENTION_EXISTING_DROPIN_CHANGED")
    new_engine, new_sums = artifact_dir / expected[0], artifact_dir / expected[2]
    hashes = (f"{plan['filesSha256'][ENGINE]}  {new_engine}\n"
              f"{plan['preservedSha256'][ORDER_CYCLE]}  {order}\n").encode()
    dropin = baseline.replace(os.fsencode(old_engine), os.fsencode(new_engine)).replace(os.fsencode(old_sums), os.fsencode(new_sums))
    for path, payload in ((new_engine, engine_bytes), (new_sums, hashes), (v4.DROPIN, dropin)):
        predecessor = {new_engine: old_engine, new_sums: old_sums, v4.DROPIN: v4.DROPIN}[path]
        idx = row["artifacts"].index([str(predecessor), files[str(predecessor)]])
        row["artifacts"][idx] = [str(path), v4.gate.sha256(payload)]
    return new, dropin, {new_engine: engine_bytes, new_sums: hashes}


def execute(plan, raw, engine_bytes, candidate, run, ci, campaign):
    gate, boot = v4.gate, v4.boot
    original = {path: v4.read_known_file(path, 0) for path in PATHS}
    config = boot.load_plan(v4.BOOT)
    v4.gate.require(original[v4.BOOT][1] and json.loads(original[v4.BOOT][1]) == config
                    and config["holdSha256"] == plan["holdSha256"] and original[v4.DROPIN][1],
                    "V4_CONTENTION_BASELINE_UNTRUSTED")
    boot.verify_shared(config)
    states = boot.verify_units(config)
    before, peers = v4.scopes(config)
    gate.require(v4.active(before) and before["NRestarts"] == "0"
                 and v4.active(boot.run_state(v4.BROKER)) and boot.sysctl("is-active", v4.REFRESH) == "active",
                 "V4_CONTENTION_CURRENT_UNIT_NOT_READY")
    v4.require_refresh_lease(plan["holdSha256"], boot.now())
    v4.require_fresh_pending()
    v4.verify_runtime_permit()
    old_pid = int(before["MainPID"])
    v4.verified_mount(old_pid, {**plan["baseSha256"], **plan["preservedSha256"]})
    plan_digest = gate.sha256(raw)
    artifact_dir = v4.ARTIFACTS / plan_digest
    successor, dropin, artifacts = replacement(plan, config, original[v4.DROPIN][1], artifact_dir, engine_bytes)
    changes = {v4.DROPIN: dropin, v4.BOOT: gate.canonical(successor)}
    expected = {p: {"sha256":gate.sha256(data), "mode":0o444, "uid":0, "gid":0} for p, data in changes.items()}
    snapshot = v4.OPS / run
    digest = None
    stopped = False
    try:
        with v4.account_lease(v4.SOURCE, run) as lease:
            try:
                book = verify_flat(lease)
                v4.emit(v4.READY, sourceSha=v4.SOURCE)
                v4.authorize(v4.read_token(), candidate, run, ci, campaign, plan_digest, consume=True, orders_enabled=True)
                gate.require(boot.verify_units(boot.load_plan(v4.BOOT)) == states
                             and all(v4.read_known_file(p, 0) == original[p] for p in PATHS)
                             and v4.read_known_file(v4.STATE, 1000)[0]["sha256"] == book,
                             "V4_CONTENTION_PREDECESSOR_CHANGED")
                v4.require_refresh_lease(plan["holdSha256"], boot.now())
                v4.require_fresh_pending()
                gate.trusted_dir(v4.ARTIFACTS, 0o755)
                v4.install_or_verify_artifacts(artifact_dir, artifacts)
                digest = v4.capture_known_files(snapshot, PATHS, 0)
                lease.assert_held()
                stopped = True
                v4.service("stop")
                gate.require(v4.quiescent(v4.UNIT), "V4_CONTENTION_NOT_QUIESCENT")
                verify_flat(lease)
                for path, payload in changes.items():
                    v4.restore_one(path, payload, expected[path])
                    gate.require(v4.read_known_file(path, 0) == (expected[path], payload), "V4_CONTENTION_WRITE_READBACK_FAILED")
                boot.sysctl("daemon-reload")
                v4.scopes(successor)
                lease.assert_held()
                started = boot.now()
                v4.service("start")
            finally:
                lease.release()
        pid, child, times = observe(plan, successor, old_pid, peers, started, run)
    except BaseException:
        if stopped:
            with v4.account_lease(v4.SOURCE, run) as lease:
                try:
                    verify_flat(lease)
                    v4.service("stop")
                    gate.require(v4.quiescent(v4.UNIT), "V4_CONTENTION_ROLLBACK_NOT_QUIESCENT")
                    v4.restore_known_files(snapshot, PATHS, digest, expected, 0)
                    boot.sysctl("daemon-reload")
                    v4.scopes(boot.load_plan(v4.BOOT))
                    v4.service("start")
                finally:
                    lease.release()
            v4.emit(v4.ROLLED_BACK, sourceSha=v4.SOURCE, **v4.COUNTERS)
        raise
    v4.emit(v4.DONE, sourceSha=v4.SOURCE, patchSourceSha=plan["patchSourceSha"], pid=pid, producerPid=child,
            cycles=times, snapshotSha256=digest, holdSha256=plan["holdSha256"], ordersEnabled=True, **v4.COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate, boot = v4.gate, v4.boot
    gate.require(os.geteuid() == 0 and mode == "reduce-hype-contention" and gate.SHA_RE.fullmatch(candidate)
                 and gate.RUN_ID_RE.fullmatch(run) and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign),
                 "V4_CONTENTION_INVOCATION_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = v4.immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan["schema"] == "disdex-v4-hype-contention-overlay/v1" and plan["sourceSha"] == v4.SOURCE
                 and plan["scope"] == v4.SCOPE and plan["ordersEnabled"] is True
                 and set(plan["filesSha256"]) == set(plan["baseSha256"]) == {ENGINE}
                 and ORDER_CYCLE in plan["preservedSha256"], "V4_CONTENTION_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(v4.immutable_bytes(stage / name, 0o400)) == digest, "V4_CONTENTION_EXECUTOR_MISMATCH")
    engine = v4.immutable_bytes(stage / (Path(ENGINE).name + ".src"), 0o400, release_digest=plan["filesSha256"][ENGINE])
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as fd:
        v4.acquire_deployment_lock(fd.fileno())
        execute(plan, raw, engine, candidate, run, ci, campaign)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, v4.interrupted)
    signal.signal(signal.SIGHUP, v4.interrupted)
    try:
        main()
    except Exception as exc:
        why = str(exc)
        sys.exit(why if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,125}", why) else "V4_CONTENTION_OVERLAY_BLOCKED")
