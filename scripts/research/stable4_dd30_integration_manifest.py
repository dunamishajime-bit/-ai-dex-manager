"""Build the immutable, research-only STABLE4 DD30 integration manifest.

The four research heads are intentionally represented as pinned provenance,
not imported as production code.  This module records the evidence boundary
that the later audit tasks consume and never upgrades a candidate to order
authority.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


BASE_SHA = "41a7674285f6db85714d7030beac9c7c458655ff"
SOURCE_SHAS = {
    "gpt01": "2e15f95b0951748f0b1ae48c95c8be1303233014",
    "gpt02": "da2ba1fa537efb637d28495403086fbe82269cc4",
    "gpt03": "fd6ff9eeb46339e9a90e853fa65d7ee457e56852",
    "gpt04": "cc5c7715fb3235ad67f8460a76ff3508a198ec85",
}


def build_manifest() -> dict[str, Any]:
    """Return the stable evidence contract for the integration candidate."""

    return {
        "schema": "stable4-dd30-integration-manifest/v1",
        "baseSha": BASE_SHA,
        "sources": dict(SOURCE_SHAS),
        "sourceArtifacts": {
            "gpt01": {
                "classification": "adopted-evidence",
                "artifactPath": "docs/research/stable4-dd30-gpt01/README.md",
                "ci": "46384572641",
            },
            "gpt02": {
                "classification": "candidate-evidence",
                "artifactPath": "docs/research/gpt02-secondary-20261129/FINAL-CHECKPOINT.md",
                "ci": "46384956620",
            },
            "gpt03": {
                "classification": "blocked-private-evidence",
                "artifactPath": "docs/research/gpt03-data-infrastructure/T11-PRIVATE-EXPORT-HANDOFF.md",
                "ci": "46381936473",
            },
            "gpt04": {
                "classification": "offline-closure",
                "artifactPath": "docs/research/STABLE4_GPT04_FINAL_OFFLINE_CLOSURE_20261130.json",
                "ci": "46382097620",
            },
        },
        "economics": {
            "initialCapitalJpy": 10000,
            "periodStartUtc": "2025-10-01T00:00:00Z",
            "periodEndUtcExclusive": "2026-10-01T00:00:00Z",
            "feesBps": [10, 30],
            "gross": {"crypto": 3.0, "stock": 4.0, "total": 4.25},
            "sharedRiskDailyLossPct": 7.5,
            "v4NewEntryDrawdownStopPct": 30.0,
        },
        "v4": {
            "recoveredGapClocks": 81,
            "recoveredObservations": 35,
            "recoveredUniqueIds": 18,
            "recoveredNewCandidates": 17,
            "recoveredLateObservations": 1,
            "recoveredUnionCandidates": 1481,
            "nativeInternalErrors": 34,
            "entryWindowMs": 900000,
            "classification": "candidate-ledger-unverified-exits",
        },
        "pengu": {
            "previousCandidateCount": 76,
            "replacementCandidateCount": 80,
            "classification": "reference-replacement-no-duplicate-append",
            "dd30ExceededInAllFourArms": True,
        },
        "q102": {
            "readyClocks": 942,
            "blockedClocks": 7818,
            "candidateCount": 38,
            "asterFirstBinanceSupplementalCandidateCount": 459,
            "strictDeadlineUnresolved": 34,
            "classification": "partial-native-source-blocked",
        },
        "idle": {
            "missingTaoH1Clocks": 1338,
            "unknownCandidates": 60,
            "classification": "missing-history-no-substitution",
        },
        "fet": {
            "maxHoldHours": 24,
            "cooldownHours": 24,
            "classification": "policy-source-separation-required",
        },
        "hype": {
            "candidateCount": 27,
            "mockTestsPassed": 61,
            "grossCap": 1.5,
            "classification": "candidate-only-no-production-quantity",
        },
        "v52": {
            "annualExpectedL2Files": 87600,
            "verifiedL2Files": 22,
            "unavailableL2Files": 87578,
            "classification": "reference-yahoo-not-executable-l2",
        },
        "officialMtm": {
            "officialTradeRows": 193,
            "incomeRows": 560,
            "fundingOwnerUnresolved": 26,
            "rebateUnresolved": 132,
            "recoveredRawRows": 0,
            "classification": "private-export-blocked",
        },
        "certification": {
            "status": "OFFLINE_RESEARCH_DELIVERABLES_COMPLETE_NATIVE_CERTIFICATION_BLOCKED",
            "blockers": [
                "Q102_STRICT_EXIT",
                "H48_SIZING",
                "V52_L2",
                "OFFICIAL_MTM",
                "RISK_OUTCOME",
            ],
            "releaseRecommended": False,
            "orderAuthority": False,
            "productionChanged": False,
            "monitorOnlyEligible": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    payload = build_manifest()
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()

