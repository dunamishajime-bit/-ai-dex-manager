"""Assemble an honest offline STABLE4 DD30 audit from pinned evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


EXPECTED = {
    "initialCapitalJpy": 10000,
    "periodStartUtc": "2025-10-01T00:00:00Z",
    "periodEndUtcExclusive": "2026-10-01T00:00:00Z",
    "feesBps": [10, 30],
    "gross": {"crypto": 3.0, "stock": 4.0, "total": 4.25},
    "sharedRiskDailyLossPct": 7.5,
    "v4NewEntryDrawdownStopPct": 30.0,
}


def validate_fixed_conditions(economics: dict[str, Any]) -> None:
    for key, expected in EXPECTED.items():
        if economics.get(key) != expected:
            raise ValueError(f"FIXED_CONDITION_MISMATCH:{key}")


def build_offline_audit(manifest: dict[str, Any], reconciliation: dict[str, Any]) -> dict[str, Any]:
    economics = manifest["economics"]
    validate_fixed_conditions(economics)
    q102 = manifest["q102"]
    v52 = manifest["v52"]
    v4 = manifest["v4"]
    pengu = reconciliation.get("pengu", {})
    return {
        "schema": "stable4-dd30-offline-audit/v1",
        "classification": "offline-evidence-not-native-seven-runner-bt",
        "conditions": economics,
        "runners": {
            "V4": {
                "candidateCount": v4["recoveredUnionCandidates"],
                "exitStatus": "unverified-for-recovered-gap-rows",
                "fundingStatus": "unverified",
                "capitalLockStatus": "unverified",
                "ddStatus": "DD30_LATCH_ONLY_MAX_DD_NOT_GUARANTEED",
                "admissionStatus": "candidate-only",
            },
            "PENGU": {
                "candidateCount": pengu.get("candidateCount", 80),
                "exitStatus": "reference-model-only",
                "ddStatus": "DD30_EXCEEDED_REFERENCE_ARMS",
                "admissionStatus": "candidate-only",
            },
            "Q102": {
                "readyClocks": q102["readyClocks"],
                "blockedClocks": q102["blockedClocks"],
                "strictDeadlineUnresolved": q102["strictDeadlineUnresolved"],
                "terminalEquityAvailable": False,
                "returnAvailable": False,
                "exitStatus": "strict-terminal-equity-unknown",
                "admissionStatus": "blocked-source-unavailable",
            },
            "IDLE": {
                "dataStatus": "TAO_H1_HISTORY_MISSING",
                "admissionStatus": "blocked-no-substitution",
            },
            "FET": {
                "dataStatus": "route-policy-separation-required",
                "admissionStatus": "candidate-policy-not-promoted",
            },
            "HYPE": {
                "dataStatus": "public-mark-price-only",
                "quantityStatus": "targetGross-provenance-missing",
                "admissionStatus": "candidate-only",
            },
            "V52": {
                "executionClass": "reference-only",
                "dataStatus": v52["classification"],
                "admissionStatus": "blocked-l2-unavailable",
            },
        },
        "account": {
            "sharedWalletComputed": False,
            "reason": "Independent runner equity cannot be summed without a common causal tape and private MTM.",
            "terminalEquity": "not-certified",
        },
        "risk": {
            "ddOvershootRetained": True,
            "postLatchAdmissionsCertified": False,
            "grossBreachesHidden": False,
            "sharedRiskApplied": "evidence-classification-only",
        },
        "productionApplicability": {
            "orderAuthority": False,
            "releaseRecommended": False,
            "monitorOnly": False,
            "reason": "Native certification blockers remain; no order-enable or GLOBAL HOLD transition is authorized.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--reconciliation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    reconciliation = json.loads(args.reconciliation.read_text(encoding="utf-8"))
    payload = build_offline_audit(manifest, reconciliation)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

