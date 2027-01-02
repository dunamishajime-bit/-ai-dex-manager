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
BOOT_PLAN = Path("/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json")
SHARED_MARGIN_DIR = SHARED / "margin-risk"
LEGACY_MARGIN_DIR = Path("/home/deploy/ai-dex-manager-v96-paper/.runtime-state/disdex-v13d-v11eq-v96/margin-risk")
MARGIN_STATE_DIR = "DISDEX_V96_V52_MARGIN_GUARD_STATE_DIR"
MARGIN_STATE_FILE = "DISDEX_V96_V52_MARGIN_GUARD_STATE_FILE"
MARGIN_PREORDER_ENABLED = "DISDEX_V96_V52_PREORDER_MARGIN_GUARD_ENABLED"
IDLE_MARGIN_AGE = "DISDEX_IDLE_PRIORITY_MARGIN_MAX_AGE_MS"
IDLE_SCOPE = "IDLE_PRIORITY_SHORT"
IDLE_STRICT_MS = 90_000
IDLE_FLAT_MS = 330_000
# Only interpret the flat-account exception when the deployed runtime's
# configuration, call site and policy are identical to the reviewed code.
IDLE_FLAT_POLICY_FILES = {
    "config/idlePriorityShortRuntime.ts": ("109a1138dee5783994282e2d5ea30f83d6ef98b3b732a82582626e58663682f6",),
    "lib/idle-priority-short-runner.ts": (
        "7977fa8e2043b86ec6590790dbe4125c30f2963452b8e960bce2371574d438f8",  # 71ad3dfd, rollback
        "87bccced16e85b1fbaeb69cf32409fb732de8a3dfa748045225ffbb0fdf6ca2d",  # 3ecb6517, scoped HOLD
        "58fe9c49252daf303c244dc5edb24b130563b421934698c63e859a30ce251cbc",
    ),
    "lib/idle-margin-age-policy.ts": ("778888e5dbb97a32f55cbd3925f825554a1af697c788b0d160e0356a7182466c",),
}
# Each approved row identifies a single reviewed runtime, in this exact path order.
IDLE_HELD_POLICY_PATHS = tuple(IDLE_FLAT_POLICY_FILES) + (
    "lib/aster-v3-client.ts", "lib/direct-trade-executor.ts", "lib/disdex-aster-global-rate-budget.ts",
)
IDLE_HELD_POLICY_HASHES = ((
    "109a1138dee5783994282e2d5ea30f83d6ef98b3b732a82582626e58663682f6",
    "0a829eda0531df1990be937e7d8c2fe0e2cf73666e96bc86f7476de0b39ed680",
    "2cb2400f30161e53f80b33582b35ed43747cd84ad317c0430fbc5d0e4b2f541c",
    "8f0a127920de72af61c91c90ec432c68b1e0c8dfc8a6b00377bbdff9072fb5ec",
    "81a510539de0ad4dc8e55dd5aa20e7fed78d45a25f9fbbd7b8c945bea27a8520",
    "3fff635cfa20ae1a151fc361712f35d0cccb2a2f2e6685f3a23f7c7b71c179ee",
),)
IDLE_HELD_MS = 180_000
MARGIN_ENV_NAMES = frozenset({MARGIN_STATE_DIR, MARGIN_STATE_FILE, MARGIN_PREORDER_ENABLED, IDLE_MARGIN_AGE})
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


def trusted_bytes(path, owners=(0,)):
    meta = path.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid not in owners or meta.st_mode & 0o022:
        raise ValueError("ROOT_EVIDENCE_UNTRUSTED")
    return path.read_bytes()


def trusted_json(path):
    return json.loads(trusted_bytes(path))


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
    # The root boot plan includes the exact independently approved native H48
    # process and permit digest. Never select a unit from observed PIDs alone.
    plan = trusted_json(BOOT_PLAN)
    rows = [row for row in plan["runners"] if row.get("scope") == HYPE]
    if plan.get("schema") != "disdex-pinned-boot-restore/v1" or len(rows) != 1:
        raise ValueError("HYPE_NATIVE_BOOT_PIN_UNVERIFIED")
    row = rows[0]
    sha = row["sha"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("HYPE_NATIVE_BOOT_SHA_INVALID")
    unit = f"disdex-hype-long@{sha}.service"
    path = ETC / "stable4/h48-stop8" / f"{sha}.order-enable.json"
    raw = trusted_bytes(path)
    permit = json.loads(raw)
    hold_sha = hashlib.sha256((SHARED / "kill-switch.json").read_bytes()).hexdigest()
    if (row.get("unit") != unit or [str(path), hashlib.sha256(raw).hexdigest()] not in row.get("artifacts", [])
            or permit.get("schema") != "disdex-h48-stop8-scoped-order-permit/v2"
            or permit.get("approvedSha") != sha or permit.get("scope") != HYPE
            or permit.get("policy") != "H48_R4_RESIDENT_STOP8"
            or permit.get("killSwitchSha256") != hold_sha or plan.get("holdSha256") != hold_sha):
        raise ValueError("HYPE_NATIVE_PIN_UNVERIFIED")
    return {"sha": sha, "serviceUnit": unit, "releaseRoot": str(RELEASES / sha), "registrySha": canonical["sha"]}


def read_margin_environment(pid):
    records = (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    result = {}
    for record in records:
        name, sep, value = record.partition(b"=")
        if sep and name.decode("ascii", errors="ignore") in MARGIN_ENV_NAMES:
            result[name.decode("ascii")] = value.decode("utf-8")
    return result


def read_margin_bytes(path):
    # The actual Margin Guard writer uses a private deploy directory and
    # group-readable/writable 0660 JSON. Boot authority files still require
    # the stricter root-owned check above.
    parent = path.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 1000
            or parent.st_gid != 1000 or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError("MARGIN_GUARD_DIRECTORY_UNTRUSTED")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 1000 or meta.st_gid != 1000
                or stat.S_IMODE(meta.st_mode) != 0o660 or not 0 < meta.st_size <= 65_536):
            raise ValueError("MARGIN_GUARD_FILE_UNTRUSTED")
        return stream.read(65_537)


def reviewed_idle_margin_policy(release):
    try:
        hashes = {name: hashlib.sha256(trusted_bytes(release / name)).hexdigest() for name in IDLE_FLAT_POLICY_FILES}
        if all(hashes[name] in digests for name, digests in IDLE_FLAT_POLICY_FILES.items()):
            return {"idle_flat_max_age_ms": IDLE_FLAT_MS}
        prefix = tuple(hashes.values())
        if any(row[:len(prefix)] == prefix for row in IDLE_HELD_POLICY_HASHES):
            extra = tuple(hashlib.sha256(trusted_bytes(release / name)).hexdigest()
                          for name in IDLE_HELD_POLICY_PATHS[len(prefix):])
            if prefix + extra in IDLE_HELD_POLICY_HASHES:
                return {"idle_flat_max_age_ms": IDLE_FLAT_MS, "idle_held_policy": True}
    except (OSError, ValueError):
        pass
    return {}


def observe_preorder_margin(scope, environment, now, *, v4_entry_snapshot=False, idle_flat_max_age_ms=None, idle_held_policy=False):
    if v4_entry_snapshot:
        # assertV4EntrySafety reads a fixed path, independent of legacy
        # shared-runtime environment variables inherited by the process.
        path = SHARED_MARGIN_DIR / "guard-live.json"
        result = {"path": str(path), "preorderCheckEnabled": True}
    else:
        configured_dir = environment.get(MARGIN_STATE_DIR)
        if not configured_dir:
            return {"status": "GUARD_PATH_UNAVAILABLE"}
        path = Path(configured_dir) / "guard-live.json"
        if path.parent not in (SHARED_MARGIN_DIR, LEGACY_MARGIN_DIR):
            return {"status": "GUARD_PATH_UNVERIFIED"}
        result = {"path": str(path), "preorderCheckEnabled": environment.get(MARGIN_PREORDER_ENABLED) == "true"}
        expected_file = environment.get(MARGIN_STATE_FILE)
        if expected_file and Path(expected_file) != path:
            return {**result, "status": "GUARD_PATH_MISMATCH"}
    try:
        guard = json.loads(read_margin_bytes(path))
    except FileNotFoundError:
        return {**result, "status": "GUARD_FILE_MISSING"}
    except (UnicodeError, json.JSONDecodeError):
        return {**result, "status": "GUARD_JSON_INVALID"}
    except (OSError, ValueError):
        return {**result, "status": "GUARD_FILE_UNTRUSTED"}
    if (not isinstance(guard, dict) or type(guard.get("schemaVersion")) is not int or guard["schemaVersion"] != 1
            or guard.get("strategyId") != "DISDEX_V96_V52_SHARED_MARGIN_GUARD" or guard.get("mode") != "live"
            or type(guard.get("ordersAllowed")) is not bool):
        return {**result, "status": "GUARD_SCHEMA_OR_IDENTITY_MISMATCH"}
    checked = guard.get("checkedAt")
    if type(checked) is not int or checked <= 0 or checked > now:
        return {**result, "status": "GUARD_TIME_INVALID"}
    period = guard.get("pollIntervalMs")
    if type(period) is not int or not 0 < period <= 300_000:
        return {**result, "status": "GUARD_POLL_INTERVAL_INVALID"}
    max_age = 360_000 if v4_entry_snapshot else period + 60_000
    held_max_age = None
    conditional_max_age = None
    if scope == IDLE_SCOPE:
        raw_limit = environment.get(IDLE_MARGIN_AGE, "90000")
        if not re.fullmatch(r"[0-9]{1,6}", raw_limit) or not 0 < int(raw_limit) <= IDLE_STRICT_MS:
            return {**result, "status": "GUARD_AGE_LIMIT_UNVERIFIED"}
        max_age = min(max_age, int(raw_limit))
        positions = guard.get("activeManagedPositions")
        count = guard.get("activeManagedPositionCount")
        if (idle_held_policy and path.parent == SHARED_MARGIN_DIR and period == 60_000
                and int(raw_limit) == IDLE_STRICT_MS and isinstance(positions, list)
                and type(count) is int and count == len(positions) and count > 0):
            held_max_age = IDLE_HELD_MS
        if (idle_flat_max_age_ms == IDLE_FLAT_MS and path.parent == SHARED_MARGIN_DIR
                and period == 300_000 and int(raw_limit) == IDLE_STRICT_MS
                and guard.get("activeManagedPositions") == []
                and all(type(guard.get(k)) in (int, float) and guard[k] == 0 for k in (
                    "activeManagedPositionCount", "totalPositionInitialMarginUsd", "totalOpenOrderInitialMarginUsd"))):
            conditional_max_age = IDLE_FLAT_MS
    evidence = {**result, "checkedAt": checked, "ageMs": now - checked, "maximumAgeMs": max_age}
    if conditional_max_age is not None:
        evidence["flatAccountMaximumAgeMs"] = conditional_max_age
    if held_max_age is not None:
        evidence["heldAccountConditionalMaximumAgeMs"] = held_max_age
    if now - checked > (conditional_max_age or held_max_age or max_age):
        return {**evidence, "status": "GUARD_STALE"}
    if not result["preorderCheckEnabled"]:
        return {**evidence, "status": "GUARD_PREORDER_CHECK_DISABLED"}
    if guard.get("stage") != "HEALTHY" or guard["ordersAllowed"] is not True:
        return {**evidence, "status": "GUARD_RESTRICTS_ENTRY"}
    if held_max_age is not None and now - checked > max_age:
        # Only the native runner can evaluate same-tick entry evidence.
        return {**evidence, "status": "GUARD_DELAYED_NATIVE_CHECKS_REQUIRED"}
    if conditional_max_age is not None and now - checked > max_age:
        # Observation has no same-tick independent account proof. Report
        # the conditional interval without assigning live entry eligibility.
        return {**evidence, "status": "GUARD_CONDITIONAL_FRESHNESS"}
    return {**evidence, "status": "CURRENT"}


def observe_runner(scope, pin, now):
    prefix, tick_name, maximum_age = RUNNERS[scope]
    registry_sha = pin["sha"]
    if scope == HYPE:
        pin = hype_pin(pin)
    sha, unit, release = pinned_unit(pin, prefix)
    process, group, reason = observe_process(unit, prefix, release)
    row = {**process, "sourceSha": sha, "registrySha": registry_sha, "serviceUnit": unit}
    if reason:
        return {**row, "status": reason, "processStatus": reason, "tickCompletedAt": None,
                "runnerReportsNewOrdersAllowed": None, "preorderMargin": {"status": "PROCESS_UNAVAILABLE"}}
    row["processStatus"] = "CURRENT"
    row["preorderMargin"] = inspect_safely(
        lambda: observe_preorder_margin(
            scope, read_margin_environment(process["mainPid"]), now,
            **(reviewed_idle_margin_policy(release) if scope == IDLE_SCOPE else {}),
        )
    )
    if scope == "V12_V4":
        row["entryMarginSnapshot"] = inspect_safely(
            lambda: observe_preorder_margin(scope, {}, now, v4_entry_snapshot=True)
        )
    try:
        tick = json.loads((HEALTH / "ticks" / f"{tick_name}.json").read_bytes())
    except FileNotFoundError:
        return {**row, "status": "TICK_MISSING", "tickCompletedAt": None, "runnerReportsNewOrdersAllowed": None}
    # systemd queries can span a tick boundary. Validate against the wall
    # clock immediately after the read, without granting future skew.
    tick_read_at = time.time_ns() // 1_000_000
    status = tick_freshness(tick, sha, unit, tick_read_at, maximum_age * 1000, lambda pid: in_unit(pid, group))
    completed = tick.get("tickCompletedAt")
    order_report = tick.get("newOrdersAllowed")
    decision = tick.get("status")
    if scope == IDLE_SCOPE and status == "CURRENT":
        # These paths end before an entry is selected. Conditional freshness
        # still requires complete, independent flat-account evidence below.
        if decision == "no-change" and tick.get("reason") in (
            "IDLE_NO_GENERIC_CANDIDATE", "IDLE_GENERIC_CANDIDATE_NOT_SELECTED_ROUTE",
            "IDLE_R26_POLICY_FILTERED", "IDLE_PER_SYMBOL_COOLDOWN_ACTIVE",
        ):
            row["idleEntryGuardDecision"] = "NOT_EXERCISED_NO_CANDIDATE"
        elif tick.get("reason") == "IDLE_ENTRY_BLOCKED:MARGIN_GUARD_NOT_HEALTHY":
            row["idleEntryGuardDecision"] = "MARGIN_GUARD_REJECTED"
    return {
        **row, "status": status, "tickObservedAt": tick_read_at,
        "tickCompletedAt": completed if type(completed) is int else None,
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


def read_shared_evidence(name):
    # Read only the private, atomically replaced files from the shared writer.
    parent = SHARED.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or (parent.st_uid, parent.st_gid) != (1000, 1000)
            or parent.st_mode & 0o007):
        raise ValueError("SHARED_DIRECTORY_UNTRUSTED")
    limit = 2 * 1024 * 1024
    fd = os.open(SHARED / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or (meta.st_uid, meta.st_gid) != (1000, 1000)
                or stat.S_IMODE(meta.st_mode) != 0o600 or meta.st_nlink != 1 or not 0 < meta.st_size <= limit):
            raise ValueError("SHARED_EVIDENCE_UNTRUSTED")
        raw = stream.read(limit + 1)
        if len(raw) != meta.st_size:
            raise ValueError("SHARED_EVIDENCE_CHANGED")
        return json.loads(raw)


def idle_observed_flat(row, guards, now):
    def recent(at, limit):
        return type(at) is int and 0 < at <= now and now - at <= limit

    risk = guards["SHARED_CRYPTO_RISK"]
    if (row["status"] != "CURRENT" or row.get("idleEntryGuardDecision") != "NOT_EXERCISED_NO_CANDIDATE"
            or not recent(row["tickCompletedAt"], IDLE_STRICT_MS)
            or risk["status"] != "CURRENT" or guards["MARGIN_GUARD"]["status"] != "CURRENT"):
        return False
    # The pinned risk writer projects the account-wide signed position read.
    # This is observational only. The Runner still needs its own same-tick proof.
    venue = read_shared_evidence("resident-stop-observation.json")
    if (venue["schema"] != "resident-stop-observation/v1" or venue["ok"] is not True
            or venue["readOnly"] is not True or venue["runtimeSha"] != risk["sourceSha"]
            or venue["ownerShaByStrategy"]["IDLE"] != row["sourceSha"]
            or not recent(venue["checkedAt"], IDLE_STRICT_MS)
            or venue["positions"] != [] or venue["orphanStops"] != []
            or any(type(venue[k]) is not int or venue[k] != 0
                   for k in ("ordersSent", "cancelsSent", "unprotectedCount"))):
        return False
    pending = read_shared_evidence("pending-exposure.json")
    return (pending["schema"] == "disdex-pending-exposure/v1" and pending["accountScope"] == "ASTER_FUTURES"
            and recent(pending["updatedAt"], IDLE_FLAT_MS) and isinstance(pending["entries"], list)
            and all(entry["status"] == "RELEASED" for entry in pending["entries"]))


def verify_idle_margin(row, guards, now):
    margin = row.get("preorderMargin", {})
    if margin.get("status") != "GUARD_CONDITIONAL_FRESHNESS":
        return
    try:
        verified = idle_observed_flat(row, guards, now)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        verified = False
    if verified:
        margin["flatObservationVerified"] = True
    else:
        margin.pop("flatAccountMaximumAgeMs", None)
        margin["status"] = "GUARD_STALE"


def margin_alert(row):
    snapshot = row.get("preorderMargin", {}).get("status")
    idle_decision = row.get("idleEntryGuardDecision")
    if row.get("status") == "CURRENT":
        if idle_decision == "MARGIN_GUARD_REJECTED":
            return True
        if (snapshot == "GUARD_CONDITIONAL_FRESHNESS" and idle_decision == "NOT_EXERCISED_NO_CANDIDATE"
                and row["preorderMargin"].get("flatObservationVerified") is True):
            return False
    return snapshot not in (None, "CURRENT")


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
    # Independent flat evidence must also be current at the time of review.
    verify_idle_margin(runners[IDLE_SCOPE], guards, time.time_ns() // 1_000_000)
    return {
        "schema": "disdex-mixed-runner-observation/v1",
        "observedAt": now, "readOnly": True,
        "globalHold": {"active": hold.get("active"), "scope": hold.get("scope"),
                       "sha256": hashlib.sha256(hold_bytes).hexdigest()},
        "runners": runners, "guards": guards,
        "alertCount": sum(row["status"] != "CURRENT" for row in (*runners.values(), *guards.values())),
        "preorderMarginAlertCount": sum(margin_alert(row) for row in runners.values()),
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
