"""Repair the FET ownership-reader pin while preserving all live authority artifacts."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import time

import disdex_stable4_pinned_boot_restore as boot
import disdex_runner_scoped_order_enable as gate
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_aster_capacity_unit_plan import bind_q102_owner, FET_OWNER_ENV, FINAL, SYSTEMD


FET = "FET_BRK48_RESIDUAL"
Q102 = "QUALITY102_CAUSAL_V1"
FET_STATE = Path("/var/lib/disdex/fet-brk48-residual/state.json")
Q102_STATE = Path("/var/lib/disdex/quality102-causal-v1/state.json")
OWNER_PATH_ENV = "QUALITY102_CAUSAL_V1_STATE_PATH"
PEER_ENV = (FET_OWNER_ENV, OWNER_PATH_ENV, "FET_BRK48_STATE_PATH")


def process_environment(pid):
    selected = {}
    for item in (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0"):
        key, _, value = item.partition(b"=")
        if key in tuple(name.encode() for name in PEER_ENV):
            selected[key.decode()] = value.decode("utf-8")
    return selected


def check_local_state(fet, q102, states):
    for row, path in ((fet, FET_STATE), (q102, Q102_STATE)):
        info, raw = read_known_file(path, 1000)
        boot.require(info is not None and info["uid"] == 1000, "FET_PEER_LEDGER_UNTRUSTED:" + row["scope"])
        ledger = json.loads(raw)
        boot.require(ledger.get("runtimeCommitSha") == row["sha"] and ledger.get("strategyId") == row["scope"]
                     and not any(ledger.get(field) is not None for field in ("position", "pending", "manualReview")),
                     "FET_PEER_LEDGER_NOT_FLAT_OR_PIN_MISMATCH:" + row["scope"])
        env = process_environment(states[row["scope"]]["MainPID"])
        boot.require(env.get(OWNER_PATH_ENV) == str(Q102_STATE), "FET_Q102_LEDGER_PATH_MISMATCH")
        if row["scope"] == Q102:
            boot.require(env.get(FET_OWNER_ENV) == q102["sha"], "Q102_EFFECTIVE_PIN_MISMATCH")
        else:
            boot.require(env.get("FET_BRK48_STATE_PATH") == str(FET_STATE), "FET_LOCAL_LEDGER_PATH_MISMATCH")


def propose(plan, fet, q102, dropin, old_dropin):
    replacement = bind_q102_owner(old_dropin, fet["sha"], q102["sha"])
    boot.require(replacement != old_dropin, "FET_Q102_PIN_ALREADY_ALIGNED")
    artifacts = [[name, gate.sha256(replacement) if name == str(dropin) else digest]
                 for name, digest in fet["artifacts"]]
    rows = [{**row, "artifacts": artifacts} if row["scope"] == FET else row for row in plan["runners"]]
    return replacement, gate.canonical({**plan, "runners": rows})


def preflight(plan_path, boot_sha):
    boot.require(boot.digest(plan_path) == boot_sha, "FET_Q102_BOOT_DIGEST_CHANGED")
    plan = boot.load_plan(plan_path)
    states = boot.verify_units(plan)
    boot.verify_shared(plan)
    rows = {row["scope"]: row for row in plan["runners"]}
    fet, q102, v4 = (rows[scope] for scope in (FET, Q102, "V12_V4"))
    for scope, state in states.items():
        boot.require(state["ActiveState"] == "active" and state["SubState"] == "running"
                     and int(state["MainPID"]) > 0, "FET_Q102_PEER_NOT_RUNNING:" + scope)
    check_local_state(fet, q102, states)
    reverse = boot.sysctl("show", fet["unit"], "--value", "-p", "RequiredBy,BoundBy,ConsistsOf,PropagatesStopTo")
    boot.require(not reverse, "FET_STOP_WOULD_PROPAGATE")
    dropin = SYSTEMD / (fet["unit"] + ".d") / FINAL
    info, raw = read_known_file(dropin, 1000)
    boot.require(info is not None and info["uid"] == info["gid"] == 0 and info["mode"] == 0o444
                 and dict(fet["artifacts"]).get(str(dropin)) == info["sha256"], "FET_LIVE_DROPIN_UNVERIFIED")
    replacement, plan_next = propose(plan, fet, q102, dropin, raw)
    inventory = boot._safe_flat_get(boot.RELEASES / v4["sha"])
    check_local_state(fet, q102, states)
    return plan, states, fet, q102, v4, dropin, replacement, plan_next, inventory


def wait_for_pid(unit, previous_pid, expected_peer, span=15):
    deadline = time.monotonic() + span
    while time.monotonic() < deadline:
        state = boot.run_state(unit)
        if state["ActiveState"] == "active" and state["SubState"] == "running" and int(state["MainPID"]) > 0:
            if state["MainPID"] != previous_pid:
                try:
                    env = process_environment(state["MainPID"])
                except FileNotFoundError:
                    env = {}
                if env.get(FET_OWNER_ENV) == expected_peer and env.get(OWNER_PATH_ENV) == str(Q102_STATE):
                    return state
        time.sleep(0.25)
    raise RuntimeError("FET_NEW_PROCESS_NOT_READY")


def execute(plan_path, boot_sha, next_sha, run, v4):
    with account_lease(v4["sha"], run) as lease:
        try:
            plan, states, fet, q102, _, dropin, replacement, plan_next, inventory = preflight(plan_path, boot_sha)
            boot.require(gate.sha256(plan_next) == next_sha, "FET_Q102_SUCCESSOR_DIGEST_CHANGED")
            unit = fet["unit"]
            old_pid = states[FET]["MainPID"]
            dropin_meta, dropin_old = read_known_file(dropin, 1000)
            plan_meta, plan_old = read_known_file(plan_path, 1000)
            boot.require(plan_meta["sha256"] == boot_sha and dropin_meta["sha256"] == dict(fet["artifacts"])[str(dropin)],
                         "FET_Q102_ROLLBACK_SOURCE_CHANGED")
            report = Path(__file__).resolve().parent
            for name, data in (("fet-live.before", dropin_old), ("boot-plan.before", plan_old)):
                gate.install_exact(report / name, data, mode=0o400)
            lease.assert_held()
            boot.require(0 <= boot.now() - inventory["observedAt"] <= 30_000, "FET_Q102_SIGNED_INVENTORY_STALE")
        except BaseException:
            lease.release()
            raise

        try:
            boot.sysctl("stop", unit)
            boot.require(boot.run_state(unit)["MainPID"] == "0", "FET_OLD_PROCESS_NOT_STOPPED")
            lease.assert_held()
            restore_one(dropin, replacement, dropin_meta)
            restore_one(plan_path, plan_next, plan_meta)
            boot.sysctl("daemon-reload")
            plan = boot.load_plan(plan_path)
            boot.require(boot.digest(plan_path) == next_sha, "FET_Q102_SUCCESSOR_READBACK_MISMATCH")
            boot.verify_units(plan)
            boot.verify_shared(plan)
            lease.assert_held()
            started = boot.now()
            boot.sysctl("start", "--no-block", unit)
            state = wait_for_pid(unit, old_pid, q102["sha"])
            pid = state["MainPID"]
            env = process_environment(pid)
            boot.require(env.get(FET_OWNER_ENV) == q102["sha"] and env.get(OWNER_PATH_ENV) == str(Q102_STATE),
                         "FET_Q102_EFFECTIVE_PIN_NOT_APPLIED")
            boot.require(boot.run_state(q102["unit"])["MainPID"] == states[Q102]["MainPID"], "Q102_PROCESS_CHANGED")
            lease.assert_held()
        except BaseException:
            # The account is still fenced and was signed flat; restore exact bytes.
            lease.assert_held()
            boot.sysctl("stop", unit)
            restore_one(dropin, dropin_old, dropin_meta)
            restore_one(plan_path, plan_old, plan_meta)
            boot.sysctl("daemon-reload")
            boot.verify_units(boot.load_plan(plan_path))
            boot.sysctl("start", "--no-block", unit)
            lease.release()
            raise
        lease.release()

    # Once unfenced, preserve the installed state even if observations fail.
    cycles = []
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline and len(cycles) < 3:
        current = boot.run_state(unit)
        boot.require(current["MainPID"] == pid and current["NRestarts"] == state["NRestarts"]
                     and current["ActiveState"] == "active" and current["SubState"] == "running", "FET_RESTARTED_AFTER_PIN_REPAIR")
        captured = {}
        tick = boot.tick_at(fet, int(pid), started, capture=captured)
        if tick and (not cycles or tick > cycles[-1]):
            env = process_environment(captured[FET]["mainPid"])
            boot.require(env.get(FET_OWNER_ENV) == q102["sha"] and env.get(OWNER_PATH_ENV) == str(Q102_STATE),
                         "FET_Q102_EFFECTIVE_TICK_PIN_MISMATCH")
            cycles.append(tick)
        if len(cycles) < 3:
            time.sleep(3)
    boot.require(len(cycles) == 3, "FET_THREE_REAL_TICKS_NOT_OBSERVED")
    observed = boot.verify_units(plan)
    boot.verify_shared(plan)
    boot.require(all(s["MainPID"] == states[scope]["MainPID"] for scope, s in observed.items() if scope != FET),
                 "UNRELATED_RUNNER_PID_CHANGED")
    print(json.dumps({"phase": "FET_Q102_PIN_REPAIR_PASS", "fetSource": fet["sha"], "q102Source": q102["sha"],
                      "pid": pid, "restarts": state["NRestarts"], "cycles": cycles, "bootSha": next_sha,
                      "holdSha": plan["holdSha256"], "preCutoverInventory": inventory}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("fet-peer-preflight", "repair-fet-peer"))
    parser.add_argument("boot_sha")
    parser.add_argument("next_sha")
    parser.add_argument("run")
    args = parser.parse_args()
    boot.require(os.geteuid() == 0 and boot.DIGEST.fullmatch(args.boot_sha) and gate.RUN_ID_RE.fullmatch(args.run),
                 "FET_Q102_ROOT_IDENTITY_INVALID")
    plan_path = boot.INSTALL / "plan.json"
    lock_path = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock_path)
    with lock_path.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.mode == "fet-peer-preflight":
            plan, _, fet, q102, _, _, replacement, plan_next, inventory = preflight(plan_path, args.boot_sha)
            print(json.dumps({"phase": "FET_Q102_PIN_PREFLIGHT_PASS", "fetSource": fet["sha"], "q102Source": q102["sha"],
                              "expectedBootSha": args.boot_sha, "nextBootSha": gate.sha256(plan_next),
                              "nextDropinSha": gate.sha256(replacement), "holdSha": plan["holdSha256"],
                              "inventory": inventory}), flush=True)
            return
        boot.require(boot.DIGEST.fullmatch(args.next_sha), "FET_Q102_SUCCESSOR_DIGEST_REQUIRED")
        boot.require(boot.digest(plan_path) == args.boot_sha, "FET_Q102_BOOT_DIGEST_CHANGED")
        plan = boot.load_plan(plan_path)
        v4 = next(row for row in plan["runners"] if row["scope"] == "V12_V4")
        execute(plan_path, args.boot_sha, args.next_sha, args.run, v4)


if __name__ == "__main__":
    main()
