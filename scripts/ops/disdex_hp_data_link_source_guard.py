#!/usr/bin/env python3
"""Prove that an HP data release preserves the deployed frontend and auth code."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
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
ORDER_DISPLAY_COMPONENTS = {
    "app/page.tsx",
    "components/layout/TopBar.tsx",
    "components/features/DecisionStatusPanel.tsx",
}
ORDER_DISPLAY_FILES = ORDER_DISPLAY_COMPONENTS | {
    "app/api/system/decision-status/route.ts",
    "lib/hp-operation-summary.ts",
    "lib/hp-order-availability.ts",
    "lib/hp-runner-decision-coverage.ts",
    "lib/server/disdex-decision-status.ts",
    "lib/server/hp-runner-order-observation.ts",
    "scripts/ops/disdex-hp-order-display-observer.ts",
    "tests/hp-order-availability.test.ts",
}
DECISION_DISPLAY_COMPONENTS = {
    "components/features/DecisionStatusPanel.tsx",
    "components/features/V12V4RuntimePanel.tsx",
}
DECISION_DISPLAY_FILES = DECISION_DISPLAY_COMPONENTS | {
    "lib/hp-order-availability.ts",
    "lib/v12-v4-hp-ui.ts",
    "tests/hp-decision-runtime-display.test.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
}
DECISION_DISPLAY_BASELINE = "e0068ebc13261512f5178c09f6055648e03f2735"
FANFARE_BASELINE = "adb3c36ae9c5ae60604a2ebe3b0f8a29082676d8"
FANFARE_ASSET = "public/audio/filter-pass-palace-fanfare.mp3"
FANFARE_ASSET_SHA256 = "4912af0fc748abc98b6db6959399a4989a1f6562db57cb3bb1285f768a79e706"
FANFARE_FILES = {
    FANFARE_ASSET,
    "components/layout/TopBar.tsx",
    "hooks/useFilterPassFanfare.ts",
    "lib/hp-filter-fanfare.ts",
    "tests/hp-filter-fanfare.test.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
}


HISTORY_DETAIL_BASELINE = "09d330a789bf70619528fad91d41f5041864cfbe"
HISTORY_DETAIL_COMPONENTS = {
    "app/decision-status/hype/page.tsx",
    "components/features/FetGatePanel.tsx",
    "components/features/HypeDecisionPanel.tsx",
}
HISTORY_DETAIL_FILES = HISTORY_DETAIL_COMPONENTS | {
    "app/api/system/fet-gates/route.ts",
    "app/api/system/hype-status/route.ts",
    "lib/disdex-aster-trade-history-sync.ts",
    "lib/hp-order-availability.ts",
    "lib/server/fet-gate-observability.ts",
    "lib/server/hp-runner-order-observation.ts",
    "lib/server/hype-runtime-observability.ts",
    "scripts/disdex-aster-trade-history-git-sync.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
    "tests/aster_trade_history_sync_contract.test.ts",
    "tests/hp-current-detail-status.test.ts",
}
V4_BT_BASELINE = "dec568033fdf05122363589f6e774a394bb27811"
V4_BT_FILES = {
    "app/bt-verification/page.tsx",
    "components/bt-verification/V4BacktestWorkspace.tsx",
    "components/bt-verification/V4ChartGrid.tsx",
    "lib/bt-verification/v4-workspace.ts",
    "lib/bt-verification/v4-storage.ts",
    "tests/hp-v4-bt-workspace.test.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
}


V4_NATIVE_BT_BASELINE = "88643202d6afabab22111be36efd7783ee9800ce"
V4_NATIVE_BT_FILES = {
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
    "app/api/bt-verification/v4/route.ts",
    "components/bt-verification/BTWorkspaceShell.tsx",
    "components/bt-verification/V4BacktestWorkspace.tsx",
    "lib/bt-verification/v4-native-market.ts",
    "lib/bt-verification/v4-native-replay.ts",
    "lib/bt-verification/v4-storage.ts",
    "lib/bt-verification/v4-workspace.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    "tests/hp-v4-native-backtest.test.ts",
}

V4_DELETE_BT_BASELINE = "4fd1c0db9d63db6a00f9969688912541da1a47aa"
V4_DELETE_BT_FILES = {
    ".github/workflows/disdex-hp-vps-data-link-ci.yml",
    "components/bt-verification/V4BacktestWorkspace.tsx",
    "lib/bt-verification/v4-storage.ts",
    "scripts/ops/disdex_hp_data_link_source_guard.py",
    "tests/hp-v4-bt-delete.test.ts",
}

def validate_generated_next_types(repo: Path) -> str | None:
    """Accept only the pinned Next generator's declarations, never arbitrary imports."""
    path = repo / "next-env.d.ts"
    if not path.exists() and not path.is_symlink():
        return None
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 4096:
        raise ValueError("HP_DATA_GENERATED_TYPES_UNTRUSTED")
    raw = path.read_bytes()
    content = raw.decode("utf-8").replace("\r\n", "\n")
    allowed = set()
    # node_modules/next/dist/lib/typescript/writeAppTypeDeclarations.js from
    # the unchanged dependency lock. distDir is the unchanged default .next.
    for images in (False, True):
        for pages in (False, True):
            for strict in (False, True):
                for typed_routes in (False, True):
                    lines = ['/// <reference types="next" />']
                    if images:
                        lines.append('/// <reference types="next/image-types/global" />')
                    if pages:
                        lines.append('/// <reference types="next/navigation-types/compat/navigation" />')
                    lines.append('import "./.next/types/routes.d.ts";')
                    if strict:
                        lines += ['import "./.next/types/cache-life.d.ts";', 'import "./.next/types/validator.ts";']
                        if typed_routes:
                            lines.append('import "./.next/types/link.d.ts";')
                    lines += ['', '// NOTE: This file should not be edited',
                              '// see https://nextjs.org/docs/app/api-reference/config/typescript for more information.']
                    allowed.add("\n".join(lines) + "\n")
    if content not in allowed:
        raise ValueError("HP_DATA_GENERATED_TYPES_CHANGED")
    return hashlib.sha256(raw).hexdigest()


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


def validate_owner_guards(baseline: Path, candidate: Path, order_display: bool = False) -> None:
    routes = OWNER_ROUTES + (("app/api/system/decision-status/route.ts",) if order_display else ())
    for name in routes:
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
    validate_generated_next_types(repo)
    ignored = subprocess.check_output([
        "git", "-C", str(repo), "ls-files", "--others", "--ignored", "--exclude-standard", "--",
        ".", ":(exclude)node_modules", ":(exclude).next", ":(exclude)*.tsbuildinfo", ":(exclude)next-env.d.ts",
    ]).strip()
    if ignored:
        names = ignored.decode("utf-8", errors="replace").splitlines()
        raise ValueError("HP_DATA_UNTRACKED_IGNORED_BUILD_INPUT:" + ",".join(names[:24]))
    raw = subprocess.check_output(["git", "-C", str(repo), "ls-tree", "-rz", "HEAD"])
    result = {}
    for row in raw.split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        result[name.decode("utf-8")] = metadata.decode("ascii")
    return result


def validate_changes(before: dict[str, str], after: dict[str, str], order_display: bool = False) -> list[str]:
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    allowed = DATA_FILES | ORDER_DISPLAY_FILES if order_display else DATA_FILES
    refused = [name for name in changed if name not in allowed]
    if refused:
        raise ValueError("HP_DATA_OUT_OF_SCOPE_CHANGE:" + ",".join(refused))
    return changed


def create_manifest(baseline: Path, candidate: Path, previous_sha: str, target_sha: str, order_display: bool = False) -> dict:
    before, after = tree(baseline, previous_sha), tree(candidate, target_sha)
    decision_display = order_display and previous_sha == DECISION_DISPLAY_BASELINE
    fanfare_display = order_display and previous_sha == FANFARE_BASELINE
    history_detail = order_display and previous_sha == HISTORY_DETAIL_BASELINE
    v4_bt = order_display and previous_sha == V4_BT_BASELINE
    v4_native_bt = order_display and previous_sha == V4_NATIVE_BT_BASELINE
    v4_delete_bt = order_display and previous_sha == V4_DELETE_BT_BASELINE
    if v4_delete_bt:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if set(changed) != V4_DELETE_BT_FILES:
            raise ValueError("HP_V4_DELETE_BT_OUT_OF_SCOPE_CHANGE:" + ",".join(changed))
    elif v4_native_bt:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if set(changed) != V4_NATIVE_BT_FILES:
            raise ValueError("HP_V4_NATIVE_BT_OUT_OF_SCOPE_CHANGE:" + ",".join(changed))
    elif v4_bt:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if set(changed) != V4_BT_FILES:
            raise ValueError("HP_V4_BT_OUT_OF_SCOPE_CHANGE:" + ",".join(changed))
    elif history_detail:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if set(changed) != HISTORY_DETAIL_FILES:
            raise ValueError("HP_HISTORY_DETAIL_OUT_OF_SCOPE_CHANGE:" + ",".join(changed))
        for name in ("app/api/system/fet-gates/route.ts", "app/api/system/hype-status/route.ts"):
            gate = re.compile(r"if\s*\(!requestHasSignedOwnerSession\(req\)\)[\s\S]+?status:\s*401")
            old_gate = gate.search((baseline / name).read_text(encoding="utf-8"))
            new_gate = gate.search((candidate / name).read_text(encoding="utf-8"))
            if not old_gate or not new_gate or old_gate.group() != new_gate.group():
                raise ValueError("HP_HISTORY_DETAIL_OWNER_GUARD_CHANGED:" + name)
    elif fanfare_display:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if set(changed) != FANFARE_FILES:
            raise ValueError("HP_FANFARE_OUT_OF_SCOPE_CHANGE:" + ",".join(changed))
        if hashlib.sha256((candidate / FANFARE_ASSET).read_bytes()).hexdigest() != FANFARE_ASSET_SHA256:
            raise ValueError("HP_FANFARE_ASSET_MISMATCH")
    elif decision_display:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if any(name not in DECISION_DISPLAY_FILES for name in changed):
            raise ValueError("HP_DECISION_DISPLAY_OUT_OF_SCOPE_CHANGE:" + ",".join(changed))
    else:
        changed = validate_changes(before, after, order_display)
    validate_owner_guards(baseline, candidate, order_display)
    if order_display:
        # The small presentation diff changes labels and the status type.
        # Keep all three components' CSS classes and JSX element structure.
        signatures = [
            r'className=(?:"[^"]*"|\{[^\n]*?\})',
            r'</?[A-Z][A-Za-z]*\b|</?(?:div|span|main|section|header|article|p|h[1-3])\b',
        ]
        components = set() if v4_bt or v4_native_bt or v4_delete_bt else HISTORY_DETAIL_COMPONENTS if history_detail else {"components/layout/TopBar.tsx"} if fanfare_display else (
            DECISION_DISPLAY_COMPONENTS if decision_display else ORDER_DISPLAY_COMPONENTS
        )
        for name in components:
            old = (baseline / name).read_text(encoding="utf-8")
            new = (candidate / name).read_text(encoding="utf-8")
            if any(re.findall(pattern, old) != re.findall(pattern, new) for pattern in signatures):
                raise ValueError("HP_ORDER_DISPLAY_LAYOUT_CHANGED:" + name)
    protected = {name: value for name, value in before.items() if name not in changed}
    digest = hashlib.sha256(json.dumps(protected, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "schema": "disdex-hp-order-display-source/v1" if order_display else "disdex-hp-data-only-source/v1",
        "previousSha": previous_sha,
        "targetSha": target_sha,
        "changedPaths": changed,
        "frontendUnchanged": not order_display,
        "layoutUnchanged": True,
        "authenticationSourceUnchanged": True,
        "ownerSessionGuardsUnchanged": True,
        "tradingSourceUnchanged": True,
        "protectedSourceSha256": digest,
        "generatedNextTypeDeclarationsSha256": validate_generated_next_types(candidate),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--previous-sha", required=True)
    parser.add_argument("--target-sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--order-display", action="store_true")
    args = parser.parse_args()
    manifest = create_manifest(args.baseline, args.candidate, args.previous_sha, args.target_sha, args.order_display)
    args.output.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
