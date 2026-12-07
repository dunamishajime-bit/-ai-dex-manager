#!/usr/bin/env python3
"""Prove that an HP data release preserves the deployed frontend and auth code."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}\Z")
DATA_FILES = {
    "app/api/system/operation-summary/route.ts",
    "app/api/system/trade-history/route.ts",
    "lib/aster-official-history-snapshot.ts",
    "lib/disdex-aster-trade-history-sync.ts",
    "lib/server/aster-trade-history.ts",
    "lib/server/live-performance-analytics.ts",
    "lib/server/current-production-runtime.ts",
    "lib/server/pinned-runtime-display.ts",
    "lib/server/pinned-native-runtime-display.ts",
    "lib/server/hype-pinned-tick-observability.ts",
    "scripts/ops/disdex-hp-vps-data-observer.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
    "tests/aster_trade_history_sync_contract.test.ts",
    "tests/aster-official-history-readers.test.ts",
    "tests/hp-pinned-native-runtime-display.test.ts",
    "tests/hp-h48-native-observability.test.ts",
    "tests/test_disdex_hp_data_link_source_guard.py",
    "docs/ops/HP_VPS_DATA_LINK_20261207.md",
}


def tree(repo: Path, expected_sha: str) -> dict[str, str]:
    if not SHA.fullmatch(expected_sha):
        raise ValueError("HP_DATA_SOURCE_SHA_INVALID")
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if actual != expected_sha:
        raise ValueError("HP_DATA_CHECKOUT_SHA_MISMATCH")
    dirty = subprocess.check_output(
        ["git", "-C", str(repo), "status", "--porcelain=v1", "--untracked-files=all"], text=True,
    ).strip()
    if dirty:
        raise ValueError("HP_DATA_CHECKOUT_NOT_CLEAN")
    raw = subprocess.check_output(["git", "-C", str(repo), "ls-tree", "-rz", "HEAD"])
    result = {}
    for row in raw.split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        result[name.decode("utf-8")] = metadata.decode("ascii")
    return result


def validate_changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    refused = [name for name in changed if name not in DATA_FILES]
    if refused:
        raise ValueError("HP_DATA_OUT_OF_SCOPE_CHANGE:" + ",".join(refused))
    return changed


def create_manifest(baseline: Path, candidate: Path, previous_sha: str, target_sha: str) -> dict:
    before, after = tree(baseline, previous_sha), tree(candidate, target_sha)
    changed = validate_changes(before, after)
    protected = {name: value for name, value in before.items() if name not in changed}
    digest = hashlib.sha256(json.dumps(protected, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "schema": "disdex-hp-data-only-source/v1",
        "previousSha": previous_sha,
        "targetSha": target_sha,
        "changedPaths": changed,
        "frontendUnchanged": True,
        "authenticationSourceUnchanged": True,
        "tradingSourceUnchanged": True,
        "protectedSourceSha256": digest,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--previous-sha", required=True)
    parser.add_argument("--target-sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = create_manifest(args.baseline, args.candidate, args.previous_sha, args.target_sha)
    args.output.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
