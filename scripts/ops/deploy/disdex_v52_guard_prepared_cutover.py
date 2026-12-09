"""Flat on-disk V52 evidence for an independently signed Runner replacement."""
import json
from pathlib import Path

import disdex_runner_scoped_order_enable as gate
from disdex_aster_capacity_recovery_files import read_known_file

SCOPE = "V52"
STATE = Path("/var/lib/disdex/v52-aster-only/runner-live.json")
STRATEGY = "DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96"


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
