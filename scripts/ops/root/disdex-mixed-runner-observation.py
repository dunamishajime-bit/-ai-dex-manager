#!/usr/bin/env python3
"""Read-only observation for the current mixed STABLE4 deployment."""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

RELEASES = Path("/home/deploy/disdex-trading/releases")
HEALTH = Path("/var/lib/disdex/runner-health")
ETC = Path("/etc/disdex")
SHARED = Path("/var/lib/disdex/shared")
HYPE = "HYPE_TREND_LONG"
HYPE_SHA = "a8808a1f5b9295ca4bbb00d3fb16c4faefe89084"
RUNNERS = {
    "V12_V4": ("disdex-v12-v4", "v12-v4", 180),
    "PENGU_V8": ("disdex-pengu-dual-ls-v2", "pengu-v8", 3900),
    "QUALITY102_CAUSAL_V1": ("disdex-quality102-causal-v1", "quality102-causal-v1", 3900),
    "V52": ("disdex-v52-aster-only", "v52", 900),
    "FET_BRK48_RESIDUAL": ("disdex-fet-brk48", "fet-brk48-residual", 300),
    HYPE: ("disdex-hype-long", "hype-trend-long", 180),
    "IDLE_PRIORITY_SHORT": ("disdex-idle-priority-short", "idle-priority-short", 300),
}
GUARDS = {
    "SHARED_CRYPTO_RISK": "disdex-shared-crypto-risk",
    "MARGIN_GUARD": "disdex-v12-v52-margin-guard",
}


def trusted_json(path):
    meta = path.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o022:
        raise ValueError("ROOT_EVIDENCE_UNTRUSTED")
    return json.loads(path.read_bytes())


def systemctl(*args):
    return subprocess.run(
        ["/usr/bin/systemctl", *args], check=True, capture_output=True, text=True, timeout=6,
    ).stdout


def read_props(unit, *names):
    return dict(line.split("=", 1) for line in systemctl(
        "show", unit, "--property=" + ",".join(names), "--no-pager",
    ).splitlines() if "=" in line)


def pinned_unit(pin, prefix):
    sha = pin["sha"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("PIN_SHA_INVALID")
    release = RELEASES / sha
    unit = f"{prefix}@{sha}.service"
    if pin["serviceUnit"] != unit or pin["releaseRoot"] != str(release):
        raise ValueError("PIN_UNIT_OR_ROOT_INVALID")
    if release.resolve() != release or (release / ".disdex-release-sha").read_text().strip() != sha:
        raise ValueError("RELEASE_IDENTITY_MISMATCH")
    return sha, unit, release


def observe_process(unit, prefix, release):
    props = read_props(unit, "ActiveState", "SubState", "MainPID", "NRestarts", "ControlGroup", "WorkingDirectory")
    active = [
        line.split()[0] for line in systemctl(
            "list-units", "--plain", "--no-legend", "--type=service",
            "--state=active,activating,reloading,deactivating", f"{prefix}@*.service",
        ).splitlines() if line.split()
    ]
    pid = int(props["MainPID"])
    result = {
        "activeState": props["ActiveState"], "mainPid": pid,
        "nRestarts": int(props["NRestarts"]), "eligibleUnitCount": len(active),
    }
    if set(active) - {unit}:
        return result, None, "COMPETING_RUNNER_PROCESS"
    if props["ActiveState"] != "active" or props["SubState"] != "running" or not pid:
        return result, None, "PROCESS_NOT_RUNNING"
    if props["WorkingDirectory"] != str(release) or (Path("/proc") / str(pid) / "cwd").resolve(strict=True) != release:
        return result, None, "PROCESS_RELEASE_MISMATCH"
    if not props["ControlGroup"] or not in_unit(pid, props["ControlGroup"]):
        return result, None, "PROCESS_CGROUP_MISMATCH"
    return result, props["ControlGroup"], None


def in_unit(pid, group):
    try:
        memberships = (Path("/proc") / str(pid) / "cgroup").read_text().splitlines()
    except FileNotFoundError:
        return False
    return any(line.rsplit(":", 1)[-1] == group for line in memberships)


def tick_freshness(tick, sha, unit, now, maximum_age_ms, belongs):
    completed = tick.get("tickCompletedAt")
    if completed is None:
        return "TICK_TIME_MISSING"
    if type(completed) is not int or completed <= 0:
        return "TICK_TIME_INVALID"
    if completed > now:
        return "TICK_TIME_FUTURE"
    if now - completed > maximum_age_ms:
        return "TICK_STALE"
    if (tick.get("schema") != "disdex-runner-tick/v1" or tick.get("expectedSha") != sha
            or tick.get("runtimeSha") != sha or tick.get("serviceUnit") != unit):
        return "TICK_IDENTITY_MISMATCH"
    pid = tick.get("mainPid")
    if type(pid) is not int or pid <= 0 or not belongs(pid):
        return "TICK_PROCESS_MISMATCH"
    return "CURRENT"


def hype_pin(canonical):
    # Native H48+STOP8 has its own formal Root permit and release. The legacy
    # canonical runner registry does not record this separately approved pin.
    permit = trusted_json(ETC / "stable4/h48-stop8" / f"{HYPE_SHA}.order-enable.json")
    if (permit.get("schema") != "disdex-h48-stop8-scoped-order-permit/v2"
            or permit.get("approvedSha") != HYPE_SHA or permit.get("scope") != HYPE):
        raise ValueError("HYPE_NATIVE_PIN_UNVERIFIED")
    return {
        "sha": HYPE_SHA, "serviceUnit": f"disdex-hype-long@{HYPE_SHA}.service",
        "releaseRoot": str(RELEASES / HYPE_SHA), "registrySha": canonical["sha"],
    }


def observe_runner(scope, pin, now):
    prefix, tick_name, maximum_age = RUNNERS[scope]
    registry_sha = pin["sha"]
    if scope == HYPE:
        pin = hype_pin(pin)
    sha, unit, release = pinned_unit(pin, prefix)
    process, group, reason = observe_process(unit, prefix, release)
    row = {**process, "sourceSha": sha, "registrySha": registry_sha, "serviceUnit": unit}
    if reason:
        return {**row, "status": reason, "tickCompletedAt": None, "runnerReportsNewOrdersAllowed": None}
    try:
        tick = json.loads((HEALTH / "ticks" / f"{tick_name}.json").read_bytes())
    except FileNotFoundError:
        return {**row, "status": "TICK_MISSING", "tickCompletedAt": None, "runnerReportsNewOrdersAllowed": None}
    status = tick_freshness(tick, sha, unit, now, maximum_age * 1000, lambda pid: in_unit(pid, group))
    completed = tick.get("tickCompletedAt")
    order_report = tick.get("newOrdersAllowed")
    decision = tick.get("status")
    return {
        **row, "status": status, "tickCompletedAt": completed if type(completed) is int else None,
        "runnerDecision": decision if isinstance(decision, str) and re.fullmatch(r"[A-Za-z_-]{1,42}", decision) else None,
        "runnerReportsNewOrdersAllowed": order_report if status == "CURRENT" and type(order_report) is bool else None,
    }


def observe_guard(pin, prefix):
    sha, unit, release = pinned_unit(pin, prefix)
    process, _, reason = observe_process(unit, prefix, release)
    return {**process, "sourceSha": sha, "serviceUnit": unit, "status": reason or "CURRENT"}


def inspect_safely(callback, *args):
    try:
        return callback(*args)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as error:
        return {"status": "EVIDENCE_UNAVAILABLE", "errorClass": type(error).__name__}


def observe():
    pins = trusted_json(ETC / "runner-pins.json")
    if pins.get("schema") not in ("disdex-runner-pin-manifest/v1", "disdex-runner-pin-manifest/v2"):
        raise ValueError("PIN_MANIFEST_SCHEMA_INVALID")
    if pins.get("target") != "professional-dismanager.net":
        raise ValueError("PIN_MANIFEST_TARGET_INVALID")
    hold_bytes = (SHARED / "kill-switch.json").read_bytes()
    hold = json.loads(hold_bytes)
    now = time.time_ns() // 1_000_000
    runners = {
        key: inspect_safely(lambda key=key: observe_runner(key, pins["runners"][key], now))
        for key in RUNNERS
    }
    guards = {
        key: inspect_safely(lambda key=key, prefix=prefix: observe_guard(pins["runners"][key], prefix))
        for key, prefix in GUARDS.items()
    }
    return {
        "schema": "disdex-mixed-runner-observation/v1",
        "observedAt": now, "readOnly": True,
        "globalHold": {"active": hold.get("active"), "scope": hold.get("scope"),
                       "sha256": hashlib.sha256(hold_bytes).hexdigest()},
        "runners": runners, "guards": guards,
        "alertCount": sum(row["status"] != "CURRENT" for row in (*runners.values(), *guards.values())),
        "tradingEffects": {"ordersSent": 0, "cancelSent": 0, "positionChangesSent": 0},
    }


def main():
    mode = sys.argv[1:]
    value = observe()
    encoded = json.dumps(value, sort_keys=True) + "\n"
    if mode == ["--publish"]:
        target = HEALTH / "private" / "mixed-runtime-observation.json"
        temporary = target.with_name(f".{target.name}.{os.getpid()}")
        with temporary.open("x", encoding="utf-8") as stream:
            stream.write(encoded)
        temporary.replace(target)
    elif mode:
        raise ValueError("INVALID_OBSERVATION_MODE")
    print(encoded, end="")


if __name__ == "__main__":
    main()
