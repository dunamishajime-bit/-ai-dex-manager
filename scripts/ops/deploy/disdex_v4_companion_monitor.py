"""Move only the stopped V4 instance to an approved no-order release."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import signal
import stat
import sys
import time

import disdex_runner_scoped_order_enable as orders
import disdex_stable4_dd30_monitor_cutover as cutover
from disdex_v4_companion_dd import (
    OWNER_KEY, ROOT, TRANSACTIONS, digest, read_current_hold_digest, read_trusted,
    require, validate_plan, verify,
)

RUNNER = "V12_V4"
SYSTEMD = "/usr/bin/systemctl"
SYSTEMD_ROOT = Path("/etc/systemd/system")
PLAN_SCHEMA = "disdex-v4-companion-monitor/v1"


def unit(sha):
    return f"disdex-v12-v4@{sha}.service"


def repin(pins, plan, old, target):
    previous = pins["runners"][RUNNER]
    require(old != target and plan.get("ordersEnabled") is False and plan["runners"][RUNNER] == old
            and previous.get("sha") == old and previous.get("serviceUnit") == unit(old)
            and previous.get("releaseRoot") == str(cutover.BASE / old), "V4_MONITOR_CURRENT_LINEAGE_MISMATCH")
    replacement = {**previous, "sha": target, "serviceUnit": unit(target),
                   "releaseRoot": str(cutover.BASE / target), "monitorOnly": True}
    return ({**pins, "runners": {**pins["runners"], RUNNER: replacement}},
            {**plan, "runners": {**plan["runners"], RUNNER: target}})


def completed_tick(tick, target, started, previous, now):
    begin, end = tick.get("tickStartedAt"), tick.get("tickCompletedAt")
    if (tick.get("runtimeSha") != target or not all(type(stamp) is int for stamp in (begin, end))
            or not started <= begin <= end <= now or begin <= previous):
        return None
    require(tick.get("serviceUnit") == unit(target) and tick.get("newOrdersAllowed") is False,
            "V4_MONITOR_TICK_AUTHORITY_MISMATCH")
    return end


def mask_old(mask, old_unit):
    require(mask.name == old_unit, "V4_MONITOR_MASK_PATH_MISMATCH")
    mask.symlink_to("/dev/null")


def validate_launch(effective, dropin):
    launches = [line.removeprefix("ExecStart=") for line in dropin.splitlines()
                if line.startswith("ExecStart=") and line != "ExecStart="]
    fields = re.findall(r"argv\[\]=(.*?) ; ignore_errors=", effective)
    require(len(launches) == 1 and len(fields) == 1
            and fields[0] in (launches[0], " ".join(shlex.split(launches[0]))),
            "V4_MONITOR_EFFECTIVE_LAUNCH_MISMATCH")


def quiescent(name):
    require(cutover.unit_state(name)[0] in ("inactive", "failed")
            and cutover.unit_property(name, "MainPID") == "0", "V4_MONITOR_INSTANCE_NOT_STOPPED")


def assert_exclusive(expected):
    instances = cutover.run(SYSTEMD, "list-units", "--all", "--plain", "--no-legend", "--no-pager",
                            "disdex-v12-v4@*.service", timeout=30)
    active = set()
    for line in instances.splitlines():
        fields = line.split()
        if fields and fields[0].startswith("disdex-v12-v4@") and fields[2] not in ("inactive", "failed"):
            active.add(fields[0])
    require(active == ({expected} if expected else set()), "V4_MONITOR_COMPETING_INSTANCE")


def assert_no_permit(target):
    locations = orders._permit_locations(RUNNER, target)
    for key in ("env", "permit", "dropin"):
        path = locations[key]
        require(not path.exists() and not path.is_symlink(), "V4_MONITOR_CANDIDATE_ORDER_ARTIFACT")


def poll_ticks(target, started, pid, restarts):
    name = unit(target)
    path = cutover.evidence_paths(target)[RUNNER]
    previous = count = 0
    deadline = time.monotonic() + 360
    while count < 3 and time.monotonic() < deadline:
        require(cutover.unit_state(name) == ("active", "running")
                and cutover.unit_property(name, "MainPID") == pid
                and cutover.unit_property(name, "NRestarts") == restarts, "V4_MONITOR_PROCESS_CHANGED")
        if path.exists():
            tick = json.loads(read_trusted(path, 65_536, owners=(0, 1000)))
            completed = completed_tick(tick, target, started, previous, int(time.time() * 1000))
            if completed is not None:
                cutover.validate_evidence(path, target, RUNNER)
                previous = completed
                count += 1
        if count < 3:
            time.sleep(5)
    require(count == 3, "V4_MONITOR_THREE_CYCLES_TIMEOUT")


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def execute(plan_raw, bundle_raw, target, control, token):
    hold = validate_plan(plan_raw, target)
    plan = json.loads(plan_raw)
    preparation = plan.get("monitorPreparation") or {}
    old = preparation.get("previousV4Sha", "")
    required_sources = {"scripts/v12-v4-production-runner.ts", "scripts/disdex-aster-readonly-account-diagnostic.ts",
                        "scripts/ops/root/disdex-v4-rate-budget-broker.ts"}
    source_hashes = preparation.get("sourceSha256") or {}
    require(preparation.get("schema") == PLAN_SCHEMA and re.fullmatch(r"[a-f0-9]{40}", old)
            and old != target and set(source_hashes) == required_sources, "V4_MONITOR_PLAN_INVALID")
    require(digest(bundle_raw) == plan["scopedHold"]["bundlePlanSha256"], "V4_MONITOR_BUNDLE_DIGEST_MISMATCH")
    verify(token, OWNER_KEY, cutover.REPO, control, "FULL_PROJECT", cutover.OPERATOR, digest(plan_raw),
           nonce_dir=ROOT / "nonces", orders_enabled=False)
    require(read_current_hold_digest() == hold, "V4_MONITOR_HOLD_CHANGED")
    release = cutover.BASE / target
    require(release.resolve() == release and release.stat().st_uid == 0
            and not release.stat().st_mode & 0o222
            and read_trusted(release / ".disdex-release-sha", 128).strip() == target.encode(),
            "V4_MONITOR_RELEASE_NOT_IMMUTABLE")
    for relative, expected in source_hashes.items():
        source = release / relative
        require(source.resolve() == source and not source.stat().st_mode & 0o222
                and digest(read_trusted(source, 2_000_000).replace(b"\r\n", b"\n")) == expected,
                "V4_MONITOR_SOURCE_DIGEST_MISMATCH")
    cutover.verify_adopted_gross_source(release)
    pins_raw = read_trusted(cutover.PINS, 131_072)
    plan_before = read_trusted(cutover.CURRENT_PLAN, 131_072)
    pins = json.loads(pins_raw)
    next_pins, next_plan = repin(pins, json.loads(plan_before), old, target)
    bundle = json.loads(bundle_raw)
    members = bundle["runners"]
    require(len(members) == 6 and {row["runner"] for row in members} == set(cutover.RUNNER_IDS) - {"HYPE_TREND_LONG"}
            and all(row["sourceSha"] == (target if row["runner"] == RUNNER else pins["runners"][row["runner"]]["sha"])
                    for row in members), "V4_MONITOR_BUNDLE_PEER_MISMATCH")
    margin_unit = pins["runners"]["MARGIN_GUARD"]["serviceUnit"]
    require(re.fullmatch(r"disdex-v12-v52-margin-guard@[a-f0-9]{40}\.service", margin_unit),
            "V4_MONITOR_MARGIN_PIN_INVALID")
    cutover.assert_single_shared_risk_writer(pins_raw)
    cutover.validate_shared_files(margin_unit)
    orders._validate_live_dd_observer(target, "V4")
    old_unit, new_unit = unit(old), unit(target)
    broker = f"disdex-v4-rate-budget-broker@{target}.service"
    for name in (old_unit, new_unit, broker):
        quiescent(name)
        require(cutover.unit_property(name, "UnitFileState") == "disabled", "V4_MONITOR_UNIT_STATE_UNEXPECTED")
    assert_exclusive(None)
    assert_no_permit(target)
    stamp, inventory = cutover.signed_get()
    dropin = cutover.dropin_path(new_unit)
    require(dropin.parent.resolve() == dropin.parent and not dropin.exists() and not dropin.is_symlink(),
            "V4_MONITOR_DROPIN_ALREADY_EXISTS")
    snapshot = cutover.snapshot_paths([cutover.PINS, cutover.CURRENT_PLAN, cutover.PENDING_PROOF, dropin])
    require(snapshot[cutover.PINS][1] == pins_raw and snapshot[cutover.CURRENT_PLAN][1] == plan_before,
            "V4_MONITOR_ROOT_STATE_CHANGED")
    require(read_current_hold_digest() == hold, "V4_MONITOR_HOLD_CHANGED")
    switch_monitor(target, old, hold, margin_unit, stamp, inventory, next_pins, next_plan, snapshot)
    return {"status": "V4_COMPANION_MONITOR_ACTIVE", "sourceSha": target, "previousV4Sha": old,
            "monitorCycles": 3, "ordersEnabled": False, "ordersSent": 0, "cancelsSent": 0,
            "positionChangesSent": 0}


def switch_monitor(target, old, hold, margin_unit, stamp, inventory, next_pins, next_plan, snapshot):
    old_unit, new_unit = unit(old), unit(target)
    broker = f"disdex-v4-rate-budget-broker@{target}.service"
    mask = SYSTEMD_ROOT / old_unit
    dropin = cutover.dropin_path(new_unit)
    release = cutover.BASE / target
    pins_raw = snapshot[cutover.PINS][1]
    mask_old(mask, old_unit)
    try:
        launch = cutover.dropin_text(RUNNER, target, new_unit)
        cutover.write_atomic(dropin, launch.encode(), (0, 0, 0o644))
        cutover.run(SYSTEMD, "daemon-reload", timeout=30)
        require(cutover.unit_property(old_unit, "LoadState") == "masked", "V4_MONITOR_OLD_MASK_NOT_EFFECTIVE")
        quiescent(old_unit)
        cutover.validate_target_unit(new_unit, target, RUNNER)
        cutover.verify_environment(new_unit, RUNNER)
        validate_launch(cutover.unit_property(new_unit, "ExecStart"), launch)
        require(cutover.unit_property(new_unit, "WorkingDirectory") == str(release),
                "V4_MONITOR_WORKDIR_MISMATCH")
        assert_exclusive(None)
        cutover.refresh_v4_pending_proof(target)
        cutover.write_atomic(cutover.CURRENT_PLAN, encode(next_plan), snapshot[cutover.CURRENT_PLAN][2])
        started = int(time.time() * 1000)
        restarts = cutover.unit_property(new_unit, "NRestarts")
        cutover.run(SYSTEMD, "start", new_unit, timeout=60)
        pid = cutover.unit_property(new_unit, "MainPID")
        require(pid.isdecimal() and int(pid) > 1 and Path(f"/proc/{pid}/cwd").resolve() == release,
                "V4_MONITOR_RUNTIME_MISMATCH")
        cutover.verify_running_gross_env(new_unit, RUNNER)
        poll_ticks(target, started, pid, restarts)
        latest_stamp, latest_inventory = cutover.signed_get()
        require(latest_stamp != stamp and latest_inventory == inventory, "V4_MONITOR_VENUE_STATE_CHANGED")
        cutover.validate_shared_files(margin_unit)
        cutover.assert_single_shared_risk_writer(pins_raw)
        orders._validate_live_dd_observer(target, "V4")
        assert_exclusive(new_unit)
        assert_no_permit(target)
        require(read_current_hold_digest() == hold, "V4_MONITOR_HOLD_CHANGED")
        require(read_trusted(cutover.PINS, 131_072) == pins_raw
                and read_trusted(cutover.CURRENT_PLAN, 131_072) == encode(next_plan),
                "V4_MONITOR_ROOT_STATE_CHANGED")
        cutover.write_atomic(cutover.PINS, encode(next_pins), snapshot[cutover.PINS][2])
    except BaseException:
        cutover.stop_unit(new_unit)
        cutover.stop_unit(broker)
        cutover.restore_paths(snapshot)
        require(mask.is_symlink() and os.readlink(mask) == "/dev/null", "V4_MONITOR_ROLLBACK_MASK_CHANGED")
        mask.unlink()
        cutover.run(SYSTEMD, "daemon-reload", timeout=30)
        quiescent(old_unit)
        raise


def interrupted(_signal, _frame):
    raise RuntimeError("V4_MONITOR_TRANSACTION_INTERRUPTED")


if __name__ == "__main__":
    import fcntl

    try:
        packet_id, target, control = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}", packet_id)
                and all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (target, control)),
                "V4_MONITOR_ROOT_REQUIRED")
        packet = TRANSACTIONS / packet_id
        meta = packet.lstat()
        require(packet.resolve() == packet and stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0
                and stat.S_IMODE(meta.st_mode) == 0o700, "V4_MONITOR_STAGE_UNTRUSTED")
        read_trusted(OWNER_KEY, 16_384)
        raw = read_trusted(packet / "plan.json", 262_144)
        bundle = read_trusted(packet / "bundle-plan.json", 262_144)
        token = sys.stdin.buffer.read(16_385).decode("ascii")
        require(0 < len(token) <= 16_384, "V4_MONITOR_TOKEN_INVALID")
        for name in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(name, interrupted)
        fd = os.open(ROOT / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(execute(raw, bundle, target, control, token), sort_keys=True))
        finally:
            os.close(fd)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,100}", reason) else "V4_MONITOR_TRANSACTION_BLOCKED")
