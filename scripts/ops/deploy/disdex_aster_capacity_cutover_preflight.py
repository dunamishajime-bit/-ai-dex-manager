"""Read-only Root assessment of the ASTER production cutover inputs."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile

import disdex_stable4_pinned_boot_restore as boot


CACHE_DIR = "/var/lib/disdex/shared/aster-confirmed-klines-v1"
RESERVATION_SWITCH = Path("/etc/disdex/aster-reserve-safety-capacity")
RUNNER_GROUPS = {
    "v4": {"V12_V4"},
    "peers": {"V52", "PENGU_V8", "QUALITY102_CAUSAL_V1", "FET_BRK48_RESIDUAL", "IDLE_PRIORITY_SHORT"},
    "hype": {"HYPE_TREND_LONG"},
}
EXPECTED_CONFIG = {
    "sharedClosedBars": True,
    "v4SignedAccountMaxAgeMs": 180_000,
    "reserveSafetyCapacity": False,
    "sharedClosedBarsDir": CACHE_DIR,
}
HISTORY_TIMER_UNIT = "aster-trade-history-git-sync.timer"
HISTORY_TIMER_PATH = "/etc/systemd/system/" + HISTORY_TIMER_UNIT
HISTORY_INTERVAL_PATH = HISTORY_TIMER_PATH + ".d/~~~~hp-data-link-interval.conf"
HISTORY_PHASE_PATH = HISTORY_TIMER_PATH + ".d/~~~~zz-aster-background-phase.conf"
HISTORY_PHASE_CONTENT = (
    "[Timer]\nOnBootSec=\nOnUnitActiveSec=\nOnCalendar=\nOnCalendar=*-*-* *:03/5:17 UTC\n"
    "AccuracySec=1s\nRandomizedDelaySec=10s\nPersistent=false\n"
)
HYPE = "HYPE_TREND_LONG"
require = boot.require


def read_current(plan):
    path = boot.INSTALL / "plan.json"
    current = boot.load_plan(path)
    require(boot.digest(path) == plan.get("previousBootPlanSha256"), "CAPACITY_BOOT_PLAN_CHANGED")
    return current


def validate(plan, current):
    require(plan.get("schema") == "disdex-aster-capacity-cutover-inputs/v1", "CAPACITY_PLAN_SCHEMA")
    require(plan.get("config") == EXPECTED_CONFIG, "CAPACITY_POLICY_CHANGED")
    require(plan.get("globalHoldSha256") == current["holdSha256"], "CAPACITY_HOLD_CHANGED")
    releases = plan.get("releases")
    require(isinstance(releases, dict) and releases.keys() == RUNNER_GROUPS.keys(), "CAPACITY_RELEASE_GROUPS_INVALID")
    require(len({r["sha"] for r in releases.values()}) == len(RUNNER_GROUPS), "CAPACITY_RELEASE_SHAS_COLLIDE")
    active = {row["scope"]: row["sha"] for row in current["runners"]}
    for group, scopes in RUNNER_GROUPS.items():
        row = releases[group]
        require(set(row["scopes"]) == scopes and len(row["scopes"]) == len(scopes), "CAPACITY_RUNNER_SCOPE_CHANGED")
        require(all(active[scope] == row["previous"] for scope in scopes), "CAPACITY_LIVE_SHA_CHANGED:" + group)
        require(boot.SHA.fullmatch(row["sha"]) and boot.SHA.fullmatch(row["previous"])
                and row["sha"] != row["previous"], "CAPACITY_REVISION_INVALID:" + group)
        ci = row["ci"]
        require(isinstance(ci, str) and re.fullmatch(r"[0-9]{1,20}", ci),
                "CAPACITY_CANDIDATE_CI_INVALID:" + group)
        files = row["files"]
        require(isinstance(files, dict) and 0 < len(files) <= 80, "CAPACITY_MANIFEST_INVALID:" + group)
        for path, checksum in files.items():
            candidate = PurePosixPath(path)
            require(not candidate.is_absolute() and len(candidate.parts) > 1
                    and candidate.parts[0] in {"deploy", "lib", "scripts"}
                    and "\\" not in path and ".." not in candidate.parts and str(candidate) == path
                    and boot.DIGEST.fullmatch(checksum), "CAPACITY_SOURCE_PATH_INVALID")
    history = plan["historyTimer"]
    require(boot.SHA.fullmatch(history["sourceSha"])
            and current["tradingCurrent"] == (boot.RELEASES / history["sourceSha"]).as_posix(),
            "CAPACITY_HISTORY_PREDECESSOR_CHANGED")
    require(history["file"] == HISTORY_PHASE_PATH and history["content"] == HISTORY_PHASE_CONTENT
            and set(history["before"]) == {HISTORY_TIMER_PATH, HISTORY_INTERVAL_PATH}
            and all(boot.DIGEST.fullmatch(value) for value in history["before"].values()),
            "CAPACITY_HISTORY_DROPIN_INVALID")


def closed_cache_dropin(plan):
    require(plan.get("config") == EXPECTED_CONFIG, "CAPACITY_POLICY_CHANGED")
    return (
        "[Service]\n"
        'Environment="DISDEX_ASTER_SHARED_CLOSED_BARS=true"\n'
        f'Environment="DISDEX_ASTER_SHARED_CLOSED_BARS_DIR={CACHE_DIR}"\n'
    ).encode("ascii")


def stage_status(row):
    release = boot.RELEASES / row["sha"]
    if not release.exists() and not release.is_symlink():
        return "MISSING_RELEASE"
    require(release.is_dir() and release.resolve() == release and release.stat().st_uid == 0
            and not release.stat().st_mode & 0o222, "CAPACITY_RELEASE_NOT_IMMUTABLE")
    marker = release / ".disdex-release-sha"
    boot.trusted(marker)
    require(not marker.stat().st_mode & 0o222 and marker.read_text().strip() == row["sha"],
            "CAPACITY_RELEASE_MARKER_CHANGED")
    for relative, expected in row["files"].items():
        path = release / relative
        require(path.resolve() == path, "CAPACITY_SOURCE_PATH_UNTRUSTED")
        boot.trusted(path)
        require(not path.stat().st_mode & 0o222 and boot.digest(path) == expected,
                "CAPACITY_STAGED_SOURCE_CHANGED:" + relative)
    return "VERIFIED"


def verify_reservation_off():
    if not RESERVATION_SWITCH.exists() and not RESERVATION_SWITCH.is_symlink():
        return
    boot.trusted(RESERVATION_SWITCH)
    require(RESERVATION_SWITCH.stat().st_size <= 16
            and RESERVATION_SWITCH.read_bytes().strip() in {b"", b"disabled"}, "CAPACITY_RESERVATION_NOT_OFF")


def verify_current_history(history):
    paths = boot.sysctl("show", HISTORY_TIMER_UNIT, "-p", "FragmentPath", "-p", "DropInPaths", "--value").split()
    require(set(paths) == history["before"].keys() and len(paths) == len(history["before"]),
            "CAPACITY_HISTORY_TIMER_ARTIFACTS_CHANGED")
    for name, expected in history["before"].items():
        path = Path(name)
        boot.trusted(path)
        require(boot.digest(path) == expected, "CAPACITY_HISTORY_TIMER_DIGEST_CHANGED")
    directory = boot.sysctl("show", "aster-trade-history-git-sync.service", "-p", "WorkingDirectory", "--value")
    require(directory == (boot.RELEASES / history["sourceSha"]).as_posix(), "CAPACITY_HISTORY_PREDECESSOR_CHANGED")


def preflight(plan):
    current = read_current(plan)
    validate(plan, current)
    boot.verify_shared(current)
    states = boot.inspect_units(current)
    require(all(row["ActiveState"] == "active" and row["SubState"] == "running" and int(row["MainPID"]) > 0
                for row in states.values()), "CAPACITY_CURRENT_RUNNER_NOT_ACTIVE")
    # Only six predecessor permits back this private preparation. An expired
    # HYPE permit remains visible here and still fails the strict boot/commit gate.
    for scope, state in states.items():
        if scope != HYPE:
            require(state["OrderPermitCurrent"], "ORDER_AUTHORITY_NOT_CURRENT:" + scope)
    verify_reservation_off()
    verify_current_history(plan["historyTimer"])
    status = {name: stage_status(row) for name, row in plan["releases"].items()}
    venue = boot._safe_flat_get(boot.RELEASES / plan["releases"]["v4"]["previous"])
    boot.verify_shared(current)
    return {
        "status": "CAPACITY_READONLY_ASSESSMENT", "activationPerformed": False,
        "currentScopes": sorted(states), "stagedSource": status, "venueReadOnly": venue,
        "historyTimer": "EXISTING_SOURCE_AND_TIMER_VERIFIED",
        "nextReleasePermissions": "NOT_VERIFIED", "existingHypePermitCurrent": states[HYPE]["OrderPermitCurrent"],
        "globalHoldSha256": current["holdSha256"],
    }


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def rotate_boot_plan(raw, *, expected_previous, confirm_tick=None, verify_held_hype=None):
    """Commit a signed cutover's replacement boot plan under its deployment lock."""
    destination = boot.INSTALL / "plan.json"
    boot.trusted(destination)
    before = destination.read_bytes()
    require(boot.DIGEST.fullmatch(expected_previous) and
            (hashlib.sha256(before).hexdigest() == expected_previous or before == raw),
            "BOOT_PLAN_PREDECESSOR_CHANGED")

    # The already-installed boot program can read the replacement without a
    # code or systemd-unit update. Publish only after the runtime proof passes.
    fd, name = tempfile.mkstemp(prefix=".plan-", dir=boot.INSTALL)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o444)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        plan = boot.load_plan(temporary)
        boot.verify_shared(plan)
        if verify_held_hype is None:
            states = boot.verify_units(plan)
        else:
            states = boot.inspect_units(plan)
            for scope, runtime in states.items():
                if scope == HYPE and not runtime["OrderPermitCurrent"]:
                    verify_held_hype(plan, runtime)
                else:
                    require(runtime["OrderPermitCurrent"], "ORDER_AUTHORITY_NOT_CURRENT:" + scope)
        require(boot.sysctl("is-enabled", boot.BOOT_UNIT) == "enabled", "BOOT_RECOVERY_ENABLE_FAILED")
        for row in plan["runners"]:
            scope = row["scope"]
            runtime = states[scope]
            pid = int(runtime["MainPID"])
            require(runtime["ActiveState"] == "active" and runtime["SubState"] == "running" and pid > 0,
                    "BOOT_PLAN_RUNTIME_NOT_ACTIVE:" + scope)
            started = boot.process_start_floor(runtime, boot.now())
            tick = boot.tick_at(row, pid, started) if confirm_tick is None else confirm_tick(row, runtime, started)
            require(tick is not None, "BOOT_PLAN_RUNTIME_TICK_MISSING:" + scope)
        if before != raw:
            require(destination.read_bytes() == before, "BOOT_PLAN_PREDECESSOR_CHANGED")
            boot.verify_shared(plan)
            os.replace(temporary, destination)
            fsync_directory(boot.INSTALL)
    finally:
        temporary.unlink(missing_ok=True)
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    boot.trusted(args.plan)
    path = boot.OPS / "deployment-execution.lock"
    boot.trusted(path)
    with path.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(preflight(boot.read_obj(args.plan))), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        message = str(exc)
        reason = message if re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[A-Za-z0-9_./@-]+)?", message) else type(exc).__name__
        print(json.dumps({"status": "CAPACITY_READONLY_ASSESSMENT_BLOCKED", "reason": reason}), file=sys.stderr)
        sys.exit(1)
