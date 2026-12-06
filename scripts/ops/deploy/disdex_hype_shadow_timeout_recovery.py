"""Recover the pinned, order-disabled HYPE observer from a verified read timeout."""

import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

from disdex_h48_stop8_preactivation import (
    AUTHORITY, ZERO_MUTATIONS, assert_inactive, current_hold_digest, gate, hype_unit,
    require_no_permit, running_snapshot, shadow_unit, verify_hype_units,
)

STATE = Path("/var/lib/disdex/stable4-dd30-monitor") / gate.BUNDLE_SOURCE_SHA / "hype/runner.json"
BACKUPS = Path("/var/lib/disdex/unified-deploy/h48-shadow-recovery")
TIMEOUT = re.compile(r"HYPE_ZEC_RUNNER_FAIL_CLOSED:Aster request timeout after [0-9]{4,6}ms")


def assert_flat_shadow(state):
    gate.require(state.get("schema") == "disdex-hype-zec-long/v1" and state.get("mode") == "SHADOW"
                 and state.get("runtimeCommitSha") == gate.BUNDLE_SOURCE_SHA and state.get("positions", []) == []
                 and all(state.get(key) is None for key in ("position", "pending", "pendingOrder")),
                 "HYPE_SHADOW_RECOVERY_STATE_NOT_FLAT")


def recover_timeout_review(state):
    assert_flat_shadow(state)
    gate.require(TIMEOUT.fullmatch(str(state.get("manualReview") or ""))
                 and state.get("manualReviewReason") is None, "HYPE_SHADOW_RECOVERY_UNKNOWN_REVIEW")
    return {key: value for key, value in state.items() if key != "manualReview"}


def observed_tick(state, after, now):
    assert_flat_shadow(state)
    gate.require(state.get("manualReview") is None and state.get("manualReviewReason") is None,
                 "HYPE_SHADOW_RECOVERY_REVIEW_RECURRED")
    decision, stamp = state.get("lastDecisionTs"), state.get("updatedAt")
    reason = (state.get("lastDecision") or {}).get("reason")
    if (type(decision) is int and type(stamp) is int and after < decision <= stamp <= now
            and now - stamp <= 60_000 and isinstance(reason, str) and reason
            and not reason.startswith("HYPE_ZEC_RATE_BUDGET_DEFERRED")):
        return decision
    return None


def read_state():
    meta = STATE.lstat()
    gate.require(STATE.resolve() == STATE and stat.S_ISREG(meta.st_mode)
                 and meta.st_uid == meta.st_gid == 1000 and stat.S_IMODE(meta.st_mode) == 0o600,
                 "HYPE_SHADOW_RECOVERY_FILE_UNTRUSTED")
    return gate.read_json(STATE)[1]


def replace_state(expected, new):
    gate.require(read_state() == expected, "HYPE_SHADOW_RECOVERY_FILE_CHANGED")
    with tempfile.NamedTemporaryFile(dir=STATE.parent, prefix=".timeout-recovery-", delete=False) as file:
        staged = Path(file.name)
        try:
            os.fchown(file.fileno(), 1000, 1000)
            file.write(new)
            file.flush()
            os.fsync(file.fileno())
            os.replace(staged, STATE)
        finally:
            staged.unlink(missing_ok=True)
    gate.require(read_state() == new, "HYPE_SHADOW_RECOVERY_READBACK_INVALID")


def recover(source, plan, run):
    verify_hype_units(source, plan)
    old, _ = running_snapshot(shadow_unit(), gate.BUNDLE_SOURCE_SHA)
    env = (Path("/proc") / str(old) / "environ").read_bytes().split(bytes([0]))
    assignments = [line for line in env if line.startswith(b"DISDEX_HYPE_ZEC_STATE_PATH=")]
    gate.require(assignments == [b"DISDEX_HYPE_ZEC_STATE_PATH=" + os.fsencode(STATE)],
                 "HYPE_SHADOW_RECOVERY_STATE_PATH_MISMATCH")
    plan_path = AUTHORITY / (source + ".plan.json")
    gate.root_immutable(plan_path, mode=0o444)
    plan_bytes = plan_path.read_bytes()
    hold = current_hold_digest(source)
    gate.require(gate.sha256(plan_bytes) == plan and json.loads(plan_bytes).get("killSwitchSha256") == hold,
                 "HYPE_SHADOW_RECOVERY_PLAN_MISMATCH")
    gate._validate_shared_safety()
    original = read_state()
    revised = gate.canonical(recover_timeout_review(json.loads(original)))
    gate._validate_candidate_source(gate.BUNDLE_SOURCE_SHA)
    gate._safe_flat_get(gate.RELEASE_ROOT / gate.BUNDLE_SOURCE_SHA)
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(BACKUPS, mode=0o700)
    gate.install_exact(BACKUPS / (run + ".before.json"), original, mode=0o400)
    unit = shadow_unit()
    gate.systemctl("stop", unit)
    assert_inactive(unit)
    changed = False
    try:
        require_no_permit(source)
        gate.require(current_hold_digest(source) == hold, "HYPE_SHADOW_RECOVERY_HOLD_CHANGED")
        replace_state(original, revised)
        changed = True
        started = gate._now_ms()
        gate.systemctl("start", unit)
        process = running_snapshot(unit, gate.BUNDLE_SOURCE_SHA)
        cycles = []
        deadline = time.monotonic() + 90
        while len(cycles) < 3 and time.monotonic() < deadline:
            assert_inactive(hype_unit(source))
            require_no_permit(source)
            gate.require(current_hold_digest(source) == hold, "HYPE_SHADOW_RECOVERY_HOLD_CHANGED")
            gate.require(running_snapshot(unit, gate.BUNDLE_SOURCE_SHA) == process,
                         "HYPE_SHADOW_RECOVERY_PROCESS_CHANGED")
            tick = observed_tick(json.loads(read_state()), cycles[-1] if cycles else started, gate._now_ms())
            if tick is not None:
                cycles.append(tick)
            if len(cycles) < 3:
                time.sleep(2)
        gate.require(len(cycles) == 3, "HYPE_SHADOW_RECOVERY_OBSERVATIONS_TIMEOUT")
    except Exception:
        require_no_permit(source)
        gate.systemctl("stop", unit)
        assert_inactive(unit)
        if changed:
            last = read_state()
            gate.install_exact(BACKUPS / (run + ".rollback-before.json"), last, mode=0o400)
            replace_state(last, original)
        gate.systemctl("start", unit)
        raise
    return {"status": "HYPE_SHADOW_READ_TIMEOUT_RECOVERY_PASS", "sourceSha": source, "planSha256": plan,
            "shadowSha": gate.BUNDLE_SOURCE_SHA, "killSwitchSha256": hold, "completedCycleTimestamps": cycles,
            "ordersEnabled": False, "orderPermitIssued": False, **ZERO_MUTATIONS}


if __name__ == "__main__":
    import fcntl

    try:
        source, plan, run = sys.argv[1:]
        gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(source) and gate.SHA256_RE.fullmatch(plan)
                     and gate.RUN_ID_RE.fullmatch(run), "HYPE_SHADOW_RECOVERY_ROOT_REQUIRED")
        fd = os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(recover(source, plan, run), sort_keys=True))
        finally:
            os.close(fd)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,100}", reason) else "HYPE_SHADOW_RECOVERY_BLOCKED")
