#!/usr/bin/env python3
"""Start seven already-authorized pinned services and persist a fail-closed boot check."""
from __future__ import annotations

import argparse
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

from disdex_runner_scoped_order_enable import _read_hold, _safe_flat_get, _validate_live_dd_observer, _validate_shared_safety

OPS = Path("/var/lib/disdex/unified-deploy")
RELEASES = Path("/home/deploy/disdex-trading/releases")
TRADING = RELEASES.parent
INSTALL = OPS / "stable4-pinned-boot-restore"
BOOT_UNIT = "disdex-stable4-pinned-boot-restore.service"
PINS = Path("/etc/disdex/runner-pins.json")
TICKS = Path("/var/lib/disdex/runner-health/ticks")
TAGS = {
    "V12_V4": "v12-v4", "V52": "v52", "PENGU_V8": "pengu-v8",
    "QUALITY102_CAUSAL_V1": "quality102-causal-v1", "FET_BRK48_RESIDUAL": "fet-brk48-residual",
    "IDLE_PRIORITY_SHORT": "idle-priority-short", "HYPE_TREND_LONG": "hype-trend-long",
}
# Match the approved HP observer's live decision cadence. In particular these
# hourly runners deliberately sleep until the next completed H1 boundary.
HOUR_BOUNDARY_RUNNERS = frozenset({"PENGU_V8", "QUALITY102_CAUSAL_V1"})
TICK_MAX_AGE_MS = {
    "V12_V4": 180_000, "V52": 300_000, "PENGU_V8": 3_900_000,
    "QUALITY102_CAUSAL_V1": 3_900_000, "FET_BRK48_RESIDUAL": 300_000,
    "IDLE_PRIORITY_SHORT": 600_000, "HYPE_TREND_LONG": 300_000,
}
MINIMUM_TICKS = {scope: 1 if scope in HOUR_BOUNDARY_RUNNERS else 3 for scope in TAGS}
SHA = re.compile(r"[a-f0-9]{40}")
UNIT = re.compile(r"disdex-[a-z0-9-]+@[a-f0-9]{40}\.service")
DIGEST = re.compile(r"[a-f0-9]{64}")
BOOT_WAIT = {"SHARED_RISK_NOT_HEALTHY", "SHARED_RISK_STALE",
             "MARGIN_GUARD_NOT_HEALTHY", "MARGIN_GUARD_STALE",
             "ASTER_SIGNED_GET_FAILED", "ASTER_SIGNED_GET_BUDGET_SATURATED",
             "BOOT_SAFETY_PEER_NOT_READY"}
BOOT_FRESHNESS_PREDECESSOR = "6b7b2f9c21c92aad68f536cb8c5848b79896be363fdf6c169e146127e35b9211"
BOOT_FRESHNESS_SUCCESSOR = "9e0fb8797c18b8120ce01b147926fbdbd122abc059e0a11fe59efe1591ba1a20"

def require(ok, cause):
    if not ok:
        raise RuntimeError(cause)

def now():
    return time.time_ns() // 1_000_000

def read_obj(path):
    data = json.loads(path.read_bytes())
    require(isinstance(data, dict), "REQUIRED_DOCUMENT_INVALID:" + path.name)
    return data

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def trusted(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            "ARTIFACT_NOT_ROOT_PROTECTED:" + path.name)

def sysctl(*args):
    return subprocess.run(["/usr/bin/systemctl", *args], check=True, capture_output=True,
                          text=True, timeout=30).stdout.strip()

def run_state(unit):
    keys = ("ActiveState", "SubState", "MainPID", "WorkingDirectory", "NRestarts",
            "NeedDaemonReload", "LoadState", "FragmentPath", "DropInPaths", "ExecMainStartTimestampMonotonic")
    return dict(line.split("=", 1) for line in sysctl("show", unit, "-p", ",".join(keys)).splitlines() if "=" in line)

def load_plan(path):
    trusted(path)
    plan = read_obj(path)
    require(plan.get("schema") == "disdex-pinned-boot-restore/v1", "RESTORE_PLAN_SCHEMA")
    rows = plan["runners"]
    require(len(rows) == len(TAGS) and {row["scope"] for row in rows} == set(TAGS), "RESTORE_SCOPE")
    require(len({row["unit"] for row in rows}) == len(rows), "RESTORE_UNIT_DUPLICATE")
    for row in rows:
        require(SHA.fullmatch(row["sha"]) and UNIT.fullmatch(row["unit"])
                and row["unit"].endswith("@" + row["sha"] + ".service"), "RESTORE_PIN_FORMAT")
    return plan

def verify_shared(plan):
    # The canonical hold is allowed to be deploy-owned mode 0600 by the
    # existing Root contract. Bind its validated bytes to the current plan.
    _, _, hold_digest = _read_hold()
    require(hold_digest == plan["holdSha256"], "GLOBAL_HOLD_MISMATCH")
    for key in ("current", "previous"):
        require(str((TRADING / key).resolve()) == plan["trading" + key.title()], "TRADING_SELECTOR_CHANGED")
    _validate_shared_safety()
    for peer in plan["safety"]:
        unit = run_state(peer["unit"])
        require(unit["ActiveState"] == "active" and unit["SubState"] == "running"
                and int(unit["MainPID"]) > 0 and unit["WorkingDirectory"] == str(RELEASES / peer["sha"]),
                "BOOT_SAFETY_PEER_NOT_READY")

def inspect_units(plan, *, allow_q102_reconciliation=False):
    trusted(PINS)
    pins = read_obj(PINS)["runners"]
    rows = plan["runners"]
    expected = {r["unit"] for r in rows}
    possible = [r["unit"].split("@", 1)[0] + "@*.service" for r in rows]
    active = sysctl("list-units", "--plain", "--no-legend", "--state=active,activating,reloading", *possible)
    active_names = {line.split()[0] for line in active.splitlines() if line.split()}
    require(active_names <= expected, "CONFLICTING_RUNNER_INSTANCE")

    states = {}
    for row in rows:
        scope, unit, sha = row["scope"], row["unit"], row["sha"]
        r = pins[scope]
        require([r.get("sha"), r.get("serviceUnit")] == row["pin"], "RUNTIME_PIN_CHANGED:" + scope)
        state = run_state(unit)
        release = RELEASES / sha
        require(state["LoadState"] == "loaded" and state["NeedDaemonReload"] == "no"
                and state["WorkingDirectory"] == str(release), "SYSTEMD_WIRING_CHANGED:" + scope)
        marker = release / ".disdex-release-sha"
        trusted(marker)
        require(marker.read_text().strip() == sha, "RELEASE_MARKER_MISMATCH:" + scope)
        artifacts = dict(row["artifacts"])
        system_files = set(state["DropInPaths"].split() + [state["FragmentPath"]])
        require(system_files == {name for name in artifacts if name.endswith(".conf")
                                 or name.endswith(".service")}, "SYSTEMD_ARTIFACT_LIST_CHANGED:" + scope)
        for name, expected_hash in artifacts.items():
            path = Path(name)
            trusted(path)
            require(DIGEST.fullmatch(expected_hash) and digest(path) == expected_hash, "AUTHORITY_ARTIFACT_CHANGED:" + scope)
        permit_name = next(name for name in artifacts if name.endswith(".order-enable.json"))
        permit = read_obj(Path(permit_name))
        require(permit.get("approvedSha") == sha and permit.get("scope") == scope
                and permit.get("ordersEnabled") is True and permit.get("killSwitchSha256") == plan["holdSha256"]
                and type(permit.get("expiresAt")) is int and permit["expiresAt"] > 0,
                "ORDER_AUTHORITY_INVALID:" + scope)
        reconciling_q102 = (allow_q102_reconciliation and scope == "QUALITY102_CAUSAL_V1"
                            and state["ActiveState"] == "activating")
        require(state["ActiveState"] in ("inactive", "active", "failed") or reconciling_q102,
                "SYSTEMD_STATE_UNSTABLE:" + scope)
        states[scope] = {**state, "OrderPermitCurrent": permit["expiresAt"] > now() + 120_000}
    return states

def verify_units(plan):
    states = inspect_units(plan)
    for scope, state in states.items():
        require(state["OrderPermitCurrent"], "ORDER_AUTHORITY_NOT_CURRENT:" + scope)
    return states


def staged_idle_view(plan, plan_path, staged_path):
    trusted(staged_path)
    staged = read_obj(staged_path)
    scope = "IDLE_PRIORITY_SHORT"
    old = next(row for row in plan["runners"] if row["scope"] == scope)
    row = staged["stagedRunner"]
    require(staged.get("schema") == "disdex-v4-recovery-staged-idle/v1"
            and staged["installedBootSha256"] == digest(plan_path)
            and staged["predecessorUnit"] == old["unit"] and row["scope"] == scope
            and row["sha"] == "8496943e5a50c091c98b01f41e61b2517ecb8fd0"
            and row["unit"] == "disdex-idle-priority-short@" + row["sha"] + ".service",
            "V4_RESTORE_IDLE_STAGE_IDENTITY_CHANGED")
    marker = Path("/etc/disdex/runner-order-enable/bundles/28b026a3077a3154ddc4508288b7e855b5dc921d9fc51cb8fda7f5d0b9609ad4.active.json")
    require(not marker.exists() and not marker.is_symlink(), "V4_RESTORE_IDLE_STAGE_ALREADY_ARMED")
    mask = Path("/etc/systemd/system") / old["unit"]
    old_state = run_state(old["unit"])
    require(mask.is_symlink() and os.readlink(mask) == "/dev/null" and old_state["MainPID"] == "0"
            and old_state["ActiveState"] == "inactive", "V4_RESTORE_IDLE_PREDECESSOR_NOT_ISOLATED")
    effective = {**plan, "runners": [row if entry["scope"] == scope else entry for entry in plan["runners"]]}
    idle = inspect_units(effective)[scope]
    receipt = {}
    require(idle["OrderPermitCurrent"] and idle["ActiveState"] == "active"
            and idle["SubState"] == "running" and int(idle["MainPID"]) > 0
            and tick_at(row, int(idle["MainPID"]), 0, capture=receipt)
            and receipt[scope].get("newOrdersAllowed") is False, "V4_RESTORE_IDLE_STAGE_NOT_HELD")
    return effective


def restore_existing_v4(plan, plan_path, staged_idle=None):
    """Recover the stopped V4 instance using its existing, current authority."""
    installed = INSTALL / "plan.json"
    trusted(installed)
    require(digest(plan_path) == digest(installed), "V4_RESTORE_INSTALLED_PLAN_CHANGED")
    effective = staged_idle_view(plan, plan_path, staged_idle) if staged_idle else plan
    states = inspect_units(effective)
    state = states["V12_V4"]
    require(state["OrderPermitCurrent"], "ORDER_AUTHORITY_NOT_CURRENT:V12_V4")
    require(all(s["ActiveState"] == "active" and s["SubState"] == "running"
                for scope, s in states.items() if scope != "V12_V4"),
            "V4_RESTORE_OTHER_RUNNER_NOT_READY")
    verify_shared(plan)
    row = next(r for r in plan["runners"] if r["scope"] == "V12_V4")
    if staged_idle:
        _validate_live_dd_observer(row["sha"], "V4")
        evidence_path = Path("/etc/disdex/v12-v4-evidence/refresh-commit.json")
        trusted(evidence_path)
        evidence = read_obj(evidence_path)
        captured = datetime.fromisoformat(evidence["capturedAt"].replace("Z", "+00:00")).timestamp()
        require(evidence["sha"] == row["sha"] and evidence["scope"] == "V4_EVIDENCE_REFRESH_ONLY"
                and 0 <= time.time() - captured <= 900, "V4_RESTORE_EXECUTION_EVIDENCE_STALE")
    venue = _safe_flat_get(RELEASES / row["sha"])
    if state["ActiveState"] != "active":
        require(state["MainPID"] == "0" and state["ActiveState"] in ("failed", "inactive"),
                "V4_RESTORE_STATE_UNSTABLE")
        if staged_idle:
            require(staged_idle_view(plan, plan_path, staged_idle) == effective, "V4_RESTORE_IDLE_STAGE_CHANGED")
        require(inspect_units(effective)["V12_V4"] == state, "V4_RESTORE_STATE_CHANGED")
        sysctl("start", row["unit"])
    observed = inspect_units(effective)["V12_V4"]
    require(observed["OrderPermitCurrent"] and observed["ActiveState"] == "active"
            and observed["SubState"] == "running" and int(observed["MainPID"]) > 0,
            "V4_RESTORE_NOT_RUNNING")
    verify_shared(plan)
    return {"phase": "V4_EXISTING_AUTHORITY_RESTORE_PASS", "sourceSha": row["sha"],
            "pid": int(observed["MainPID"]), "flatReadOnly": venue, "holdSha256": plan["holdSha256"]}

def tick_identity_at(row, pid, started, tick):
    at = tick.get("tickCompletedAt")
    begin = tick.get("tickStartedAt")
    if type(at) is not int or type(begin) is not int or not started <= begin <= at <= now():
        return None
    if now() - at > TICK_MAX_AGE_MS[row["scope"]]:
        return None
    child = tick.get("mainPid")
    if type(child) is not int or child <= 0:
        return None
    require(tick.get("schema") == "disdex-runner-tick/v1" and tick.get("runnerId") == row["scope"]
            and tick.get("runtimeSha") == tick.get("expectedSha") == row["sha"]
            and tick.get("serviceUnit") == row["unit"] and tick.get("mode") != "MONITOR_ONLY"
            and tick.get("workingDirectory") == str(RELEASES / row["sha"]), "NEW_TICK_SCOPE_MISMATCH:" + row["scope"])
    def cgroup(n):
        return (Path("/proc") / str(n) / "cgroup").read_bytes()
    require(cgroup(child) == cgroup(pid) and ("/" + row["unit"]).encode() in cgroup(pid),
            "NEW_TICK_PROCESS_MISMATCH:" + row["scope"])
    return at


def verified_completed_tick(row, pid, started, tick):
    if tick.get("status") in ("failed", "error", "manual-review", "locked"):
        return None
    return tick_identity_at(row, pid, started, tick)


def tick_at(row, pid, started, *, capture=None):
    try:
        tick = read_obj(TICKS / (TAGS[row["scope"]] + ".json"))
        at = verified_completed_tick(row, pid, started, tick)
        if at is not None and capture is not None:
            capture[row["scope"]] = tick
        return at
    except FileNotFoundError:
        return None

def process_start_floor(state, action_start):
    if state["ActiveState"] != "active":
        return action_start
    pid_start = int(state["ExecMainStartTimestampMonotonic"])
    elapsed = time.monotonic_ns() // 1_000 - pid_start
    require(pid_start > 0 and elapsed >= 0, "RUNNER_MAIN_START_CLOCK_INVALID")
    return now() - elapsed // 1_000 - 1_000


def verify_cycles(plan, start_floors, timeout=600):
    deadline = time.monotonic() + timeout
    observed = {}
    while time.monotonic() < deadline:
        verify_shared(plan)
        for row in plan["runners"]:
            scope = row["scope"]
            current = run_state(row["unit"])
            if current["ActiveState"] == "failed":
                raise RuntimeError("RESTORE_RUNNER_FAILED:" + scope)
            if current["ActiveState"] != "active" or current["SubState"] != "running":
                continue
            pid = int(current["MainPID"])
            if pid <= 0:
                continue
            prev_pid, restarts, last, count = observed.get(scope, (pid, current["NRestarts"], 0, 0))
            require(pid == prev_pid and current["NRestarts"] == restarts, "RUNNER_RESTART_DURING_RECOVERY:" + scope)
            at = tick_at(row, pid, start_floors[scope])
            if at and at > last:
                observed[scope] = (pid, restarts, at, count+1)
        if all(observed.get(scope, (0, 0, 0, 0))[3] >= needed for scope, needed in MINIMUM_TICKS.items()):
            verify_units(plan)
            return {scope: {"pid": values[0], "lastTickAt": values[2], "cycles": values[3]}
                    for scope, values in observed.items()}
        time.sleep(3)
    raise RuntimeError("RECOVERY_TICKS_NOT_OBSERVED")

def install_boot_check(plan_path):
    root = Path(__file__).resolve().parent
    require(INSTALL.exists() is False or INSTALL.is_dir() and not INSTALL.is_symlink()
            and INSTALL.stat().st_uid == 0 and not INSTALL.stat().st_mode & 0o022, "BOOT_PACKAGE_DIR_NOT_TRUSTED")
    INSTALL.mkdir(mode=0o755, exist_ok=True)
    paths = {
        INSTALL / "restore.py": Path(__file__).read_bytes(),
        INSTALL / "plan.json": plan_path.read_bytes(),
        INSTALL / "disdex_runner_scoped_order_enable.py": (root / "disdex_runner_scoped_order_enable.py").read_bytes(),

        Path("/etc/systemd/system") / BOOT_UNIT: (root / BOOT_UNIT).read_bytes(),
    }
    # A different existing installation is never overwritten.
    for destination, source in paths.items():
        if destination.exists() or destination.is_symlink():
            trusted(destination)
            require(destination.read_bytes() == source, "DIFFERENT_BOOT_PACKAGE_ALREADY_INSTALLED")
    for destination, source in paths.items():
        if not destination.exists():
            with destination.open("xb") as fd:
                fd.write(source)
                os.fchmod(fd.fileno(), 0o444)
    sysctl("daemon-reload")
    sysctl("enable", BOOT_UNIT)
    require(sysctl("is-enabled", BOOT_UNIT) == "enabled", "BOOT_RECOVERY_ENABLE_FAILED")

def check_recovery_state(plan, *, boot_deadline=None):
    while True:
        try:
            states = verify_units(plan)
            verify_shared(plan)
            v4 = next(row for row in plan["runners"] if row["scope"] == "V12_V4")
            return states, _safe_flat_get(RELEASES / v4["sha"])
        except (RuntimeError, ValueError) as exc:
            # Shared safety and the boot controller raise different exception
            # types. Only the exact transient codes qualify for the boot wait.
            if boot_deadline is None or str(exc) not in BOOT_WAIT or time.monotonic() >= boot_deadline:
                raise
            time.sleep(5)


def boot_freshness_candidate(raw):
    observed = hashlib.sha256(raw).hexdigest()
    if observed == BOOT_FRESHNESS_SUCCESSOR:
        return raw
    require(observed == BOOT_FRESHNESS_PREDECESSOR, "BOOT_CONTROLLER_CHANGED")
    anchor = b'            except RuntimeError as exc:\n                if args.mode != "boot"'
    require(raw.count(anchor) == 1, "BOOT_FRESHNESS_ANCHOR_MISMATCH")
    candidate = raw.replace(anchor, anchor.replace(b"RuntimeError", b"(RuntimeError, ValueError)"))
    require(hashlib.sha256(candidate).hexdigest() == BOOT_FRESHNESS_SUCCESSOR, "BOOT_FRESHNESS_CANDIDATE_MISMATCH")
    return candidate


def apply_boot_freshness(plan_path, expected_boot, controller, before, candidate):
    from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_one

    require(digest(plan_path) == expected_boot, "CURRENT_RESTORE_BOOT_DIGEST_MISMATCH")
    require(read_known_file(controller, 0) == before, "BOOT_CONTROLLER_CHANGED")
    metadata, raw = before
    if candidate != raw:
        capture_known_files(Path(__file__).resolve().parent / "boot-controller-before", [controller], 0)
        restore_one(controller, candidate, metadata)
    current = read_known_file(controller, 0)[0]
    require(current == {**metadata, "sha256": BOOT_FRESHNESS_SUCCESSOR}, "BOOT_CONTROLLER_READBACK_MISMATCH")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("preflight", "execute", "boot", "recover-v4", "recover-current",
                                          "repair-current-boot"), required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--expected-boot-sha")
    parser.add_argument("--staged-idle-proof", type=Path)
    args = parser.parse_args()
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    require(args.staged_idle_proof is None or args.mode == "recover-v4", "V4_RESTORE_IDLE_STAGE_SCOPE_INVALID")
    # Match the common production deployment lock. Boot restores only after the
    # risk and margin units publish current state, with a bounded wait.
    deadline = time.monotonic() + 150 if args.mode == "boot" else None
    lock_path = OPS / "deployment-execution.lock"
    trusted(lock_path)
    with lock_path.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.mode == "recover-v4":
            require(args.plan == INSTALL / "plan.json" and DIGEST.fullmatch(args.expected_boot_sha or ""),
                    "V4_RESTORE_EXPECTED_INSTALLED_BOOT_REQUIRED")
            trusted(args.plan)
            require(digest(args.plan) == args.expected_boot_sha, "V4_RESTORE_EXPECTED_BOOT_DIGEST_MISMATCH")
            plan = load_plan(args.plan)
            extra = {"staged_idle": args.staged_idle_proof} if args.staged_idle_proof else {}
            print(json.dumps(restore_existing_v4(plan, args.plan, **extra)), flush=True)
            return
        if args.mode in ("recover-current", "repair-current-boot"):
            from disdex_aster_capacity_recovery_files import read_known_file

            require(args.plan == INSTALL / "plan.json" and DIGEST.fullmatch(args.expected_boot_sha or ""),
                    "CURRENT_RESTORE_INSTALLED_BOOT_REQUIRED")
            trusted(args.plan)
            require(digest(args.plan) == args.expected_boot_sha, "CURRENT_RESTORE_BOOT_DIGEST_MISMATCH")
            controller = INSTALL / "restore.py"
            controller_before = read_known_file(controller, 0)
            metadata, raw = controller_before
            require(metadata and metadata["gid"] == 0 and metadata["mode"] == 0o444, "BOOT_CONTROLLER_UNTRUSTED")
            candidate = boot_freshness_candidate(raw)
            require(sysctl("is-enabled", BOOT_UNIT) == "enabled", "BOOT_RECOVERY_NOT_ENABLED")
        plan = load_plan(args.plan)
        if args.mode == "repair-current-boot":
            states = verify_units(plan)
            require(all(state["ActiveState"] == "active" and state["SubState"] == "running"
                        and int(state["MainPID"]) > 0 for state in states.values()), "BOOT_REPAIR_RUNNER_NOT_ACTIVE")
            verify_shared(plan)
            apply_boot_freshness(args.plan, args.expected_boot_sha, controller, controller_before, candidate)
            print(json.dumps({"phase": "BOOT_FRESHNESS_REPAIR_PASS", "bootSha256": args.expected_boot_sha,
                              "controllerSha256": BOOT_FRESHNESS_SUCCESSOR,
                              "runnerPids": {scope: int(s["MainPID"]) for scope, s in states.items()}}), flush=True)
            return
        states, signed = check_recovery_state(plan, boot_deadline=deadline)
        print(json.dumps({"phase": "PREFLIGHT_PASS", "mode": args.mode,
                          "flatReadOnly": signed, "runners": len(states)}), flush=True)
        if args.mode == "preflight":
            return
        if args.mode == "recover-current":
            apply_boot_freshness(args.plan, args.expected_boot_sha, controller, controller_before, candidate)
        start = now()
        stopped = [row["unit"] for row in plan["runners"] if states[row["scope"]]["ActiveState"] != "active"]
        if stopped:
            sysctl("start", "--no-block", *stopped)
        floors = {scope: process_start_floor(state, start) for scope, state in states.items()}
        proof = verify_cycles(plan, floors)
        if args.mode == "execute":
            install_boot_check(args.plan)
        print(json.dumps({"phase": "RESTORE_PASS", "mode": args.mode, "bootRecoveryEnabled": True,
                          "holdSha256": plan["holdSha256"], "cycles": proof}), flush=True)

if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
        # Log a fixed machine reason with optional runner scope, never raw
        # environment, credentials or subprocess stderr.
        message = str(exc)
        reason = message if re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[A-Za-z0-9_.@-]+)?", message) else type(exc).__name__
        print(json.dumps({"phase": "RESTORE_STOPPED", "reason": reason}), file=sys.stderr)
        sys.exit(1)
