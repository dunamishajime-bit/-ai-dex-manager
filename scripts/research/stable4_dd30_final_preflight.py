"""Fail-closed final integration preflight; never enables orders."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


REQUIRED = {
    "source-manifest.json": "docs/research/stable4-dd30-final-integration/source-manifest.json",
    "annual-report.json": "docs/research/stable4-dd30-final-integration/annual-report.json",
    "synthetic-report.json": "docs/research/stable4-dd30-final-integration/synthetic-report.json",
}


def run(root: Path) -> dict:
    blockers = []
    values = {}
    for label, relative in REQUIRED.items():
        path = root / relative
        if not path.is_file():
            blockers.append(f"MISSING_{label.upper().replace('-', '_')}")
            continue
        values[label] = json.loads(path.read_text(encoding="utf-8"))
    manifest = values.get("source-manifest.json", {})
    if manifest.get("missingSelectedFiles"):
        blockers.append("SELECTED_SOURCE_FILE_MISSING")
    blockers.extend(manifest.get("blockers", []))
    for label in ("annual-report.json", "synthetic-report.json"):
        report = values.get(label, {})
        if report.get("orderAuthority") is not False:
            blockers.append(f"{label}:ORDER_AUTHORITY_NOT_FALSE")
        if report.get("fullNativeSevenRunnerBt") is not False:
            blockers.append(f"{label}:NATIVE_CERTIFICATION_OVERCLAIM")
        if report.get("releaseRecommended") is not False:
            blockers.append(f"{label}:RELEASE_RECOMMENDATION_OVERCLAIM")
        blockers.extend(report.get("blockers", []))
    return {
        "schema": "stable4-dd30-final-preflight/v1",
        "status": "BLOCKED" if blockers else "PASS_REVIEW_ONLY",
        "blockers": sorted(set(blockers)),
        "ordersEnabled": False,
        "orderAuthority": False,
        "formalWorkflowExecuted": False,
        "vpsMutation": False,
        "rollbackRequired": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run(args.root.resolve())
    if args.output:
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS_REVIEW_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())


