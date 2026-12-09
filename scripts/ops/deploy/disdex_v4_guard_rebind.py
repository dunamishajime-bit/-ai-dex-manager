"""Rebind only V4's executable pre-order Guard to the existing canonical writer."""
from copy import deepcopy
import json
import os
from pathlib import Path
import stat
import time

import disdex_v4_scoped_renewal as live

gate = live.gate
BOOT = live.BOOT_PATH
GUARD = Path("/var/lib/disdex/shared/margin-risk/guard-live.json")
LEGACY = Path("/home/deploy/ai-dex-manager-v96-paper/.runtime-state/disdex-v13d-v11eq-v96/margin-risk/guard-live.json")
DROPIN = Path("/etc/systemd/system") / (live.UNIT + ".d") / "zzzzzzzzzz-runner-scoped-order-enable.conf"
ASSIGNMENTS = {
    "DISDEX_V96_V52_MARGIN_GUARD_STATE_DIR": str(GUARD.parent),
    "DISDEX_V96_V52_MARGIN_GUARD_STATE_FILE": str(GUARD),
}


def render(raw):
    lines = raw.decode("utf-8").splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.startswith("ExecStart=") and line.strip() != "ExecStart="]
    gate.require(len(starts) == 1, "V4_GUARD_LAUNCH_AMBIGUOUS")
    i = starts[0]
    line = lines[i]
    gate.require(line.startswith("ExecStart=/bin/sh -ec 'export ") and line.count("; exec ") == 1
                 and str(live.RELEASE) in line and "scripts/v12-v4-production-runner.ts --daemon" in line
                 and not any(key + "=" in line for key in ASSIGNMENTS), "V4_GUARD_LAUNCH_CHANGED")
    exports = " ".join(f"{key}={value}" for key, value in ASSIGNMENTS.items())
    lines[i] = line.replace("; exec ", f" {exports}; exec ", 1)
    lines.append(f"ReadWritePaths={GUARD.parent}\n")
    return "".join(lines).encode("utf-8")


def update_boot(plan, before, after):
    changed = deepcopy(plan)
    rows = [r for r in changed["runners"] if r["scope"] == live.SCOPE]
    gate.require(len(rows) == 1 and rows[0]["sha"] == live.SOURCE and rows[0]["unit"] == live.UNIT,
                 "V4_GUARD_BOOT_IDENTITY_CHANGED")
    name = str(DROPIN)
    paths = [a for row in changed["runners"] for a in row["artifacts"] if a[0] == name]
    gate.require(paths == [[name, before]] and paths[0] in rows[0]["artifacts"], "V4_GUARD_BOOT_ARTIFACT_CHANGED")
    paths[0][1] = after
    return changed


def read_guard(path, *, canonical):
    parent = path.parent.lstat()
    gate.require((parent.st_uid, parent.st_gid, stat.S_IMODE(parent.st_mode)) == (1000, 1000, 0o700)
                 and stat.S_ISDIR(parent.st_mode), "V4_GUARD_STATE_DIRECTORY_UNTRUSTED")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        meta = os.fstat(file.fileno())
        gate.require((meta.st_uid, meta.st_gid, stat.S_IMODE(meta.st_mode)) == (1000, 1000, 0o660)
                     and stat.S_ISREG(meta.st_mode) and 0 < meta.st_size <= 65536, "V4_GUARD_STATE_UNTRUSTED")
        raw = file.read(65537)
    if canonical:
        data = json.loads(raw)
        age = gate._now_ms() - data["checkedAt"]
        gate.require(data.get("schemaVersion") == 1 and data.get("strategyId") == "DISDEX_V96_V52_SHARED_MARGIN_GUARD"
                     and data.get("mode") == "live" and data.get("stage") == "HEALTHY" and data.get("ordersAllowed") is True
                     and 0 <= age <= 360000, "V4_GUARD_CANONICAL_STATE_NOT_HEALTHY")
    return raw


def verify_environment(pid, expected):
    seen = {}
    for assignment in (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0"):
        key, sep, value = assignment.partition(b"=")
        if sep and key.decode("ascii", errors="ignore") in expected:
            name = key.decode("ascii")
            gate.require(name not in seen, "V4_GUARD_ENV_DUPLICATE")
            seen[name] = value.decode("utf-8")
    gate.require(seen == expected, "V4_GUARD_RUNTIME_PATH_MISMATCH")


def snapshot(plan):
    files, boot_plan, states, permit, marker, lease, until = live.snapshot()
    old_dropin = live.root_document(DROPIN, 0o444)
    gate.require(gate.sha256(files[BOOT][1]) == plan["bootSha256"] and
                 gate.sha256(old_dropin[1]) == plan["unitFileSha256"], "V4_GUARD_PREDECESSOR_CHANGED")
    now = gate._now_ms()
    gate.require(min(permit["expiresAt"], marker["expiresAt"], lease["expiresAt"] * 1000, until)
                 > now + 600000, "V4_GUARD_PERMIT_OR_LEASE_WINDOW_TOO_SHORT")
    read_guard(GUARD, canonical=True)
    legacy = read_guard(LEGACY, canonical=False)
    gate.require(gate.sha256(legacy) == plan["legacyGuardSha256"], "V4_GUARD_LEGACY_CONTENT_CHANGED")
    verify_environment(int(states[live.SCOPE]["MainPID"]), {
        "DISDEX_V96_V52_MARGIN_GUARD_STATE_DIR": str(LEGACY.parent),
        "DISDEX_V96_V52_MARGIN_GUARD_STATE_FILE": str(LEGACY),
    })
    return {**files, DROPIN: old_dropin}, boot_plan, states


def identical_peers(before, after):
    gate.require(before.keys() == after.keys() and all(state == after[scope] for scope, state in before.items()
                 if scope != live.SCOPE), "V4_GUARD_OTHER_RUNNER_CHANGED")


def verify_configuration(boot_plan, peers, expected, *, old_pid=None):
    live.boot.verify_shared(boot_plan)
    states = live.boot.verify_units(boot_plan)
    identical_peers(peers, states)
    v4 = states[live.SCOPE]
    pid = int(v4["MainPID"])
    gate.require(live.active(v4) and pid != old_pid and v4["WorkingDirectory"] == str(live.RELEASE)
                 and live.quiescent(live.OLD_UNIT), "V4_GUARD_PROCESS_NOT_REPLACED_EXCLUSIVELY")
    verify_environment(pid, expected)
    live.verify_runtime_permit()
    live.verify_running_gross_env(live.UNIT, live.SCOPE)
    return v4


def execute(plan, run, sign):
    with live.renewal_lease(run) as account:
        files, before, states = snapshot(plan)
        local = live.flat_local_state()
        initial = gate._safe_flat_get(live.RELEASE)
        account.assert_held()
        sign()
        gate.require(0 <= gate._now_ms() - initial["observedAt"] <= 120000
                     and live.flat_local_state() == local and live.boot.verify_units(before) == states,
                     "V4_GUARD_SIGNED_BASELINE_CHANGED")
        next_unit = render(files[DROPIN][1])
        next_plan = update_boot(before, files[DROPIN][0]["sha256"], gate.sha256(next_unit))
        changes = {DROPIN: next_unit, BOOT: gate.canonical(next_plan)}
        live.save_recovery(run, files, changes)
        started = False
        try:
            account.assert_held()
            started = True
            gate.systemctl("stop", live.UNIT)
            gate.require(live.quiescent(live.UNIT) and live.quiescent(live.OLD_UNIT), "V4_GUARD_STOP_NOT_VERIFIED")
            for path, content in changes.items():
                live.replace_verified(path, files[path], content)
            gate.systemctl("daemon-reload")
            gate.systemctl("start", live.UNIT)
            v4 = verify_configuration(next_plan, states, ASSIGNMENTS, old_pid=int(states[live.SCOPE]["MainPID"]))
            account.assert_held()
            read_guard(GUARD, canonical=True)
            gate.require(gate.sha256(read_guard(LEGACY, canonical=False)) == plan["legacyGuardSha256"]
                         and all(live.read_known_file(path, 0) == file for path, file in files.items() if path not in changes),
                         "V4_GUARD_PRESERVED_STATE_CHANGED")
            final = gate._safe_flat_get(live.RELEASE)
            account.assert_held()
        except BaseException:
            if started:
                try:
                    account.assert_held()
                    gate.systemctl("stop", live.UNIT)
                    gate.require(live.quiescent(live.UNIT), "V4_GUARD_ROLLBACK_NOT_QUIESCENT")
                    live.rollback(files, changes)
                    gate.systemctl("daemon-reload")
                    gate.systemctl("start", live.UNIT)
                    verify_configuration(before, states, {
                        "DISDEX_V96_V52_MARGIN_GUARD_STATE_DIR": str(LEGACY.parent),
                        "DISDEX_V96_V52_MARGIN_GUARD_STATE_FILE": str(LEGACY),
                    })
                except BaseException as error:
                    raise live.RenewalUnsettled("V4_GUARD_ROLLBACK_REQUIRES_RECONCILIATION") from error
            raise
    # Read actual completed ticks after releasing the account lease. Do not
    # dispatch a candidate or change any order state to prove the connection.
    pid = int(v4["MainPID"])
    row = next(r for r in next_plan["runners"] if r["scope"] == live.SCOPE)
    floor = live.boot.process_start_floor(v4, 0)
    cycles = []
    deadline = time.monotonic() + 420
    while len(cycles) < 3 and time.monotonic() < deadline:
        if live.stable_identity(live.boot.run_state(live.UNIT)) != live.stable_identity(v4):
            break
        tick = live.boot.tick_at(row, pid, floor)
        if tick and (not cycles or tick > cycles[-1]):
            cycles.append(tick)
        if len(cycles) < 3:
            time.sleep(4)
    live.emit("V4_GUARD_REBIND_APPLIED", sourceSha=live.SOURCE, operation="rebind-guard", ordersEnabled=False,
              pid=pid, cycles=cycles, holdSha256=live.HOLD, signedFlatBefore=initial, signedFlat=final,
              bootSha256=gate.sha256(changes[BOOT]), guardPath=str(GUARD), **live.COUNTERS)
