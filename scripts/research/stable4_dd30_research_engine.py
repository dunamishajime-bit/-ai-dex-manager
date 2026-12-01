"""Invoke the verified STABLE4 DD30 research engine without reimplementing it.

The imported annual and synthetic engines are the exact research modules pinned
to research SHA 2f18e00f540c49173ab9330e1c69a6e7b32fe1f1.  This file is only an
argument/data-root contract and result collector.  It never grants order
authority and it fails closed when the external research data is unavailable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

RESEARCH_SHA = "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1"
MANIFEST_PATH = Path("docs/research/stable4-dd30-integration/native-engine-source-manifest.json")
REQUIRED_REGIMES = ("BULL", "BEAR", "BULL_PULLBACK", "RANGE", "REVERSAL", "SQUEEZE")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_manifest() -> dict[str, Any]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if manifest.get("researchSha") != RESEARCH_SHA or manifest.get("orderAuthority") is not False:
        raise RuntimeError("STABLE4_NATIVE_ENGINE_MANIFEST_UNSAFE")
    modules = manifest.get("modules")
    if not isinstance(modules, dict) or not modules:
        raise RuntimeError("STABLE4_NATIVE_ENGINE_MODULE_MANIFEST_MISSING")
    for name, expected in modules.items():
        path = Path("scripts/research") / name
        if not path.is_file() or sha256(path) != expected:
            raise RuntimeError(f"STABLE4_NATIVE_ENGINE_SOURCE_MISMATCH:{name}")
    return manifest


def validate_data_roots(synthetic_input_root: Path) -> None:
    shared_root = Path.home() / "disdex-stable4-dd30-shared-data-20261129"
    if not shared_root.is_dir():
        raise RuntimeError("STABLE4_NATIVE_ENGINE_SHARED_DATA_ROOT_MISSING")
    if not synthetic_input_root.is_dir():
        raise RuntimeError("STABLE4_NATIVE_ENGINE_SYNTHETIC_INPUT_ROOT_MISSING")
    for regime in REQUIRED_REGIMES:
        directory = synthetic_input_root / regime
        if not (directory / "input.json.gz").is_file() or not (directory / "observations.json").is_file():
            raise RuntimeError(f"STABLE4_NATIVE_ENGINE_SYNTHETIC_INPUT_MISSING:{regime}")


def contract_only() -> dict[str, Any]:
    manifest = load_manifest()
    source = Path("scripts/research/stable4-dd30-integrated-bt.ts").read_text(encoding="utf-8")
    if "runStable4RealTapeBacktest" in source or "stable4-dd30-real-tape" in source:
        raise RuntimeError("STABLE4_SIMPLIFIED_TYPESCRIPT_ENGINE仍_ENABLED")
    return {
        "status": "PASS",
        "schema": "stable4-dd30-native-research-engine-contract/v1",
        "researchSha": RESEARCH_SHA,
        "moduleCount": len(manifest["modules"]),
        "orderAuthority": False,
        "execution": "CONTRACT_ONLY_EXTERNAL_DATA_REQUIRED",
    }


def run(annual_output: Path, synthetic_output: Path, parity: Path, synthetic_input_root: Path) -> dict[str, Any]:
    # Keep contract-only CI independent from the optional numerical research
    # stack. The pinned engines are imported only for an explicit data replay.
    import dd30_qaon7_annual_joint as annual_engine
    import dd30_qaon7_synthetic_joint as synthetic_engine

    manifest = load_manifest()
    validate_data_roots(synthetic_input_root)
    if not parity.is_file():
        raise RuntimeError("STABLE4_NATIVE_ENGINE_QAON7_PARITY_MISSING")
    if annual_output.exists() or synthetic_output.exists():
        raise RuntimeError("STABLE4_NATIVE_ENGINE_OUTPUT_ALREADY_EXISTS")
    # These are the verified engines themselves; no replacement portfolio loop
    # is present here.  Their own assertions validate source pins, prices,
    # funding, MTM, slots, Shared Risk, and cumulative DD.
    annual_engine.run(annual_output, parity)
    synthetic_engine.run(synthetic_output, synthetic_input_root)
    annual_summary = json.loads((annual_output / "summary.json").read_text(encoding="utf-8"))
    synthetic_summary = json.loads((synthetic_output / "summary.json").read_text(encoding="utf-8"))
    if annual_summary.get("orderAuthority") is not False or synthetic_summary.get("orderAuthority") is not False:
        raise RuntimeError("STABLE4_NATIVE_ENGINE_ORDER_AUTHORITY_NOT_FALSE")
    return {
        "status": "PASS",
        "schema": "stable4-dd30-native-research-engine-run/v1",
        "researchSha": RESEARCH_SHA,
        "annualSummary": str(annual_output / "summary.json"),
        "syntheticSummary": str(synthetic_output / "summary.json"),
        "annualResults": len(annual_summary.get("results", [])),
        "syntheticResults": len(synthetic_summary.get("results", [])),
        "orderAuthority": False,
        "venueFillCertified": False,
        "nativeL2Certified": False,
        "moduleManifest": manifest["modules"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract-only", action="store_true")
    parser.add_argument("--annual-output", type=Path)
    parser.add_argument("--synthetic-output", type=Path)
    parser.add_argument("--parity", type=Path)
    parser.add_argument("--synthetic-input-root", type=Path)
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parents[2])
    result = contract_only() if args.contract_only else run(
        args.annual_output or Path(""),
        args.synthetic_output or Path(""),
        args.parity or Path(""),
        args.synthetic_input_root or Path(""),
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
