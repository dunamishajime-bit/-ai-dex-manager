#!/usr/bin/env python3
"""Build the selective STABLE4 DD30 integration manifest.

This is deliberately a provenance/evidence manifest, not a release generator.
It refuses to turn the diverged research branch into a production candidate and
keeps order authority disabled until a later, separately approved release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


SOURCE_SHAS = {
    "master": "97ef8e69500e5e875228f062ecd2d94cc1f830cf",
    "local_comparison_snapshot": "5f1dfb6487259514c561dc400036aae31b75f0b1",
    "prior_codex_integration": "02cf27dd9e9b1b241cb85dbc0e990ee42be1d2c8",
    "gpt01_core": "2e15f95b0951748f0b1ae48c95c8be1303233014",
    "gpt02_secondary": "da2ba1fa537efb637d28495403086fbe82269cc4",
    "gpt03_data": "fd6ff9eeb46339e9a90e853fa65d7ee457e56852",
    "gpt04_annual": "cc5c7715fb3235ad67f8460a76ff3508a198ec85",
    "latest_research": "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1",
}

BLOCKERS = [
    "Q102_STRICT_DEADLINE_EXIT_UNRESOLVED",
    "H48_SIZING_AND_PRIORITY_OWNERSHIP_UNCERTIFIED",
    "V52_NATIVE_L2_HISTORY_UNAVAILABLE",
    "OFFICIAL_MTM_OWNER_JOIN_UNCERTIFIED",
    "IDLE_TAO_H1_DATA_MISSING",
    "RISK_OUTCOME_DD30_HARD_CEILING_NOT_PROVEN",
]


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(root: Path) -> dict[str, Any]:
    selected = [
        {
            "path": "lib/v12-v4-core-candidate.ts",
            "source": "gpt01_core",
            "action": "selective_repair_integrated",
            "sha256": sha256_file(root / "lib/v12-v4-core-candidate.ts"),
        },
        {
            "path": "lib/disdex-q102-qaon7-observation.ts",
            "source": "gpt02_secondary",
            "action": "observation_only_candidate",
            "sha256": sha256_file(root / "lib/disdex-q102-qaon7-observation.ts"),
        },
        {
            "path": "lib/stable4-hype-priority-exit-contract.ts",
            "source": "gpt02_secondary",
            "action": "explicit_conflict_gate",
            "sha256": sha256_file(root / "lib/stable4-hype-priority-exit-contract.ts"),
        },
        {
            "path": "scripts/research/stable4_dd30_official_mtm_gate.py",
            "source": "gpt03_data",
            "action": "evidence_gate_only",
            "sha256": sha256_file(root / "scripts/research/stable4_dd30_official_mtm_gate.py"),
        },
    ]
    missing = [item["path"] for item in selected if item["sha256"] is None]
    return {
        "schema": "stable4-dd30-final-integration-manifest/v1",
        "sourceShas": SOURCE_SHAS,
        "divergence": {
            "researchBranchIsDirectDescendant": False,
            "knownCompare": {"aheadBy": 608, "changedFiles": 300},
            "wholeBranchMergeAllowed": False,
            "reason": "research branch contains research-only and proxy artifacts",
        },
        "selectedFiles": selected,
        "missingSelectedFiles": missing,
        "evidence": {
            "v4CandidateUnion": 1481,
            "v4NativeInternalErrorsRepaired": 34,
            "penguCanonicalCandidates": 80,
            "q102ReadyObservations": 942,
            "q102BlockedObservations": 7818,
            "idleMissingH1": 1338,
            "v52VerifiedRows": 22,
            "v52UnavailableRows": 87578,
            "officialMtmSignedRows": 0,
            "syntheticMtmRows": 2522904,
        },
        "blockers": BLOCKERS,
        "orderAuthority": False,
        "productionChanged": False,
        "releaseRecommended": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/research/stable4-dd30-final-integration/source-manifest.json"),
    )
    args = parser.parse_args()
    root = args.root.resolve()
    output = args.output if args.output.is_absolute() else root / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(build_manifest(root), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


