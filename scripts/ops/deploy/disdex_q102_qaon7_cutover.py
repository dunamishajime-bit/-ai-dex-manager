"""Exact QAON7 seed and FET ownership binding for a protected Q102 cutover."""

import gzip
import json
from pathlib import Path

import disdex_aster_capacity_lineage as lineage
import disdex_aster_capacity_unit_plan as unit_plan
import disdex_runner_scoped_order_enable as gate
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import read_known_file


SCHEMA = "disdex-q102-issued-entry-cutover/v1"
Q102 = "QUALITY102_CAUSAL_V1"
FET = "FET_BRK48_RESIDUAL"
PREVIOUS = "6d877bdf1dcc2543e89ebbc43d56b1f539630001"
SOURCE = "daf9d8990f67f45ffd37b2d7fe2d4f43deac03c6"
FET_SHA = "b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba"
V4_COMPANION = "19a179afc7a882acf0d5fa12cf296520682a03bb"
ASSET = Path("ops/market-data/q102-qaon7-anchored-h1.json.gz")
ASSET_SHA256 = "1b653374391ffb4399544dbe60bbcbfc839c3ddbf9e03f3e6ce5635d269bd11f"
LIFECYCLE = lineage.Q102_STATE.with_name("qaon7-lifecycle.json")
ACTIVE_ISSUANCE = lineage.Q102_STATE.with_name("entry-issuance") / "active.json"
HOUR_MS = 3_600_000


def child_order_plan(plan):
    return gate.sha256(gate.canonical({
        "schema": "disdex-q102-issued-entry-order-plan/v1",
        "target": gate.DEPLOYMENT_TARGET,
        "operation": gate.RUNNER_SPECS[Q102]["operation"],
        "scope": Q102,
        "sourceSha": plan["sourceSha"],
        "previousSourceSha": PREVIOUS,
        "fetSourceSha": FET_SHA,
        "previousFetBindingSha256": plan["fetBindingSha256"],
        "seedSha256": ASSET_SHA256,
        "killSwitchSha256": plan["killSwitchSha256"],
        "ordersEnabled": True,
        "stopPct": 5,
        "targetPct": 3,
        "holdHours": 24,
        "entrySpacingHours": 24,
        "routeGross": 0.75,
        "preserveExistingPositions": True,
        "concurrentQ102Positions": 1,
        "sameSymbolConflictAllowed": False,
        "requireIndependentEntryIssuance": True,
        "qaon7LifecycleSha256": plan["qaon7LifecycleSha256"],
    }))


def verify_preserved_entry_state(plan):
    metadata, raw = read_known_file(LIFECYCLE, 1000)
    gate.require(metadata is not None and raw is not None
                 and (metadata["uid"], metadata["gid"], metadata["mode"]) == (1000, 1000, 0o600)
                 and metadata["sha256"] == plan["qaon7LifecycleSha256"]
                 and json.loads(raw).get("version") == 1, "QAON7_LIFECYCLE_PREDECESSOR_CHANGED")
    gate.require(not ACTIVE_ISSUANCE.exists() and not ACTIVE_ISSUANCE.is_symlink(),
                 "Q102_INDEPENDENT_ISSUANCE_ALREADY_OPEN")


def verify_issued_entry_sources(source, expected):
    release = gate.RELEASE_ROOT / source
    paths = {"lib/disdex-account-order-lock.ts", "lib/disdex-pending-exposure-registry.ts",
             "lib/disdex-q102-entry-issuance.ts", "lib/disdex-quality102-causal-v1-runner.ts",
             "lib/disdex-strict-portfolio-planner.ts", "scripts/disdex-quality102-causal-v1-live-runner.ts"}
    gate.require(isinstance(expected, dict) and set(expected) == paths
                 and all(gate.SHA256_RE.fullmatch(value) for value in expected.values()),
                 "Q102_ISSUED_SOURCE_MANIFEST_INVALID")
    for path, digest in expected.items():
        immutable_bytes(release / path, release_digest=digest)


def fet_pin_dropin(row):
    gate.require(row.get("sha") == FET_SHA and row.get("scope") == FET
                 and row.get("unit") == f"disdex-fet-brk48@{FET_SHA}.service",
                 "QAON7_FET_PREDECESSOR_CHANGED")
    return unit_plan.SYSTEMD / (row["unit"] + ".d") / unit_plan.FINAL


def plan_fet_rebind(row, current_bytes, new_q102):
    path = fet_pin_dropin(row)
    current_digest = gate.sha256(current_bytes)
    artifacts = [entry for entry in row["artifacts"] if entry[0] == path.as_posix()]
    gate.require(artifacts == [[path.as_posix(), current_digest]]
                 and unit_plan.bind_q102_owner(current_bytes, FET_SHA, PREVIOUS) == current_bytes,
                 "QAON7_FET_EXISTING_OWNER_PIN_CHANGED")
    updated = unit_plan.bind_q102_owner(current_bytes, FET_SHA, new_q102)
    gate.require(updated != current_bytes, "QAON7_FET_BINDING_NO_CHANGE")
    after = {**row, "artifacts": [
        [name, gate.sha256(updated) if name == path.as_posix() else digest]
        for name, digest in row["artifacts"]
    ]}
    return updated, after


def verify_fet_owner_process(pid, expected):
    env = (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    binding = b"DISDEX_Q102_RUNTIME_SHA="
    gate.require([item for item in env if item.startswith(binding)] == [binding + expected.encode("ascii")],
                 "QAON7_FET_EFFECTIVE_OWNER_PIN_MISMATCH")


def verify_seed_overlap(archive, history, now):
    cutoff = now // HOUR_MS * HOUR_MS
    gate.require(archive.get("schema") == "disdex-q102-qaon7-anchored-h1/v1"
                 and archive.get("anchorTs") == 1740787200000, "QAON7_SEED_SCHEMA_INVALID")
    overlaps = {}
    for symbol in ("AVAXUSDT", "BTCUSDT"):
        rows = history.get("candlesBySymbol", {}).get(symbol, [])
        seed = {bar[0]: bar for bar in archive["candles"][symbol]}
        timestamps = [row["timestampMs"] for row in rows]
        gate.require(timestamps and all(type(ts) is int and ts % HOUR_MS == 0 for ts in timestamps)
                     and cutoff - 2 * HOUR_MS <= timestamps[-1] < cutoff
                     and timestamps == list(range(timestamps[0], timestamps[-1] + HOUR_MS, HOUR_MS)),
                     "QAON7_LIVE_H1_NOT_CURRENT")
        overlap = 0
        for bar in rows:
            sealed = seed.get(bar["timestampMs"])
            if not sealed:
                continue
            match = sealed[4] == bar["close"]
            if symbol == "AVAXUSDT":
                match = match and sealed[1:6] == [bar[key] for key in ("open", "high", "low", "close", "baseVolume")]
            gate.require(match, "QAON7_SEED_LIVE_HISTORY_CONFLICT")
            overlap += 1
        gate.require(overlap >= 170, "QAON7_SEED_LIVE_HISTORY_OVERLAP_MISSING")
        overlaps[symbol] = overlap
    return overlaps


def verify_runtime_history(source, now):
    release = gate.RELEASE_ROOT / source
    seed = json.loads(gzip.decompress(immutable_bytes(release / ASSET, release_digest=ASSET_SHA256)))
    _, raw = read_known_file(lineage.Q102_STATE.with_name("market-history.json"), 1000)
    gate.require(raw is not None, "QAON7_LIVE_H1_CACHE_MISSING")
    return verify_seed_overlap(seed, json.loads(raw), now)
