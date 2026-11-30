"""Reconcile research candidate rows without promoting them to venue fills."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterable


def stable_candidate_key(row: dict[str, Any]) -> str:
    """Return the immutable identity used for deduplication."""

    if row.get("key"):
        return str(row["key"])
    candidate = row.get("candidate") or row
    runner = row.get("runner", candidate.get("strategyId", "V4"))
    symbol = candidate.get("symbol", row.get("symbol"))
    route = candidate.get("route", row.get("route"))
    side = candidate.get("effectiveSide", row.get("side"))
    entry_ts = candidate.get("eligibleEntryTs", row.get("entryTs"))
    event_id = row.get("eventId")
    parts = [runner, symbol, route, side, entry_ts]
    if event_id is not None:
        parts.append(event_id)
    return "|".join("" if value is None else str(value) for value in parts)


def reconcile_candidate_rows(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Deduplicate rows and retain late observations as non-retroactive."""

    by_key: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    late_count = 0
    for source_row in rows:
        row = dict(source_row)
        key = stable_candidate_key(row)
        candidate = row.get("candidate") or row
        entry_ts = candidate.get("eligibleEntryTs", row.get("entryTs"))
        observed_ts = row.get("firstObservedTs", row.get("firstObservedAtMs", entry_ts))
        late = bool(observed_ts is not None and entry_ts is not None and observed_ts > entry_ts)
        if key in by_key:
            duplicate_count += 1
            prior = by_key[key]
            prior["lateObservation"] = bool(prior.get("lateObservation") or late)
            prior["retroactiveAdmission"] = False
            continue
        normalized = {
            "key": key,
            "runner": row.get("runner", candidate.get("strategyId", "V4")),
            "symbol": candidate.get("symbol", row.get("symbol")),
            "route": candidate.get("route", row.get("route")),
            "side": candidate.get("effectiveSide", row.get("side")),
            "entryTs": entry_ts,
            "firstObservedTs": observed_ts,
            "lateObservation": late,
            "retroactiveAdmission": False if late else bool(row.get("retroactiveAdmission", False)),
            "sourceClass": row.get("sourceClass", "recovered-gap"),
            "exitStatus": row.get("exitStatus", "unverified"),
            "fundingStatus": row.get("fundingStatus", "unverified"),
            "capitalLockStatus": row.get("capitalLockStatus", "unverified"),
            "ddStatus": row.get("ddStatus", "unverified"),
            "admissionStatus": row.get("admissionStatus", "candidate-only"),
        }
        by_key[key] = normalized
        if late:
            late_count += 1
    ordered = [by_key[key] for key in sorted(by_key)]
    return {
        "uniqueCount": len(ordered),
        "duplicateCount": duplicate_count,
        "lateObservationCount": late_count,
        "rows": ordered,
    }


def build_reconciliation_report(
    v4_gap: dict[str, Any], *, previous_pengu_count: int, replacement_pengu_count: int
) -> dict[str, Any]:
    """Build a compact report from the pinned gap reconciliation artifact."""

    v4_rows = reconcile_candidate_rows(v4_gap.get("candidateEntries", []))
    remaining_errors = v4_gap.get("remainingPriorNativeErrorClocks", [])
    native_error_count = remaining_errors if isinstance(remaining_errors, int) else len(remaining_errors)
    return {
        "schema": "stable4-dd30-candidate-reconciliation/v1",
        "v4": {
            "priorUniqueCandidates": v4_gap["priorUniqueCandidates"],
            "recoveredGapClocks": v4_gap["recoveredClocks"],
            "recoveredObservations": v4_gap["newObservationCount"],
            "recoveredUnique": v4_gap["recoveredUnique"],
            "newCandidates": v4_gap["additionalUnique"],
            "lateObservations": v4_gap["previousLateCandidateRecovered"],
            "unionUniqueCandidates": v4_gap["unionUnique"],
            "nativeErrorsRetained": native_error_count,
            "recoveredRows": v4_rows,
            "exitFundingCapitalDd": "unverified",
            "admissionStatus": "candidate-only",
        },
        "pengu": {
            "previousCandidateCount": previous_pengu_count,
            "candidateCount": replacement_pengu_count,
            "dedupeMode": "replace",
            "appendedDuplicateCount": 0,
            "ddStatus": "DD30_EXCEEDED_IN_ALL_FOUR_REFERENCE_ARMS",
        },
        "authority": {
            "venueFillCertified": bool(v4_gap.get("venueFillCertified", False)),
            "orderAuthority": bool(v4_gap.get("orderAuthority", False)),
            "fullNativeBt": bool(v4_gap.get("fullNativeBt", False)),
        },
        "limits": [
            "Candidate observations are not venue fills or order admissions.",
            "Native internal errors remain blocked until independently reconciled.",
            "Late observations are never retroactively admitted.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v4-gap-json", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--previous-pengu-count", type=int, default=76)
    parser.add_argument("--replacement-pengu-count", type=int, default=80)
    args = parser.parse_args()
    payload = json.loads(args.v4_gap_json.read_text(encoding="utf-8"))
    report = build_reconciliation_report(
        payload,
        previous_pengu_count=args.previous_pengu_count,
        replacement_pengu_count=args.replacement_pengu_count,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

