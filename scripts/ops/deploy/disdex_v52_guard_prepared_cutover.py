"""Flat on-disk V52 evidence for an independently signed Runner replacement."""
import json
import math
from pathlib import Path
import re
import subprocess

import disdex_runner_scoped_order_enable as gate
from disdex_aster_capacity_recovery_files import read_known_file

SCOPE = "V52"
STATE = Path("/var/lib/disdex/v52-aster-only/runner-live.json")
STRATEGY = "DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96"


def require_legacy_writers_quiescent():
    listing = subprocess.check_output([
        "systemctl", "list-units", "--type=service", "--state=running,activating",
        "--no-pager", "--no-legend", "--plain",
    ], text=True, timeout=8)
    legacy = re.compile(r"^disdex-(?:v96-(?:crypto|runner|live)|crypto-v96|v13d-v11eq-v96)(?:[.@-]|$)")
    gate.require(not any(legacy.match(line.split()[0]) for line in listing.splitlines() if line.split()),
                 "V52_LEGACY_V96_WRITER_NOT_QUIESCENT")


def verify_recovered_capital(state, first_cycle_at, now):
    latch = state.get("v52StrategyDailyLossLatch")
    gate.require(isinstance(latch, dict) and latch.get("failClosed") is False
                 and latch.get("tripped") is False, "V52_STRATEGY_CAPITAL_STILL_HELD")
    checked = latch.get("lastCheckedAt")
    capital, limit = latch.get("strategyStartCapitalUsd"), latch.get("lossLimitUsd")
    gate.require(type(checked) is int and first_cycle_at - 15_000 <= checked <= now
                 and now - checked <= 30_000
                 and type(capital) in (int, float) and math.isfinite(capital) and capital > 0
                 and type(limit) in (int, float) and math.isclose(limit, capital * 0.035),
                 "V52_STRATEGY_CAPITAL_WARMUP_EVIDENCE_INVALID")


def read_flat_state(previous):
    meta, raw = read_known_file(STATE, 1000)
    gate.require(raw is not None and meta["uid"] == meta["gid"] == 1000 and meta["mode"] == 0o600,
                 "V52_GUARD_STATE_UNTRUSTED")
    value = json.loads(raw)
    gate.require(value.get("schemaVersion") == 3 and value.get("strategyId") == STRATEGY
                 and value.get("runtimeCommitSha") == previous and str(value.get("mode", "")).lower() == "live",
                 "V52_GUARD_STATE_IDENTITY_CHANGED")
    positions = value.get("positions")
    gate.require(isinstance(positions, dict) and not positions
                 and all(not value.get(key) for key in ("pending", "pendingOrder", "manualReview", "operatorReviewRequired")),
                 "V52_GUARD_STATE_NOT_FLAT")
    return value
