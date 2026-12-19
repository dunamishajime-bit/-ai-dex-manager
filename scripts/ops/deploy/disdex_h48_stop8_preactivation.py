"""Start only the certified H48 preactivation process and attest its real cycles."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

try:
    from . import disdex_runner_scoped_order_enable as gate
    from .disdex_h48_stop8_native_unit import h48_native_dropin
except ImportError:
    import disdex_runner_scoped_order_enable as gate
    from disdex_h48_stop8_native_unit import h48_native_dropin

AUTHORITY = Path("/etc/disdex/stable4/h48-stop8")
TICK = Path("/var/lib/disdex/runner-health/ticks/hype-trend-long.json")
STATE = Path("/var/lib/disdex/hype-h48")
V4_FILES = (
    "scripts/v12-v4-production-runner.ts",
    "lib/v12-v4-hype-native-peer.ts",
    "lib/v12-v4-hype-shadow-peer.ts",
    "lib/v12-v4-peer-state-owners.ts",
    "lib/v12-v4-runner-engine.ts",
)
V4_DD_REJECTION_REPAIR = "c46ce929d783651357a63d60422bde49a42926a9"
V4_Q102_HELD_FRESHNESS = "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
V4_Q102_HELD_FRESHNESS_CI = "48678222603"
V4_Q102_QUOTE_WAIT = "802717a8986f9207257d8b724539c55c07e499e9"
V4_Q102_QUOTE_WAIT_CI = "49038956954"
V4_H48_CERTIFICATE_RETRY = "df6aee89bf0243cef89ee741a53858129a9647ec"
V4_H48_CERTIFICATE_RETRY_CI = "49064827367"
V4_BUDGET_PRIORITY_RECOVERY = "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"
V4_BUDGET_PRIORITY_RECOVERY_CI = "49089497366"
V4_PEER_REVIEW_RECOVERY = "9a9987e6c855a942212d82c1f5715346da8efb9a"
V4_PEER_REVIEW_RECOVERY_CI = "49155014522"
V4_API_WAIT_REDUCTION = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
V4_API_WAIT_REDUCTION_CI = "49184642107"
V4_IDLE_STALE_RECOVERY = "e827bea3f1865967e3871e321a4c3c6b4e60cf37"
V4_IDLE_STALE_RECOVERY_CI = "49421366168"
V4_ENTRY_HOLD_RECOVERY = "19a179afc7a882acf0d5fa12cf296520682a03bb"
V4_ENTRY_HOLD_RECOVERY_CI = "49683579476"
V4_ENTRY_ROUNDTRIP_RECOVERY = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
V4_ENTRY_ROUNDTRIP_RECOVERY_CI = "50466092429"
V4_DD_REJECTION_REPAIR_CI = "48438966207"
ZERO_MUTATIONS = {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


def hype_unit(source):
    return f"disdex-hype-long@{source}.service"


def shadow_unit():
    return hype_unit(gate.BUNDLE_SOURCE_SHA)


def require_no_permit(source):
    permit = AUTHORITY / f"{source}.order-enable.json"
    gate.require(not permit.exists() and not permit.is_symlink(), "H48_NATIVE_PERMIT_ALREADY_EXISTS")


def assert_inactive(unit):
    status = gate._service_runtime_snapshot(unit)
    gate.require(status["activeState"] == "inactive" and status["pid"] == 0,
                 "H48_MULTIPLE_OR_UNCONFIRMED_HYPE_PROCESSES")


def running_snapshot(unit, source):
    status = gate._service_runtime_snapshot(unit)
    gate.require(status["activeState"] == "active" and status["subState"] == "running"
                 and status["pid"] > 0 and status["workingDirectory"] == str(gate.RELEASE_ROOT / source),
                 "H48_RUNNING_UNIT_SHA_MISMATCH")
    gate.require(Path(f"/proc/{status['pid']}/cwd").resolve(strict=True) == gate.RELEASE_ROOT / source,
                 "H48_RUNNING_PROCESS_RELEASE_MISMATCH")
    return status["pid"], status["nRestarts"]


def active_units(pattern):
    rows = gate.systemctl("list-units", "--no-legend", "--plain", "--no-pager",
                          "--state=active,activating,reloading,deactivating", pattern).splitlines()
    return {line.split()[0] for line in rows if line.strip()}


def current_hold_digest(source):
    _, _, digest = gate._read_hold_for_source(source)
    return digest


def check_readiness(source, plan_hash, v4_proof, expected_hold=None):
    gate.require(gate.SHA_RE.fullmatch(source) and gate.SHA256_RE.fullmatch(plan_hash),
                 "H48_PREACTIVATION_IDENTITY_INVALID")
    units = active_units("disdex-v12-v4@*.service")
    gate.require(len(units) == 1, "H48_COMPATIBLE_V4_NOT_RUNNING")
    v4_unit = next(iter(units))
    match = re.fullmatch(r"disdex-v12-v4@([a-f0-9]{40})\.service", v4_unit)
    gate.require(match is not None, "H48_COMPATIBLE_V4_NOT_RUNNING")
    v4_source = match[1]
    gate.require(v4_source == v4_proof.get("sourceSha"), "H48_COMPATIBLE_V4_SHA_MISMATCH")
    v4_process = running_snapshot(v4_unit, v4_source)
    v4_release = gate.RELEASE_ROOT / v4_source
    gate._validate_candidate_source(v4_source)
    v4_files = v4_proof.get("files")
    gate.require(isinstance(v4_files, dict) and set(v4_files) == set(V4_FILES), "H48_COMPATIBLE_V4_CODE_PROOF_INVALID")
    for relative in V4_FILES:
        path = v4_release / relative
        gate.require(path.is_file(), "H48_COMPATIBLE_V4_CODE_PROOF_MISSING")
        gate.root_immutable(path)
        gate.require(path.resolve() == path and gate.sha256(path.read_bytes()) == v4_files[relative],
                     "H48_COMPATIBLE_V4_CODE_PROOF_MISMATCH")
    gate._validate_v4_live_evidence(v4_release, v4_source)
    plan_path = AUTHORITY / f"{source}.plan.json"
    gate.root_immutable(plan_path, mode=0o444)
    plan_bytes = plan_path.read_bytes()
    gate.require(gate.sha256(plan_bytes) == plan_hash, "H48_NATIVE_PLAN_MISMATCH")
    hold = current_hold_digest(source)
    gate.require(hold == json.loads(plan_bytes).get("killSwitchSha256")
                 and (expected_hold is None or hold == expected_hold), "H48_NATIVE_GLOBAL_HOLD_MISMATCH")
    gate._validate_shared_safety()
    gate._validate_live_dd_observer(source, "HYPE")
    gate._validate_candidate_source(source)
    gate._safe_flat_get(gate.RELEASE_ROOT / source)
    gate.require(active_units("disdex-v12-v4@*.service") == {v4_unit}
                 and running_snapshot(v4_unit, v4_source) == v4_process, "H48_V4_CHANGED_DURING_PREFLIGHT")
    gate.require(current_hold_digest(source) == hold, "H48_NATIVE_GLOBAL_HOLD_MISMATCH")
    return hold


def native_dropin(source, plan):
    unit = hype_unit(source)
    path = Path("/etc/systemd/system") / (unit + ".d") / "~~~~disdex-h48-native-preactivation.conf"
    gate.root_immutable(path, mode=0o444)
    expected = h48_native_dropin(source, plan)
    gate.require(path.read_bytes() == expected and
                 gate._service_property(unit, "NeedDaemonReload") == "no",
                 "H48_NATIVE_EFFECTIVE_DROPIN_NOT_VALIDATED")
    command = next(line.removeprefix("ExecStart=") for line in expected.decode().splitlines()
                   if line.startswith("ExecStart=/usr/bin/env "))
    effective = gate._service_property(unit, "ExecStart")
    gate.require(effective.count("argv[]=") == 1 and f"argv[]={command} ;" in effective,
                 "H48_NATIVE_EFFECTIVE_EXECSTART_INVALID")
    return command.split()


def verify_hype_units(source, plan):
    gate.require(active_units("disdex-hype-long@*.service") == {shadow_unit()},
                 "H48_PREDECESSOR_HYPE_NOT_UNIQUE")
    assert_inactive(hype_unit(source))
    pid, _ = running_snapshot(shadow_unit(), gate.BUNDLE_SOURCE_SHA)
    args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    env = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    mode = [field for field in env if field.startswith(b"DISDEX_HYPE_ZEC_MODE=")]
    old_permit = Path("/etc/disdex/stable4/h48-time-only") / f"{gate.BUNDLE_SOURCE_SHA}.order-enable.json"
    gate.require(any(Path(os.fsdecode(part)).name == "disdex-hype-trend-live-runner.ts" for part in args)
                 and mode == [b"DISDEX_HYPE_ZEC_MODE=SHADOW"]
                 and not old_permit.exists() and not old_permit.is_symlink(),
                 "H48_PREDECESSOR_NOT_UNAUTHORIZED_SHADOW")
    gate.require(all(gate._service_property(unit, "UnitFileState") == "disabled"
                     for unit in (shadow_unit(), hype_unit(source))), "H48_PREACTIVATION_BOOT_EXCLUSIVITY_UNVERIFIED")
    require_no_permit(source)
    gate.systemctl("daemon-reload")
    native_dropin(source, plan)


def initialize_journal(source, plan):
    journal = STATE / "live" / source / "journal.json"
    if not journal.exists():
        command = native_dropin(source, plan)
        release = gate.RELEASE_ROOT / source
        env_files = (
            "/etc/disdex/disdex-v13d-v11eq-v96.env", "/etc/disdex/disdex-v12-pengu-v2-v52.env",
            "-/etc/disdex/disdex-quality102-causal-v1.env", f"-/etc/disdex/current-runtime/{source}.env",
            f"-/etc/disdex/current-runtime/{source}.hype-operator.env",
        )
        completed = subprocess.run([
            "/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
            f"--unit=disdex-h48-journal-init-{source}", "--uid=deploy", "--gid=deploy",
            f"--working-directory={release}", "--property=RuntimeMaxSec=55s",
            "--property=ProtectSystem=strict", "--property=NoNewPrivileges=true", "--property=PrivateTmp=yes",
            f"--property=BindReadOnlyPaths={gate.H48_RUNTIME_EVIDENCE_ROOT}:{gate.H48_PRIVATE_EVIDENCE_ROOT}",
            f"--property=ReadWritePaths={journal.parent} /var/lib/disdex/shared",
            *[f"--property=EnvironmentFile={path}" for path in env_files],
            "--", *command, "--initialize-journal",
        ], capture_output=True, check=False, text=True, timeout=65)
        gate.require(completed.returncode == 0, "H48_SIGNED_JOURNAL_INITIALIZATION_FAILED")
        rows = [line for line in completed.stdout.splitlines() if line.startswith("{")]
        row = json.loads(rows[-1]) if rows else {}
        gate.require(row.get("event") == "h48-native-live-journal-initialized"
                     and row.get("sourceSha") == source and row.get("planSha256") == plan
                     and row.get("ordersEnabled") is False
                     and all(type(row.get(k)) is int and row[k] == 0 for k in ZERO_MUTATIONS),
                     "H48_SIGNED_JOURNAL_INITIALIZATION_INVALID")
    value, _ = gate.read_json(journal)
    gate.require(value.get("schema") == "disdex-h48-native-execution-journal/v1"
                 and value.get("sourceSha") == source and value.get("mode") == "FLAT"
                 and value.get("position") is None and value.get("pending") is None,
                 "H48_SIGNED_JOURNAL_NOT_FLAT")
    for family in ("stop8", "stop8-retirement"):
        gate.require(not any((STATE / family / source).iterdir()), "H48_PRIOR_PROTECTION_HISTORY_PRESENT")


def attest_tick(tick, source, started_at, now, writer_group, main_group):
    unit = hype_unit(source)
    start, end = tick.get("tickStartedAt"), tick.get("tickCompletedAt")
    if (tick.get("schema") != "disdex-runner-tick/v1" or tick.get("runnerId") != "HYPE_TREND_LONG"
            or tick.get("runtimeSha") != source or tick.get("expectedSha") != source
            or tick.get("serviceUnit") != unit
            or tick.get("workingDirectory") != str(gate.RELEASE_ROOT / source)
            or type(start) is not int or type(end) is not int or not started_at <= start <= end <= now
            or now - end > 60_000 or tick.get("status") != "RESEARCH_RECORDED"
            or tick.get("newOrdersAllowed") is not False
            or any(tick.get(key, 0) != 0 for key in ZERO_MUTATIONS)
            or writer_group != main_group or ("/" + unit + "\n").encode() not in main_group):
        return None
    return end


def read_tick(source, start, pid):
    try:
        meta = TICK.lstat()
        gate.require(stat.S_ISREG(meta.st_mode) and meta.st_uid in (0, 1000)
                     and not meta.st_mode & 0o022 and 0 < meta.st_size <= 64_000, "H48_TICK_FILE_UNTRUSTED")
        tick, _ = gate.read_json(TICK)
        writer = tick.get("mainPid")
        if type(writer) is not int or writer <= 0:
            return None
        group, main = (Path(f"/proc/{process}/cgroup").read_bytes() for process in (writer, pid))
    except FileNotFoundError:
        return None
    return attest_tick(tick, source, start, gate._now_ms(), group, main)


def wait_cycles(source, start, hold):
    initial = running_snapshot(hype_unit(source), source)
    seen = []
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        assert_inactive(shadow_unit())
        require_no_permit(source)
        gate.require(running_snapshot(hype_unit(source), source) == initial, "H48_NATIVE_PROCESS_RESTARTED")
        gate.require(current_hold_digest(source) == hold, "H48_NATIVE_GLOBAL_HOLD_MISMATCH")
        stamp = read_tick(source, start, initial[0])
        if stamp is not None and (not seen or stamp > seen[-1]):
            seen.append(stamp)
            if len(seen) == 3:
                return seen
        time.sleep(2)
    raise ValueError("H48_NATIVE_CYCLES_TIMEOUT")


def preactivate(source, plan, v4_proof):
    hold = check_readiness(source, plan, v4_proof)
    verify_hype_units(source, plan)
    gate.prepare_h48_runtime_evidence(source)
    initialize_journal(source, plan)
    previous, candidate = shadow_unit(), hype_unit(source)
    try:
        gate.systemctl("stop", previous)
        assert_inactive(previous)
        require_no_permit(source)
        started = gate._now_ms()
        gate.systemctl("start", candidate)
        cycles = wait_cycles(source, started, hold)
        check_readiness(source, plan, v4_proof, hold)
        require_no_permit(source)
    except Exception:
        require_no_permit(source)
        gate.systemctl("stop", candidate)
        assert_inactive(candidate)
        if previous not in active_units("disdex-hype-long@*.service"):
            gate.systemctl("start", previous)
        raise
    return {"status": "H48_STOP8_NATIVE_PREACTIVATION_PASS", "sourceSha": source, "planSha256": plan,
            "completedCycleTimestamps": cycles, "killSwitchSha256": hold,
            "ordersEnabled": False, "orderPermitIssued": False, **ZERO_MUTATIONS}


if __name__ == "__main__":
    import fcntl

    try:
        source, plan, proof = sys.argv[1:]
        gate.require(os.geteuid() == 0, "H48_NATIVE_ROOT_REQUIRED")
        fd = os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(preactivate(source, plan, json.loads(proof))))
        finally:
            os.close(fd)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,100}", reason) else "H48_NATIVE_PREACTIVATION_BLOCKED")
