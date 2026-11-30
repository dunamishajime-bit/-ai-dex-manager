"""Register secondary-runner and private-data certification gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def build_runner_gate_registry(manifest: dict[str, Any]) -> dict[str, Any]:
    hype = manifest["hype"]
    idle = manifest["idle"]
    fet = manifest["fet"]
    q102 = manifest["q102"]
    v52 = manifest["v52"]
    mtm = manifest["officialMtm"]
    return {
        "schema": "stable4-dd30-runner-gate-registry/v1",
        "HYPE": {
            "status": "candidate-only",
            "candidateCount": hype["candidateCount"],
            "mockTestsPassed": hype["mockTestsPassed"],
            "grossCap": hype["grossCap"],
            "exactQuantityProvenance": False,
            "ddPersistenceCertified": False,
            "reason": "H48 coordinator is mock-only; targetGross and signed quantity provenance are missing.",
        },
        "IDLE": {
            "status": "blocked",
            "missingTaoH1Clocks": idle["missingTaoH1Clocks"],
            "unknownCandidates": idle["unknownCandidates"],
            "reason": "TAO history is incomplete; no Binance substitution is promoted.",
        },
        "FET": {
            "status": "policy-review",
            "maxHoldHours": fet["maxHoldHours"],
            "cooldownHours": fet["cooldownHours"],
            "reason": "Residual FET policy must remain separate from Q102 FET and any H48/D126 assumption.",
        },
        "Q102": {
            "status": "blocked",
            "blockedClocks": q102["blockedClocks"],
            "strictDeadlineUnresolved": q102["strictDeadlineUnresolved"],
            "reason": "Strict deadline exits lack terminal equity; overdue proxy is not adopted.",
        },
        "V52": {
            "status": "blocked",
            "expectedL2Files": v52["annualExpectedL2Files"],
            "verifiedL2Files": v52["verifiedL2Files"],
            "unavailableL2Files": v52["unavailableL2Files"],
            "executionClass": "reference-only",
            "reason": "Yahoo/reference prices are not synchronized historical venue L2.",
        },
        "OFFICIAL_MTM": {
            "status": "blocked-private-export",
            "recoveredRawRows": mtm["recoveredRawRows"],
            "fundingOwnerUnresolved": mtm["fundingOwnerUnresolved"],
            "reason": "Owner-certified private raw export is unavailable.",
        },
        "certification": {
            "orderAuthority": False,
            "releaseRecommended": False,
            "globalHoldTransition": "not-authorized",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    registry = build_runner_gate_registry(manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

