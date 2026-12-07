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
OWNER_ROUTES = (
    "app/api/system/operation-summary/route.ts",
    "app/api/system/trade-history/route.ts",
)


def owner_guard_signature(source: str) -> tuple:
    source = source.replace("\r\n", "\n")
    imports = tuple(re.findall(r'^import[^\n]*from [\"\x27]@/lib/server/session-auth[\"\x27];?$', source, re.M))
    exports = tuple(re.findall(r'^export[^\n]*', source, re.M))
    match = re.search(r'^export async function GET\(req: NextRequest\) \{\n', source, re.M)
    if not match or len(imports) != 1:
        raise ValueError("HP_DATA_OWNER_GUARD_UNRECOGNIZED")
    end = source.find("  try {", match.end())
    gate = source[match.end():end] if end >= 0 else ""
    if "if (!requestHasSignedOwnerSession(req))" not in gate or not re.search(r'status\s*:\s*401', gate):
        raise ValueError("HP_DATA_OWNER_GUARD_MISSING")
    if source.count("requestHasSignedOwnerSession") != 2:
        raise ValueError("HP_DATA_OWNER_GUARD_REBOUND")
    return imports, exports, gate


def validate_owner_guards(baseline: Path, candidate: Path) -> None:
    for name in OWNER_ROUTES:
        before = owner_guard_signature((baseline / name).read_text(encoding="utf-8"))
        after = owner_guard_signature((candidate / name).read_text(encoding="utf-8"))
        if before != after:
            raise ValueError("HP_DATA_OWNER_GUARD_CHANGED:" + name)


def tree(repo: Path, expected_sha: str) -> dict[str, str]:
    if not SHA.fullmatch(expected_sha):
        raise ValueError("HP_DATA_SOURCE_SHA_INVALID")
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if actual != expected_sha:
        raise ValueError("HP_DATA_CHECKOUT_SHA_MISMATCH")
    flags = subprocess.check_output(["git", "-C", str(repo), "ls-files", "-v", "-z"])
    if any(row and not row.startswith(b"H ") for row in flags.split(b"\0")):
        raise ValueError("HP_DATA_HIDDEN_INDEX_FLAG")
    dirty = subprocess.check_output(
        ["git", "-C", str(repo), "status", "--porcelain=v1", "--untracked-files=all"], text=True,
    ).strip()
    if dirty:
        raise ValueError("HP_DATA_CHECKOUT_NOT_CLEAN")
    ignored = subprocess.check_output([
        "git", "-C", str(repo), "ls-files", "--others", "--ignored", "--exclude-standard", "--",
        ".", ":(exclude)node_modules", ":(exclude).next", ":(exclude)*.tsbuildinfo",
    ]).strip()
    if ignored:
        raise ValueError("HP_DATA_UNTRACKED_IGNORED_BUILD_INPUT")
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
    validate_owner_guards(baseline, candidate)
    protected = {name: value for name, value in before.items() if name not in changed}
    digest = hashlib.sha256(json.dumps(protected, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "schema": "disdex-hp-data-only-source/v1",
        "previousSha": previous_sha,
        "targetSha": target_sha,
        "changedPaths": changed,
        "frontendUnchanged": True,
        "authenticationSourceUnchanged": True,
        "ownerSessionGuardsUnchanged": True,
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
