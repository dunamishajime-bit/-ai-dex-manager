#!/usr/bin/env python3
"""Fail-closed Runner-scoped order-enable transaction.

This helper is deliberately separate from the existing HYPE H48 path.  It
creates a permit for exactly one Runner/SHA/plan/scope while the canonical
GLOBAL HOLD remains active.  The module is also usable as a pure validation
library by the non-production regression tests; all filesystem and systemd
mutations are kept behind the explicit ``--execute`` mode.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Callable


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

REPO = "dunamishajime-bit/-ai-dex-manager"
DEPLOYMENT_TARGET = "professional-dismanager.net"
OWNER = "dunamishajime-bit"
PERMIT_SCHEMA = "disdex-runner-scoped-order-permit/v1"
PERMIT_POLICY = "STABLE4_SCOPED_HOLD_BYPASS"
PERMIT_OPERATOR = "disdex-runner-scoped-order-enable"
HOLD_OPERATOR = "disdex-stable4-formal-owner-hold"
HOLD_STRATEGY = "STABLE4_H48_CUTOVER"
HOLD_REASON = "STABLE4_RESEARCH_ROLLOUT:e0e4f1d8f22b62e9410188ef6e590a20e31f760f"
HOLD_PATH = Path("/var/lib/disdex/shared/kill-switch.json")
PERMIT_ROOT = Path("/etc/disdex/runner-order-enable")
RELEASE_ROOT = Path("/home/deploy/disdex-trading/releases")
COMMON_MODULE = "lib/disdex-shared-kill-switch.ts"
RUNNER_PERMIT_MODULE_NAME = "runner-order-permit.ts"
OVERLAY_ROOT = Path("/var/lib/disdex/runner-order-enable")
EXECUTION_LOCK = Path("/var/lib/disdex/unified-deploy/deployment-execution.lock")
RECEIPT_ROOT = Path("/var/lib/disdex/unified-deploy/receipts")
ACK = "I_ACK_REAL_MONEY_LIVE_ACTIVATION"
V4_EXECUTION_STATE = Path("/var/lib/disdex/v12-v4/orders.json")
FET_EXECUTION_STATE = Path("/var/lib/disdex/fet-brk48-residual/state.json")
IDLE_EXECUTION_STATE = Path("/var/lib/disdex/idle-priority/state.json")
IDLE_RESIDUAL_STATE = Path("/var/lib/disdex/idle-priority/residual-long-state.json")
PENDING_EXPOSURE = Path("/var/lib/disdex/shared/pending-exposure.json")
ACCOUNT_ORDER_LOCK = Path("/var/lib/disdex/shared/account-order.lock")
# V4's durable orders ledger is larger than the generic control-file bound.
# Keep the exception narrow and bounded to this exact state path.
V4_STATE_LINEAGE_MAX_BYTES = 3_000_000
# Matches lib/idle-residual-long-state.ts.  A stale flat residual state may be
# refreshed only after a fresh signed flat GET and while the Runner is stopped.
IDLE_RESIDUAL_STATE_MAX_AGE_MS = 3 * 60 * 60 * 1000
IDLE_RESIDUAL_STATE_CLOCK_SKEW_MS = 60_000
RUNTIME_ENV_DIR = Path("/etc/disdex/current-runtime")
BASE_ENV_FILES = (
    Path("/etc/disdex/disdex-v13d-v11eq-v96.env"),
    Path("/etc/disdex/disdex-v12-pengu-v2-v52.env"),
    Path("/etc/disdex/disdex-quality102-causal-v1.env"),
    Path("/etc/disdex/disdex-v12-v4.env"),
)

# One Owner approval may cover exactly these six Runner permits.  HYPE is
# intentionally excluded because it has the independent H48 certificate path.
BUNDLE_OPERATION = "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
BUNDLE_SCOPE = "STABLE4_SCOPED_RUNNERS"
BUNDLE_SOURCE_SHA = "8de75d21b838e495af70744f6381717ba5048292"
BUNDLE_PLAN_SHA256 = "f7ae5e18b571220d011178faa59333a91e994e975a11d3f51a7604fd9773cf75"
# The bundle plan binds the Root executor revision as well as the trading
# release.  Updating the executor contract therefore produces a new exact
# plan/approval instead of silently reusing an older monitor-only request.
BUNDLE_CONTRACT_REVISION = "d1d7fd0744114e9790ef19019e371bd24c68a60759289b3d61531ecc39ee9a07"
BUNDLE_OPERATOR_TARGET = "DD1296_FINAL_ALLIN_10BPS"
# The monitor cutover deliberately leaves the canonical operator artifact
# untouched.  The scoped bundle uses four private, root-owned artifacts so a
# six-runner activation never grants HYPE (which has its own H48 contract).
BUNDLE_ACTIVATION_PATHS = {
    "global": Path("/var/lib/disdex/shared/operator-activation/stable4-bundle-global.json"),
    "v4": Path("/var/lib/disdex/shared/operator-activation/stable4-bundle-v4.json"),
    "q102": Path("/var/lib/disdex/shared/operator-activation/stable4-bundle-q102.json"),
    "v52": Path("/var/lib/disdex/shared/operator-activation/stable4-bundle-v52.json"),
}
BUNDLE_ACTIVATION_GROUP = {
    "V12_V4": "v4",
    "PENGU_V8": "global",
    "QUALITY102_CAUSAL_V1": "q102",
    "V52": "v52",
    "FET_BRK48_RESIDUAL": "global",
    "IDLE_PRIORITY_SHORT": "global",
}
BUNDLE_ACTIVATION_TARGET = {
    "v4": "V12_V4_V2_M150_D05_CORE_NATIVE",
    "global": BUNDLE_OPERATOR_TARGET,
    "q102": BUNDLE_OPERATOR_TARGET,
    "v52": BUNDLE_OPERATOR_TARGET,
}

# These are the immutable Runner pins audited immediately before this
# implementation.  A new release must update this map and its Owner-approved
# plan hash; arbitrary SHA/plan combinations are rejected by preflight.
PINNED_SOURCE_BY_RUNNER = {
    "V12_V4": BUNDLE_SOURCE_SHA,
    "PENGU_V8": BUNDLE_SOURCE_SHA,
    "QUALITY102_CAUSAL_V1": BUNDLE_SOURCE_SHA,
    "V52": BUNDLE_SOURCE_SHA,
    "FET_BRK48_RESIDUAL": BUNDLE_SOURCE_SHA,
    "IDLE_PRIORITY_SHORT": BUNDLE_SOURCE_SHA,
}
PINNED_PLAN_BY_RUNNER = {
    "V12_V4": "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93",
    "PENGU_V8": "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93",
    "QUALITY102_CAUSAL_V1": "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93",
    "V52": "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93",
    "FET_BRK48_RESIDUAL": "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93",
    "IDLE_PRIORITY_SHORT": "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93",
}

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
RUN_ID_RE = re.compile(r"^[0-9]{1,20}$")

# HYPE intentionally does not appear here.  Its H48 certificate/permit path is
# independently reviewed and must remain the only exception to this contract.
RUNNER_SPECS: dict[str, dict[str, str]] = {
    "V12_V4": {
        "scope": "V12_V4",
        "operation": "V12_V4_SCOPED_ORDER_ENABLE",
        "unit_template": "disdex-v12-v4@{sha}.service",
    },
    "PENGU_V8": {
        "scope": "PENGU_V8",
        "operation": "PENGU_V8_SCOPED_ORDER_ENABLE",
        "unit_template": "disdex-pengu-dual-ls-v2@{sha}.service",
    },
    "QUALITY102_CAUSAL_V1": {
        "scope": "QUALITY102_CAUSAL_V1",
        "operation": "QUALITY102_CAUSAL_V1_SCOPED_ORDER_ENABLE",
        "unit_template": "disdex-quality102-causal-v1@{sha}.service",
    },
    "V52": {
        "scope": "V52",
        "operation": "V52_SCOPED_ORDER_ENABLE",
        "unit_template": "disdex-v52-aster-only@{sha}.service",
    },
    "FET_BRK48_RESIDUAL": {
        "scope": "FET_BRK48_RESIDUAL",
        "operation": "FET_BRK48_RESIDUAL_SCOPED_ORDER_ENABLE",
        "unit_template": "disdex-fet-brk48@{sha}.service",
    },
    "IDLE_PRIORITY_SHORT": {
        "scope": "IDLE_PRIORITY_SHORT",
        "operation": "IDLE_PRIORITY_SHORT_SCOPED_ORDER_ENABLE",
        "unit_template": "disdex-idle-priority-short@{sha}.service",
    },
}

BUNDLE_ENTRIES: tuple[dict[str, str], ...] = (
    {"runner": "FET_BRK48_RESIDUAL", "sourceSha": BUNDLE_SOURCE_SHA,
     "planSha256": PINNED_PLAN_BY_RUNNER["FET_BRK48_RESIDUAL"],
     "scope": "FET_BRK48_RESIDUAL", "operation": "FET_BRK48_RESIDUAL_SCOPED_ORDER_ENABLE",
     "unitTemplate": "disdex-fet-brk48@{sha}.service"},
    {"runner": "IDLE_PRIORITY_SHORT", "sourceSha": BUNDLE_SOURCE_SHA,
     "planSha256": PINNED_PLAN_BY_RUNNER["IDLE_PRIORITY_SHORT"],
     "scope": "IDLE_PRIORITY_SHORT", "operation": "IDLE_PRIORITY_SHORT_SCOPED_ORDER_ENABLE",
     "unitTemplate": "disdex-idle-priority-short@{sha}.service"},
    {"runner": "PENGU_V8", "sourceSha": BUNDLE_SOURCE_SHA,
     "planSha256": PINNED_PLAN_BY_RUNNER["PENGU_V8"],
     "scope": "PENGU_V8", "operation": "PENGU_V8_SCOPED_ORDER_ENABLE",
     "unitTemplate": "disdex-pengu-dual-ls-v2@{sha}.service"},
    {"runner": "QUALITY102_CAUSAL_V1", "sourceSha": BUNDLE_SOURCE_SHA,
     "planSha256": PINNED_PLAN_BY_RUNNER["QUALITY102_CAUSAL_V1"],
     "scope": "QUALITY102_CAUSAL_V1", "operation": "QUALITY102_CAUSAL_V1_SCOPED_ORDER_ENABLE",
     "unitTemplate": "disdex-quality102-causal-v1@{sha}.service"},
    {"runner": "V12_V4", "sourceSha": BUNDLE_SOURCE_SHA,
     "planSha256": PINNED_PLAN_BY_RUNNER["V12_V4"],
     "scope": "V12_V4", "operation": "V12_V4_SCOPED_ORDER_ENABLE",
     "unitTemplate": "disdex-v12-v4@{sha}.service"},
    {"runner": "V52", "sourceSha": BUNDLE_SOURCE_SHA,
     "planSha256": PINNED_PLAN_BY_RUNNER["V52"],
     "scope": "V52", "operation": "V52_SCOPED_ORDER_ENABLE",
     "unitTemplate": "disdex-v52-aster-only@{sha}.service"},
)


def require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def canonical(value: object) -> bytes:
    # The permit validator hashes the exact bytes read from disk.  A trailing
    # newline is intentionally not added so the test and runtime digest rules
    # are identical to the TypeScript consumer.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _runner_spec(runner: str) -> dict[str, str]:
    require(runner in RUNNER_SPECS, "RUNNER_NOT_SUPPORTED")
    return RUNNER_SPECS[runner]


def validate_global_hold(value: object, *, source_sha: str, now_ms: int) -> None:
    require(isinstance(value, dict), "GLOBAL_HOLD_NOT_OBJECT")
    require(value.get("active") is True, "GLOBAL_HOLD_NOT_ACTIVE")
    require(value.get("action") == "HOLD_PROTECTED", "GLOBAL_HOLD_ACTION_INVALID")
    require(value.get("scope") == "GLOBAL", "GLOBAL_HOLD_SCOPE_INVALID")
    require(value.get("operator") == HOLD_OPERATOR and value.get("strategyId") == HOLD_STRATEGY,
            "GLOBAL_HOLD_OWNER_INVALID")
    require(value.get("reason") == HOLD_REASON,
            "GLOBAL_HOLD_REASON_INVALID")
    require(type(now_ms) is int and now_ms > 0, "CLOCK_INVALID")


def validate_approval_record(
    row: object,
    *,
    runner: str,
    source_sha: str,
    plan_sha256: str,
    scope: str,
    operation: str,
    approval_id: str,
    run_id: str,
    now_ms: int,
) -> dict[str, Any]:
    """Validate one exact, already-redeemed Owner approval.

    No broad ``ALL_RUNNERS`` approval is accepted here.  The redemption run id
    is part of the binding so a token from another workflow run cannot be
    replayed for a different Runner.
    """
    spec = _runner_spec(runner)
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    require(SHA256_RE.fullmatch(plan_sha256) is not None, "PLAN_SHA256_INVALID")
    require(scope == spec["scope"] and operation == spec["operation"], "RUNNER_SCOPE_OPERATION_INVALID")
    require(UUID_RE.fullmatch(approval_id) is not None, "APPROVAL_ID_INVALID")
    require(RUN_ID_RE.fullmatch(run_id) is not None, "RUN_ID_INVALID")
    require(isinstance(row, dict), "APPROVAL_RECORD_INVALID")
    require(row.get("id") == approval_id, "APPROVAL_ID_MISMATCH")
    for key, expected in (
        ("operation", operation),
        ("scope", scope),
        ("targetSha", source_sha),
        ("planSha256", plan_sha256),
        ("requestActor", OWNER),
        ("ordersEnabled", True),
        ("status", "REDEEMED"),
        ("redeemedByRunId", run_id),
    ):
        require(row.get(key) == expected, "APPROVAL_" + key.upper() + "_MISMATCH")
    created, approved, redeemed, expires = (row.get(k) for k in ("createdAt", "approvedAt", "redeemedAt", "requestExpiresAt"))
    require(all(type(x) is int and x > 0 for x in (created, approved, redeemed, now_ms)),
            "APPROVAL_TIMELINE_INVALID")
    require(created <= approved <= redeemed <= now_ms + 30_000, "APPROVAL_TIMELINE_INVALID")
    require(type(expires) is int and approved <= expires, "APPROVAL_TIMELINE_INVALID")
    return row


def validate_bundle_approval_record(
    row: object,
    *,
    approval_id: str,
    run_id: str,
    now_ms: int,
) -> dict[str, Any]:
    """Validate the single Owner approval backing all six child permits."""
    require(UUID_RE.fullmatch(approval_id) is not None, "APPROVAL_ID_INVALID")
    require(RUN_ID_RE.fullmatch(run_id) is not None, "RUN_ID_INVALID")
    require(isinstance(row, dict), "APPROVAL_RECORD_INVALID")
    require(row.get("id") == approval_id, "APPROVAL_ID_MISMATCH")
    for key, expected in (
        ("operation", BUNDLE_OPERATION),
        ("scope", BUNDLE_SCOPE),
        ("targetSha", BUNDLE_SOURCE_SHA),
        ("planSha256", BUNDLE_PLAN_SHA256),
        ("requestActor", OWNER),
        ("ordersEnabled", True),
        ("status", "REDEEMED"),
        ("redeemedByRunId", run_id),
    ):
        require(row.get(key) == expected, "BUNDLE_APPROVAL_" + key.upper() + "_MISMATCH")
    created, approved, redeemed, expires = (row.get(k) for k in ("createdAt", "approvedAt", "redeemedAt", "requestExpiresAt"))
    require(all(type(x) is int and x > 0 for x in (created, approved, redeemed, now_ms)),
            "APPROVAL_TIMELINE_INVALID")
    require(created <= approved <= redeemed <= now_ms + 30_000, "APPROVAL_TIMELINE_INVALID")
    require(type(expires) is int and approved <= expires, "APPROVAL_TIMELINE_INVALID")
    return row


def build_runner_permit(
    *,
    approval_record: dict[str, Any],
    runner: str,
    source_sha: str,
    plan_sha256: str,
    scope: str,
    operation: str,
    kill_switch: dict[str, Any],
    kill_switch_sha256: str,
    nonce_sha256: str,
    issued_at: int,
    expires_at: int,
) -> dict[str, Any]:
    spec = _runner_spec(runner)
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    require(SHA256_RE.fullmatch(plan_sha256) is not None, "PLAN_SHA256_INVALID")
    require(SHA256_RE.fullmatch(kill_switch_sha256) is not None, "KILL_DIGEST_INVALID")
    require(SHA256_RE.fullmatch(nonce_sha256) is not None, "NONCE_DIGEST_INVALID")
    require(scope == spec["scope"] and operation == spec["operation"], "RUNNER_SCOPE_OPERATION_INVALID")
    require(approval_record.get("id") and UUID_RE.fullmatch(str(approval_record["id"])), "APPROVAL_ID_INVALID")
    require(approval_record.get("ordersEnabled") is True, "APPROVAL_ORDERS_DISABLED")
    validate_global_hold(kill_switch, source_sha=source_sha, now_ms=issued_at)
    require(type(issued_at) is int and type(expires_at) is int and issued_at > 0 and expires_at > issued_at,
            "PERMIT_TIME_INVALID")
    require(expires_at - issued_at <= 30 * 86_400_000, "PERMIT_LIFETIME_TOO_LONG")
    return {
        "schema": PERMIT_SCHEMA,
        "approvedSha": source_sha,
        "planSha256": plan_sha256,
        "deploymentTarget": DEPLOYMENT_TARGET,
        "operation": operation,
        "scope": scope,
        "runner": runner,
        "policy": PERMIT_POLICY,
        "ordersEnabled": True,
        "killSwitchPath": str(HOLD_PATH),
        "killSwitchSha256": kill_switch_sha256,
        "approvalId": approval_record["id"],
        "approvalNonceSha256": nonce_sha256,
        "issuedAt": issued_at,
        "expiresAt": expires_at,
        "operator": PERMIT_OPERATOR,
        "ordersSent": 0,
        "cancelsSent": 0,
        "positionChangesSent": 0,
    }


def validate_runner_permit(
    value: object,
    *,
    runner: str,
    source_sha: str,
    plan_sha256: str,
    scope: str,
    operation: str,
    approval_id: str,
    kill_switch: dict[str, Any],
    kill_switch_sha256: str,
    now_ms: int,
) -> dict[str, Any]:
    spec = _runner_spec(runner)
    require(isinstance(value, dict), "PERMIT_NOT_OBJECT")
    fields = {
        "schema", "approvedSha", "planSha256", "deploymentTarget", "operation", "scope", "runner", "policy",
        "ordersEnabled", "killSwitchPath", "killSwitchSha256", "approvalId", "approvalNonceSha256",
        "issuedAt", "expiresAt", "operator", "ordersSent", "cancelsSent", "positionChangesSent",
    }
    require(set(value) == fields, "PERMIT_FIELDS_INVALID")
    require(value.get("schema") == PERMIT_SCHEMA and value.get("approvedSha") == source_sha,
            "PERMIT_SOURCE_INVALID")
    require(value.get("planSha256") == plan_sha256 and value.get("deploymentTarget") == DEPLOYMENT_TARGET,
            "PERMIT_PLAN_INVALID")
    require(value.get("runner") == runner and value.get("scope") == scope == spec["scope"],
            "PERMIT_SCOPE_INVALID")
    require(value.get("operation") == operation == spec["operation"], "PERMIT_OPERATION_INVALID")
    require(value.get("policy") == PERMIT_POLICY and value.get("ordersEnabled") is True
            and value.get("operator") == PERMIT_OPERATOR, "PERMIT_POLICY_INVALID")
    require(value.get("killSwitchPath") == str(HOLD_PATH) and value.get("killSwitchSha256") == kill_switch_sha256
            and SHA256_RE.fullmatch(str(kill_switch_sha256)), "PERMIT_KILL_BINDING_INVALID")
    require(value.get("approvalId") == approval_id and UUID_RE.fullmatch(str(approval_id)),
            "PERMIT_APPROVAL_BINDING_INVALID")
    require(SHA256_RE.fullmatch(str(value.get("approvalNonceSha256"))), "PERMIT_NONCE_INVALID")
    issued, expires = value.get("issuedAt"), value.get("expiresAt")
    require(type(issued) is int and type(expires) is int and type(now_ms) is int and issued > 0
            and issued <= now_ms < expires, "PERMIT_TIME_INVALID")
    require(expires - issued <= 30 * 86_400_000, "PERMIT_LIFETIME_INVALID")
    require(value.get("ordersSent") == value.get("cancelsSent") == value.get("positionChangesSent") == 0,
            "PERMIT_MUTATION_COUNTER")
    validate_global_hold(kill_switch, source_sha=source_sha, now_ms=now_ms)
    return value


def build_common_kill_switch_overlay(base: bytes, *, runner: str, permit_module_path: str) -> bytes:
    """Build a runner-only overlay for the common kill-switch module.

    The function patches only the entry assertion.  When the canonical GLOBAL
    HOLD is active, a valid permit for the exact runtime Runner may pass; every
    other Runner still receives the original ``SHARED_KILL_SWITCH_ACTIVE``
    failure.  The HYPE module is intentionally rejected because HYPE has a
    separate H48 certificate contract.
    """
    spec = _runner_spec(runner)
    require(runner != "HYPE_TREND_LONG", "HYPE_MUST_USE_H48_GATE")
    require(permit_module_path and not any(ch in permit_module_path for ch in ("\r", "\n", '"')),
            "PERMIT_MODULE_PATH_INVALID")
    text = base.decode("utf-8")
    if "hasValidRunnerOrderPermit" not in text:
        import_anchor = re.search(r"^import [^\n]*;\r?\n", text, flags=re.MULTILINE)
        import_line = f'import {{ hasValidRunnerOrderPermit }} from "{permit_module_path}";\n'
        if import_anchor:
            end = import_anchor.end()
            text = text[:end] + import_line + text[end:]
        else:
            text = import_line + text

    anchor = "export async function assertSharedKillSwitchAllowsNewEntry"
    start = text.find(anchor)
    require(start >= 0, "KILL_SWITCH_FUNCTION_NOT_FOUND")
    brace = _function_body_opening(text, start)
    require(brace >= 0, "KILL_SWITCH_FUNCTION_OPEN_NOT_FOUND")
    end = _matching_brace(text, brace)
    old_function = text[start:end + 1]
    has_options = "options:" in old_function or "SharedKillSwitchConsumer" in old_function
    signature = (
        "export async function assertSharedKillSwitchAllowsNewEntry(env: NodeJS.ProcessEnv = process.env, "
        "options: { consumer?: SharedKillSwitchConsumer } = {} )"
        if has_options else
        "export async function assertSharedKillSwitchAllowsNewEntry(env: NodeJS.ProcessEnv = process.env)"
    )
    scoped_v52 = (
        '  const scopedV52Hold = options.consumer === "V4_CRYPTO" && isV52ReferenceOnlyHold(state);\n'
        if has_options else ""
    )
    allow_expression = "!scopedV52Hold && !scopedPermit" if has_options else "!scopedPermit"
    replacement = (
        f"{signature} {{\n"
        "  const state = await readSharedKillSwitch(env);\n"
        f"  const scopedPermit = state.active && await hasValidRunnerOrderPermit({{\n"
        f'    runtimeSha: env.DISDEX_RUNNER_ORDER_SOURCE_SHA || "",\n'
        f'    runner: "{runner}",\n'
        f'    scope: "{spec["scope"]}",\n'
        f'    operation: "{spec["operation"]}",\n'
        '    planSha256: env.DISDEX_RUNNER_ORDER_PLAN_SHA256 || "",\n'
        '    approvalId: env.DISDEX_RUNNER_ORDER_APPROVAL_ID || "",\n'
        '    permitPath: env.DISDEX_RUNNER_ORDER_PERMIT_PATH || "",\n'
        '    killSwitchPath: state.sourcePath || "/var/lib/disdex/shared/kill-switch.json",\n'
        "    now: Date.now(),\n"
        "  });\n"
        f"{scoped_v52}"
        f'  if (state.active && {allow_expression}) throw new Error(`SHARED_KILL_SWITCH_ACTIVE:${{state.reason || "UNSPECIFIED"}}`);\n'
        "  return state;\n"
        "}"
    )
    return (text[:start] + replacement + text[end + 1:]).encode("utf-8")


def _function_body_opening(text: str, start: int) -> int:
    """Find a function body brace while skipping parameter type braces."""
    paren_depth = 0
    quote: str | None = None
    escaped = False
    line_comment = False
    block_comment = False
    i = start
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if line_comment:
            if ch == "\n":
                line_comment = False
            i += 1
            continue
        if block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                i += 2
                continue
            i += 1
            continue
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            block_comment = True
            i += 2
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth -= 1
        elif ch == "{" and paren_depth == 0:
            return i
        i += 1
    return -1
def _matching_brace(text: str, opening: int) -> int:
    depth = 0
    quote: str | None = None
    escaped = False
    line_comment = False
    block_comment = False
    i = opening
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if line_comment:
            if ch == "\n":
                line_comment = False
            i += 1
            continue
        if block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                i += 2
                continue
            i += 1
            continue
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            block_comment = True
            i += 2
            continue
        if ch in ('"', "'", "`"):
            quote = ch
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("KILL_SWITCH_FUNCTION_UNBALANCED")


def permit_path(runner: str, source_sha: str) -> Path:
    _runner_spec(runner)
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    return PERMIT_ROOT / runner / (source_sha + ".order-enable.json")


def overlay_dir(runner: str, source_sha: str) -> Path:
    _runner_spec(runner)
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    return OVERLAY_ROOT / runner / source_sha


def build_env(*, runner: str, source_sha: str, plan_sha256: str, approval_id: str, permit: Path) -> bytes:
    _runner_spec(runner)
    require(SHA_RE.fullmatch(source_sha) is not None and SHA256_RE.fullmatch(plan_sha256), "ENV_IDENTITY_INVALID")
    require(UUID_RE.fullmatch(approval_id) is not None, "APPROVAL_ID_INVALID")
    return (
        f"DISDEX_RUNNER_ORDER_SOURCE_SHA={source_sha}\n"
        f"DISDEX_RUNNER_ORDER_PLAN_SHA256={plan_sha256}\n"
        f"DISDEX_RUNNER_ORDER_APPROVAL_ID={approval_id}\n"
        f"DISDEX_RUNNER_ORDER_PERMIT_PATH={permit}\n"
    ).encode("ascii")


def build_dropin(*, unit: str, overlay_source: Path, base_target: Path, env_file: Path) -> bytes:
    require(unit.endswith(".service"), "UNIT_INVALID")
    return (
        "[Service]\n"
        "# Runner-scoped permit overlay; canonical GLOBAL HOLD remains active.\n"
        f"BindReadOnlyPaths={overlay_source}:{base_target}\n"
        f"EnvironmentFile={env_file}\n"
    ).encode("utf-8")


def _activation_path_for_runner(runner: str) -> Path:
    group = BUNDLE_ACTIVATION_GROUP.get(runner)
    require(group in BUNDLE_ACTIVATION_PATHS, "BUNDLE_ACTIVATION_GROUP_INVALID:" + runner)
    return BUNDLE_ACTIVATION_PATHS[group]


def _live_runner_command(runner: str, release: Path) -> str:
    """Return the production entry point, never a monitor/shadow command."""
    node = release / "node_modules/.bin/tsx"
    if runner == "V12_V4":
        return f"{node} {release}/scripts/v12-v4-production-runner.ts --daemon"
    if runner == "PENGU_V8":
        return f"{node} {release}/scripts/disdex-pengu-dual-ls-v2-live-runner.ts --daemon"
    if runner == "QUALITY102_CAUSAL_V1":
        return f"{node} {release}/scripts/disdex-quality102-causal-v1-live-runner.ts --daemon"
    if runner == "V52":
        # Use the immutable release virtualenv used by the canonical live
        # wiring.  The system interpreter is intentionally not used: it can
        # lack the pinned venue/signature dependencies and would make the
        # source SHA claim meaningless at runtime.
        return f"{release}/.venv2/bin/python {release}/scripts/disdex_v52_aster_only_live_engine.py --mode live --daemon"
    if runner == "FET_BRK48_RESIDUAL":
        return f"{node} {release}/scripts/disdex-fet-brk48-live-runner.ts --daemon"
    if runner == "IDLE_PRIORITY_SHORT":
        return f"{node} {release}/scripts/disdex-idle-priority-short-live-runner.ts --daemon"
    raise ValueError("RUNNER_LIVE_COMMAND_UNSUPPORTED:" + runner)


def _live_runner_environment(runner: str, source_sha: str, activation_path: Path) -> dict[str, str]:
    """Only the canonical live flags are allowed in the activation overlay."""
    common = {
        "DISDEX_RELEASE_SHA": source_sha,
        "DISDEX_RUNTIME_SHA": source_sha,
        "DISDEX_RUNTIME_COMMIT_SHA": source_sha,
        "DISDEX_OPERATOR_ACTIVATION_PATH": str(activation_path),
        "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH": "/var/lib/disdex/shared/aster-rate-budget.json",
        "DISDEX_SHARED_KILL_SWITCH_FILE": str(HOLD_PATH),
        "DISDEX_V13D_V11EQ_V96_KILL_SWITCH_FILE": str(HOLD_PATH),
        "DISDEX_V52_ASTER_ONLY_KILL_SWITCH_FILE": str(HOLD_PATH),
        "DISDEX_V96_KILL_SWITCH_FILE": str(HOLD_PATH),
        "PENGU_DUAL_LS_V2_KILL_SWITCH_FILE": str(HOLD_PATH),
        "QUALITY102_CAUSAL_V1_KILL_SWITCH_FILE": str(HOLD_PATH),
        "DISDEX_SHARED_CRYPTO_MAX_DAILY_LOSS_PCT": "7.5",
        "DISDEX_SHARED_CRYPTO_DAILY_LOSS_PCT": "7.5",
        "DISDEX_PORTFOLIO_DD_GOVERNOR_PATH": "/var/lib/disdex/shared/portfolio-dd-governor.json",
        "DISDEX_PENDING_EXPOSURE_REGISTRY_PATH": "/var/lib/disdex/shared/pending-exposure.json",
        "DISDEX_KILL_SWITCH_RECOVERY_GRACE_MS": "600000",
        "CRYPTO_GROSS_CAP": "3.0",
        "STOCK_GROSS_CAP": "4.0",
        "TOTAL_GROSS_CAP": "4.25",
    }
    if runner == "V12_V4":
        return {
            **common,
            "STRICT_PORTFOLIO_PLANNER_ACTIVE": "true",
            "V12_BASE_GROSS_CAP": "2.0",
            "V12_DYNAMIC_GROSS_CAP": "2.0",
            "V12_GROSS_CAP": "2.0",
            "V12_LIVE_COMMIT_SHA": source_sha,
            "V12_LIVE_ACK": source_sha,
            "V12_V4_OPERATION_MODE": "CERTIFIED",
            "V12_V4_ORDERS_ENABLED": "true",
            "V12_V4_LIVE_ACK": source_sha,
            "V12_V4_HEALTH_STATE_PATH": "/var/lib/disdex/v12-v4/heartbeat.json",
            "DISDEX_ACCOUNT_LOCK_PATH": "/var/lib/disdex/shared/account-order.lock",
        }
    if runner == "PENGU_V8":
        return {
            **common,
            "STRICT_PORTFOLIO_PLANNER_ACTIVE": "true",
            "V12_BASE_GROSS_CAP": "2.0",
            "V12_DYNAMIC_GROSS_CAP": "2.0",
            "V12_GROSS_CAP": "2.0",
            "PENGU_GROSS_CAP": "1.0",
            "PENGU_DUAL_LS_V2_MODE": "LIVE",
            "PENGU_DUAL_LS_V2_ENABLED": "true",
            "PENGU_DUAL_LS_V2_LIVE_TRADING_ENABLED": "true",
            "PENGU_DUAL_LS_V2_LIVE_EXECUTION_ENABLED": "true",
            "PENGU_DUAL_LS_V2_MAX_GROSS": "1.0",
            "PENGU_DUAL_LS_V2_PORTFOLIO_GROSS_CAP": "3.0",
            "PENGU_DUAL_LS_V2_MAX_DAILY_LOSS_PCT": "7.5",
            "PENGU_DUAL_LS_V2_STATE_DIR": "/var/lib/disdex/pengu-dual-ls-v2",
            "PENGU_DUAL_LS_V2_STATE_PATH": "/var/lib/disdex/pengu-dual-ls-v2/runner-live.json",
            "PENGU_DUAL_LS_V2_KILL_SWITCH_FILE": str(HOLD_PATH),
            "DISDEX_ACCOUNT_LOCK_PATH": "/var/lib/disdex/shared/account-order.lock",
        }
    if runner == "QUALITY102_CAUSAL_V1":
        return {
            **common,
            "STRICT_PORTFOLIO_PLANNER_ACTIVE": "true",
            "V12_BASE_GROSS_CAP": "2.0",
            "V12_DYNAMIC_GROSS_CAP": "2.0",
            "V12_GROSS_CAP": "2.0",
            "QUALITY102_CAUSAL_V1_MODE": "LIVE",
            "QUALITY102_CAUSAL_V1_ENABLED": "true",
            "QUALITY102_CAUSAL_V1_LIVE_TRADING_ENABLED": "true",
            "QUALITY102_CAUSAL_V1_LIVE_EXECUTION_ENABLED": "true",
            "QUALITY102_CAUSAL_V1_OPERATOR_ARMED": "true",
            "QUALITY102_CAUSAL_V1_SELECTOR_MODE": "CAUSAL_V4",
            "QUALITY102_CAUSAL_V1_MAX_GROSS": "3.0",
            "QUALITY102_CAUSAL_V1_MAX_DAILY_LOSS_PCT": "7.5",
            "QUALITY102_CAUSAL_V1_LIVE_ACK": source_sha,
            "QUALITY102_Q102_ADOPTED_EXIT_POLICIES_ACK": source_sha,
            "QUALITY102_Q102_PROFIT_FLOOR_ENABLED": "true",
            "QUALITY102_Q102_ADOPTED_EXIT_POLICIES_ENABLED": "true",
            "QUALITY102_CAUSAL_V1_SYMBOLS": "SUIUSDT,SEIUSDT,APTUSDT,ARBUSDT,OPUSDT,ENAUSDT,ONDOUSDT,FILUSDT,TRXUSDT",
            "QUALITY102_CAUSAL_V1_KILL_SWITCH_FILE": str(HOLD_PATH),
            "DISDEX_Q102_RUNTIME_SHA": source_sha,
            "DISDEX_ACCOUNT_LOCK_PATH": "/var/lib/disdex/shared/account-order.lock",
        }
    if runner == "V52":
        return {
            **common,
            "STRICT_PORTFOLIO_PLANNER_ACTIVE": "true",
            "V12_BASE_GROSS_CAP": "2.0",
            "V12_DYNAMIC_GROSS_CAP": "2.0",
            "V12_GROSS_CAP": "2.0",
            "DISDEX_V52_MONITOR_ONLY": "false",
            "DISDEX_V13D_V11EQ_V96_STATE_DIR": "/var/lib/disdex/v52-aster-only",
            "DISDEX_V11EQ_ASTER_ONLY_STATE_DIR": "/var/lib/disdex/v52-aster-only",
            "DISDEX_V52_ASTER_ONLY_LIVE_EXECUTION_ENABLED": "true",
            "DISDEX_MONITOR_NEW_ORDERS_ALLOWED": "true",
            "DISDEX_V52_ASTER_ONLY_LIVE_ACKNOWLEDGEMENT": "I_ACCEPT_REAL_MONEY_V96_V52_ASTER_ONLY",
            "DISDEX_V52_ASTER_ONLY_STATE_DIR": "/var/lib/disdex/v52-aster-only",
            "DISDEX_V52_ASTER_ONLY_STATE_PATH": "/var/lib/disdex/v52-aster-only/runner-live.json",
            "DISDEX_V52_ASTER_ONLY_KILL_SWITCH_FILE": str(HOLD_PATH),
            "DISDEX_V52_CRYPTO_GROSS_CAP": "3.0",
            "DISDEX_V52_STOCK_GROSS_CAP": "4.0",
            "DISDEX_V52_V11_GROSS_CAP": "2.0",
            "DISDEX_V52_V50_GROSS_CAP": "2.0",
            "DISDEX_V52_PORTFOLIO_GROSS_CAP": "4.25",
            "DISDEX_V96_STATE_DIR": "/var/lib/disdex/v52-aster-only",
            "DISDEX_V96_KILL_SWITCH_FILE": str(HOLD_PATH),
            "DISDEX_V13D_V11EQ_V96_KILL_SWITCH_FILE": str(HOLD_PATH),
            "DISDEX_V52_SERVICE_UNIT": f"disdex-v52-aster-only@{source_sha}.service",
        }
    if runner == "FET_BRK48_RESIDUAL":
        return {
            **common,
            "STRICT_PORTFOLIO_PLANNER_ACTIVE": "true",
            "FET_BRK48_LIVE_ENABLED": "true",
            "FET_BRK48_TRAILING_STOP_ENABLED": "true",
            "FET_BRK48_TRAILING_STOP_POLICY": "FET_TRAIL_8P_GIVEBACK_4P",
            "FET_BRK48_STATE_PATH": "/var/lib/disdex/fet-brk48-residual/state.json",
            "DISDEX_TRADE_FILL_NOTIFICATION_ENABLED": "true",
            "DISDEX_TRADE_FILL_NOTIFICATION_MODE": "live",
            "DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH": "/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl",
            "DISDEX_SHARED_CRYPTO_DAILY_RISK_FILE": "/var/lib/disdex/shared/crypto-daily-risk.json",
            "DISDEX_TRADE_FILL_STRATEGY_ID": "FET_BRK48_RESIDUAL",
        }
    if runner == "IDLE_PRIORITY_SHORT":
        return {
            **common,
            "STRICT_PORTFOLIO_PLANNER_ACTIVE": "true",
            "DISDEX_IDLE_PRIORITY_MODE": "LIVE",
            "DISDEX_IDLE_PRIORITY_ENABLED": "true",
            "DISDEX_IDLE_PRIORITY_OPERATOR_ARMED": "true",
            "DISDEX_IDLE_PRIORITY_RUNTIME_SHA": source_sha,
            "DISDEX_IDLE_PRIORITY_PARITY_CERT_PATH": "/var/lib/disdex/shared/idle-priority-parity-cert.json",
            "DISDEX_IDLE_PRIORITY_STATE_PATH": "/var/lib/disdex/idle-priority/state.json",
            "DISDEX_IDLE_PRIORITY_DECISION_PATH": "/var/lib/disdex/idle-priority/decision.json",
            "DISDEX_IDLE_PRIORITY_DECISION_DETAILS_PATH": "/var/lib/disdex/idle-priority/decision-details.json",
            "DISDEX_IDLE_RESIDUAL_LONG_ENABLED": "true",
            "DISDEX_IDLE_RESIDUAL_LONG_OPERATOR_ARMED": "true",
            "DISDEX_IDLE_RESIDUAL_LONG_STATE_PATH": "/var/lib/disdex/idle-priority/residual-long-state.json",
            "DISDEX_IDLE_RESIDUAL_LONG_PARITY_CERT_PATH": "/var/lib/disdex/shared/idle-residual-long-parity-cert.json",
            "DISDEX_IDLE_RESIDUAL_LONG_MAX_SLIPPAGE_BPS": "20",
            "DISDEX_IDLE_PRIORITY_MAX_SLIPPAGE_BPS": "20",
            "DISDEX_TRADE_FILL_NOTIFICATION_ENABLED": "true",
            "DISDEX_TRADE_FILL_NOTIFICATION_MODE": "live",
            "DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH": "/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl",
            "DISDEX_ACCOUNT_LOCK_PATH": "/var/lib/disdex/shared/account-order.lock",
        }
    raise ValueError("RUNNER_LIVE_ENVIRONMENT_UNSUPPORTED:" + runner)


_LIVE_RUNNER_STATE_DIR = {
    "V12_V4": "/var/lib/disdex/v12-v4",
    "PENGU_V8": "/var/lib/disdex/pengu-dual-ls-v2",
    "QUALITY102_CAUSAL_V1": "/var/lib/disdex/quality102-causal-v1",
    "V52": "/var/lib/disdex/v52-aster-only",
    "FET_BRK48_RESIDUAL": "/var/lib/disdex/fet-brk48-residual",
    "IDLE_PRIORITY_SHORT": "/var/lib/disdex/idle-priority",
}


def build_live_dropin(*, unit: str, runner: str, source_sha: str,
                      overlay_source: Path, base_target: Path, env_file: Path) -> bytes:
    """Build the scoped LIVE contract and activation gate atomically.

    The base monitor unit remains untouched.  The later drop-in resets only
    ExecStart and supplies the production entry point plus a root-run
    activation gate.  GLOBAL HOLD, STOP and shared-risk modules are still
    enforced by the permit overlay and the runner itself.
    """
    require(unit.endswith(".service"), "UNIT_INVALID")
    release = RELEASE_ROOT / source_sha
    activation_path = _activation_path_for_runner(runner)
    gate = release / "scripts/ops/root/disdex-live-operator-activation-gate.mjs"
    environment = _live_runner_environment(runner, source_sha, activation_path)
    # Legacy EnvironmentFile entries from the base unit can still contain a
    # previous runtime SHA.  Environment= lines alone are not a sufficient
    # identity boundary because systemd resolves EnvironmentFile values at
    # process creation.  Prefix the actual LIVE entrypoint with the complete
    # immutable environment so the daemon cannot inherit a stale release
    # identity while the monitor unit remains unchanged.
    env_prefix = " ".join(
        f"{key}={shlex.quote(value)}" for key, value in environment.items()
    )
    live_command = f"/usr/bin/env {env_prefix} {_live_runner_command(runner, release)}"
    state_dir = _LIVE_RUNNER_STATE_DIR.get(runner)
    require(state_dir is not None, "RUNNER_LIVE_STATE_DIR_UNSUPPORTED:" + runner)
    lines = [
        "[Service]",
        "# Scoped STABLE4 LIVE contract; GLOBAL HOLD remains active.",
        f"WorkingDirectory={release}",
        f"BindReadOnlyPaths={overlay_source}:{base_target}",
        f"EnvironmentFile={env_file}",
        f"EnvironmentFile=-/etc/disdex/current-runtime/{source_sha}.env",
        f"ExecStartPre=+/usr/bin/test -f {release}/.disdex-release-sha",
        f"ExecStartPre=+/usr/bin/grep -Fxq {source_sha} {release}/.disdex-release-sha",
        f"ExecStartPre=+/usr/bin/node {gate} --release-root {release} --sha {source_sha} --runner {runner} --activation-path {activation_path}",
        f"ReadWritePaths={state_dir} /var/lib/disdex/shared",
    ]
    lines.extend(f"Environment={key}={value}" for key, value in environment.items())
    lines.extend([
        "ExecStart=",
        f"ExecStart={live_command}",
    ])
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_bundle_activation_artifacts(approval_record: dict[str, Any], approved_at_ms: int) -> dict[str, dict[str, Any]]:
    """Create four exact-target artifacts for the six-runner bundle."""
    require(type(approved_at_ms) is int and approved_at_ms > 0, "ACTIVATION_APPROVED_AT_INVALID")
    approved_at = datetime.fromtimestamp(approved_at_ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z")
    approved_sha_by_runner = {entry["runner"]: entry["sourceSha"] for entry in BUNDLE_ENTRIES}
    groups = {
        "global": ["PENGU_V8", "FET_BRK48_RESIDUAL", "IDLE_PRIORITY_SHORT"],
        "v4": ["V12_V4"],
        "q102": ["QUALITY102_CAUSAL_V1"],
        "v52": ["V52"],
    }
    result: dict[str, dict[str, Any]] = {}
    for group, runners in groups.items():
        result[group] = {
            "schema": "disdex-live-operator-activation/v1",
            "activationClass": "FULL_LIVE",
            "contractRevision": BUNDLE_CONTRACT_REVISION,
            "target": BUNDLE_ACTIVATION_TARGET[group],
            "approvedSha": BUNDLE_SOURCE_SHA,
            "approvedShaByRunner": approved_sha_by_runner,
            "approvedRunners": runners,
            "ordersEnabled": True,
            "operatorAcknowledgement": ACK,
            "approvedAt": approved_at,
            "approvalId": approval_record.get("id"),
        }
        if group in {"global", "v52"}:
            result[group]["fetCorePreemptionReady"] = True
    return result


def _validate_operator_activation_after_install(source_sha: str, runner: str) -> None:
    release = RELEASE_ROOT / source_sha
    gate = release / "scripts/ops/root/disdex-live-operator-activation-gate.mjs"
    activation_path = _activation_path_for_runner(runner)
    result = subprocess.run(
        ["/usr/bin/node", str(gate), "--release-root", str(release), "--sha", source_sha,
         "--runner", runner, "--activation-path", str(activation_path)],
        capture_output=True, text=True, timeout=30,
    )
    require(result.returncode == 0, "OPERATOR_ACTIVATION_GATE_REJECTED:" + runner)


def read_json(path: Path) -> tuple[dict[str, Any], bytes]:
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_size <= 2_000_000,
            "JSON_FILE_INVALID:" + str(path))
    raw = path.read_bytes()
    value = json.loads(raw)
    require(isinstance(value, dict), "JSON_OBJECT_REQUIRED:" + str(path))
    return value, raw


def root_immutable(path: Path, *, mode: int | None = None) -> os.stat_result:
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink(), "ROOT_FILE_INVALID:" + str(path))
    require(st.st_uid == 0 and st.st_gid == 0 and (st.st_mode & 0o222) == 0,
            "ROOT_FILE_NOT_IMMUTABLE:" + str(path))
    if mode is not None:
        require(stat.S_IMODE(st.st_mode) == mode, "ROOT_FILE_MODE_INVALID:" + str(path))
    return st


def trusted_dir(path: Path, mode: int | None = None) -> None:
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) and not path.is_symlink() and st.st_uid == 0 and st.st_gid == 0,
            "ROOT_DIR_INVALID:" + str(path))
    require((st.st_mode & 0o022) == 0, "ROOT_DIR_WRITABLE:" + str(path))
    if mode is not None:
        require(stat.S_IMODE(st.st_mode) == mode, "ROOT_DIR_MODE_INVALID:" + str(path))


def install_exact(path: Path, raw: bytes, mode: int = 0o444) -> None:
    require(not path.exists() and not path.is_symlink(), "TARGET_ALREADY_EXISTS:" + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        if os.name != "nt":
            try:
                os.fchown(fd, 0, 0)
            except PermissionError:
                require(os.geteuid() != 0, "ROOT_FCHOWN_FAILED")
        os.fchmod(fd, mode)
        os.write(fd, raw)
        os.fsync(fd)
    finally:
        os.close(fd)
    root_immutable(path, mode=mode)
    require(path.read_bytes() == raw, "INSTALLED_FILE_MISMATCH:" + str(path))


def systemctl(*args: str) -> str:
    result = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=40)
    require(result.returncode == 0, "SYSTEMD_FAILED:" + ":".join(args) + ":" + result.stderr[-160:])
    return result.stdout


def _restart_service_and_wait(unit: str, previous_pid: int, timeout: int | None = None) -> int:
    """Restart a Runner and require a stable new process before continuing.

    A Runner can briefly return a non-zero status while its operator-readiness
    gate is being reloaded; systemd may then recover it through the unit's
    own Restart= policy.  Do not treat that transient status as success by
    itself: only accept it after the same new-PID/active/running stability
    check used by the normal path.  If the service never stabilizes, preserve
    the fail-closed error.
    """
    if timeout is None:
        timeout = RUNNER_STABILITY_TIMEOUT_SECONDS
    result = subprocess.run(
        ["systemctl", "restart", unit],
        capture_output=True,
        text=True,
        timeout=40,
    )
    if result.returncode == 0:
        return _wait_service_stable(unit, previous_pid, timeout=timeout)
    detail = (result.stderr or result.stdout).strip()[-160:]
    try:
        return _wait_service_stable(unit, previous_pid, timeout=timeout)
    except Exception as error:
        raise RuntimeError("SYSTEMD_FAILED:restart:" + unit + ":" + detail) from error


def _read_runtime_state(path: Path, fields: tuple[str, ...]) -> tuple[str | None, dict[str, Any] | None]:
    """Read only the lineage fields needed before a live restart.

    This intentionally refuses symlinks and malformed state.  It never writes
    state and never treats a missing optional state file as an error.
    """
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None, None
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink(), "STATE_LINEAGE_FILE_UNSAFE:" + str(path))
    max_bytes = V4_STATE_LINEAGE_MAX_BYTES if path == V4_EXECUTION_STATE else 2_000_000
    require(st.st_size <= max_bytes, "STATE_LINEAGE_FILE_TOO_LARGE:" + str(path))
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise RuntimeError("STATE_LINEAGE_JSON_INVALID:" + str(path)) from error
    require(isinstance(raw, dict), "STATE_LINEAGE_JSON_OBJECT_REQUIRED:" + str(path))
    value: str | None = None
    for field in fields:
        candidate = str(raw.get(field) or "").strip().lower()
        if candidate:
            value = candidate
            break
    if value is not None:
        require(SHA_RE.fullmatch(value) is not None, "STATE_LINEAGE_SHA_INVALID:" + str(path))
    return value, raw


def _migration_env_files(release: Path) -> list[Path]:
    files = [path for path in BASE_ENV_FILES if path.is_file()]
    # The current-runtime environment is a file named after the release SHA.
    # It is optional because the base unit environment may be sufficient.
    current = RUNTIME_ENV_DIR / (release.name + ".env")
    if current.is_file() and current not in files:
        files.append(current)
    return files


def _run_release_tsx(release: Path, script: str, args: list[str], extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    """Run an existing release-owned state migration without exposing env secrets."""
    tsx = release / "node_modules/.bin/tsx"
    target = release / script
    require(tsx.is_file(), "STATE_LINEAGE_TSX_MISSING:" + str(tsx))
    require(target.is_file() and not target.is_symlink(), "STATE_LINEAGE_SCRIPT_MISSING:" + str(target))
    assignments = [f"export {key}={shlex.quote(value)}" for key, value in (extra_env or {}).items()]
    sources = [f". {shlex.quote(str(path))}" for path in _migration_env_files(release)]
    command = "set -ae; " + "; ".join(sources + assignments) + ("; " if (sources or assignments) else "")
    command += "exec " + " ".join(shlex.quote(value) for value in [str(tsx), str(target), *args])
    result = subprocess.run(["/bin/bash", "-c", command], cwd=str(release), capture_output=True, text=True, timeout=150)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["unknown"]
        raise RuntimeError("STATE_LINEAGE_MIGRATION_FAILED:" + script + ":" + detail[0][:240])
    rows = [line for line in result.stdout.splitlines() if line.startswith("{")]
    if not rows:
        raise RuntimeError("STATE_LINEAGE_MIGRATION_OUTPUT_MISSING:" + script)
    try:
        value = json.loads(rows[-1])
    except json.JSONDecodeError as error:
        raise RuntimeError("STATE_LINEAGE_MIGRATION_OUTPUT_INVALID:" + script) from error
    require(isinstance(value, dict), "STATE_LINEAGE_MIGRATION_OUTPUT_OBJECT_REQUIRED:" + script)
    require(all(value.get(key, 0) == 0 for key in ("ordersSent", "cancelsSent", "positionChangesSent")),
            "STATE_LINEAGE_MIGRATION_MUTATION_REPORTED:" + script)
    return {"script": script, "status": value.get("status"), **{
        key: value[key] for key in ("fromSha", "toSha", "backupPath", "statePath") if key in value
    }}


def _recover_idle_flat_review(path: Path, from_sha: str, to_sha: str) -> dict[str, Any]:
    """Clear one known transient IDLE review before the signed lineage migration.

    The current release-owned benign-recovery script predates the exact
    ``Aster HTTP 502`` review.  Root executes this narrowly-scoped equivalent
    while the unit is stopped, after a fresh signed flat GET.  It never clears
    a position, pending intent, or any other review and preserves an exact
    backup plus an audit entry before the existing SHA migration runs.
    """
    require(SHA_RE.fullmatch(from_sha) is not None, "IDLE_STATE_REVIEW_FROM_SHA_INVALID")
    require(SHA_RE.fullmatch(to_sha) is not None, "IDLE_STATE_REVIEW_TO_SHA_INVALID")
    metadata = path.lstat()
    require(stat.S_ISREG(metadata.st_mode) and not path.is_symlink(), "IDLE_STATE_REVIEW_FILE_UNSAFE")
    before_bytes = path.read_bytes()
    try:
        before = json.loads(before_bytes.decode("utf-8"))
    except Exception as error:
        raise RuntimeError("IDLE_STATE_REVIEW_JSON_INVALID") from error
    require(isinstance(before, dict), "IDLE_STATE_REVIEW_STATE_INVALID")
    require(before.get("schema") == "disdex-idle-priority-state/v2", "IDLE_STATE_REVIEW_SCHEMA_INVALID")
    state_sha = str(before.get("runtimeSha") or before.get("runtimeCommitSha") or "").strip().lower()
    require(state_sha == from_sha, "IDLE_STATE_REVIEW_SHA_MISMATCH")
    require(before.get("positions") == [] and before.get("pending") is None,
            "IDLE_STATE_REVIEW_EXPOSURE_PRESENT")
    require(before.get("manualReview") == "IDLE_RUNNER_FAIL_CLOSED:Aster HTTP 502",
            "IDLE_STATE_REVIEW_NOT_BENIGN")

    backup = Path(str(path) + ".before-benign-aster-http-502-recovery-" + from_sha)
    require(not backup.exists() and not backup.is_symlink(), "IDLE_STATE_REVIEW_BACKUP_EXISTS")
    backup.write_bytes(before_bytes)
    os.chmod(backup, stat.S_IMODE(metadata.st_mode))
    if os.name != "nt":
        os.chown(backup, metadata.st_uid, metadata.st_gid)
    require(backup.read_bytes() == before_bytes, "IDLE_STATE_REVIEW_BACKUP_MISMATCH")

    now = time.time_ns() // 1_000_000
    after = dict(before)
    after["updatedAt"] = now
    after["manualReview"] = None
    after["lastDecision"] = {
        "decisionTs": now,
        "accepted": False,
        "reason": "IDLE_BENIGN_ASTER_HTTP_502_RECOVERY",
    }
    failures = before.get("failures") if isinstance(before.get("failures"), list) else []
    after["failures"] = [*failures, {
        "message": "IDLE_BENIGN_ASTER_HTTP_502_RECOVERY",
        "occurredAt": now,
    }][-100:]

    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".benign-review.tmp", dir=str(path.parent))
    try:
        rendered = (json.dumps(after, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as handle:
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), stat.S_IMODE(metadata.st_mode))
            if os.name != "nt":
                os.fchown(handle.fileno(), metadata.st_uid, metadata.st_gid)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise
    try:
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise

    try:
        readback = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise RuntimeError("IDLE_STATE_REVIEW_READBACK_INVALID") from error
    require(isinstance(readback, dict), "IDLE_STATE_REVIEW_READBACK_INVALID")
    require(readback.get("manualReview") is None and readback.get("positions") == [] and readback.get("pending") is None,
            "IDLE_STATE_REVIEW_READBACK_FAILED")
    require((readback.get("lastDecision") or {}).get("reason") == "IDLE_BENIGN_ASTER_HTTP_502_RECOVERY",
            "IDLE_STATE_REVIEW_READBACK_FAILED")
    return {
        "script": "root-idle-aster-502-benign-recovery",
        "status": "IDLE_FLAT_REVIEW_RECOVERY_PASS",
        "fromSha": from_sha,
        "toSha": to_sha,
        "backupPath": str(backup),
        "statePath": str(path),
        "ordersSent": 0,
        "cancelsSent": 0,
        "positionChangesSent": 0,
    }


def _migrate_flat_fet_state(path: Path, raw: dict[str, Any], from_sha: str, to_sha: str,
                            venue: dict[str, Any]) -> dict[str, Any]:
    """Advance a flat FET lineage using the already-completed signed flat GET."""
    require(raw.get("schema") == "fet-brk48-residual-state/v1" and raw.get("strategyId") == "FET_BRK48_RESIDUAL",
            "FET_STATE_LINEAGE_IDENTITY_INVALID")
    require(raw.get("pending") is None and raw.get("manualReview") is None and raw.get("position") is None,
            "FET_STATE_LINEAGE_EXPOSURE_PRESENT")
    require(int(venue.get("positions") or 0) == 0 and int(venue.get("orders") or 0) == 0,
            "FET_STATE_LINEAGE_VENUE_NOT_FLAT")
    latest = path.lstat()
    require(stat.S_ISREG(latest.st_mode) and not path.is_symlink(), "FET_STATE_LINEAGE_FILE_CHANGED")
    if os.name != "nt":
        require(latest.st_ino == path.stat().st_ino, "FET_STATE_LINEAGE_FILE_CHANGED")
    before = path.read_bytes()
    backup = Path(str(path) + ".before-" + to_sha)
    require(not backup.exists() and not backup.is_symlink(), "FET_STATE_LINEAGE_BACKUP_EXISTS")
    metadata = latest
    backup.write_bytes(before)
    os.chmod(backup, stat.S_IMODE(metadata.st_mode))
    if os.name != "nt":
        os.chown(backup, metadata.st_uid, metadata.st_gid)
    require(backup.read_bytes() == before, "FET_STATE_LINEAGE_BACKUP_MISMATCH")
    after = dict(raw)
    after["runtimeCommitSha"] = to_sha
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".lineage.tmp", dir=str(path.parent))
    try:
        rendered = (json.dumps(after, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        os.write(fd, rendered)
        os.fsync(fd)
        os.fchmod(fd, stat.S_IMODE(metadata.st_mode))
        if os.name != "nt":
            os.fchown(fd, metadata.st_uid, metadata.st_gid)
    finally:
        os.close(fd)
    try:
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise
    readback = json.loads(path.read_text(encoding="utf-8"))
    require(readback.get("runtimeCommitSha") == to_sha and readback.get("position") is None,
            "FET_STATE_LINEAGE_READBACK_FAILED")
    return {
        "script": "root-flat-fet-lineage-migration",
        "status": "FET_FLAT_STATE_LINEAGE_MIGRATE_PASS",
        "fromSha": from_sha,
        "toSha": to_sha,
        "backupPath": str(backup),
        "statePath": str(path),
        "ordersSent": 0,
        "cancelsSent": 0,
        "positionChangesSent": 0,
    }


def _deploy_owner_ids() -> tuple[str, str]:
    uid = subprocess.run(["id", "-u", "deploy"], capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    gid = subprocess.run(["id", "-g", "deploy"], capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    require(uid.isdigit() and gid.isdigit(), "STATE_LINEAGE_DEPLOY_OWNER_INVALID")
    return uid, gid


def _idle_residual_state_is_stale(raw: dict[str, Any], target_sha: str, now_ms: int | None = None) -> bool:
    """Return whether an exact-SHA flat residual state crossed its freshness window."""
    if raw.get("schema") != "disdex-idle-residual-long-state/v1":
        return False
    state_sha = str(raw.get("runtimeSha") or raw.get("runtimeCommitSha") or "").strip().lower()
    if state_sha != target_sha.lower():
        return False
    now = _now_ms() if now_ms is None else now_ms
    updated = raw.get("updatedAt")
    require(type(updated) is int and updated > 0, "IDLE_RESIDUAL_UPDATED_AT_INVALID")
    require(updated <= now + IDLE_RESIDUAL_STATE_CLOCK_SKEW_MS, "IDLE_RESIDUAL_STATE_TIMESTAMP_FUTURE")
    return now - updated > IDLE_RESIDUAL_STATE_MAX_AGE_MS


def _refresh_idle_residual_flat_state(path: Path, target_sha: str, run_id: str) -> dict[str, Any]:
    """Refresh only a stale, flat, exact-SHA residual state after signed flat GET."""
    require(RUN_ID_RE.fullmatch(run_id) is not None, "IDLE_RESIDUAL_FLAT_REFRESH_RUN_ID_INVALID")
    metadata = path.lstat()
    require(stat.S_ISREG(metadata.st_mode) and not path.is_symlink(),
            "IDLE_RESIDUAL_FLAT_REFRESH_FILE_UNSAFE")
    before_bytes = path.read_bytes()
    try:
        before = json.loads(before_bytes.decode("utf-8"))
    except Exception as error:
        raise RuntimeError("IDLE_RESIDUAL_FLAT_REFRESH_JSON_INVALID") from error
    require(isinstance(before, dict), "IDLE_RESIDUAL_FLAT_REFRESH_STATE_INVALID")
    require(before.get("schema") == "disdex-idle-residual-long-state/v1",
            "IDLE_RESIDUAL_FLAT_REFRESH_SCHEMA_INVALID")
    state_sha = str(before.get("runtimeSha") or before.get("runtimeCommitSha") or "").strip().lower()
    require(state_sha == target_sha.lower(), "IDLE_RESIDUAL_FLAT_REFRESH_SHA_MISMATCH")
    now = _now_ms()
    updated = before.get("updatedAt")
    require(type(updated) is int and updated > 0, "IDLE_RESIDUAL_UPDATED_AT_INVALID")
    require(updated <= now + IDLE_RESIDUAL_STATE_CLOCK_SKEW_MS, "IDLE_RESIDUAL_STATE_TIMESTAMP_FUTURE")
    if now - updated <= IDLE_RESIDUAL_STATE_MAX_AGE_MS:
        return {
            "status": "IDLE_RESIDUAL_STATE_FRESH",
            "statePath": str(path),
            "fromUpdatedAt": updated,
            "toUpdatedAt": updated,
            "ordersSent": 0,
            "cancelsSent": 0,
            "positionChangesSent": 0,
        }
    require(before.get("position") is None and before.get("pending") is None
            and before.get("manualReview") is None,
            "IDLE_RESIDUAL_FLAT_REFRESH_EXPOSURE_PRESENT")
    backup = path.with_name(path.name + f".before-flat-stale-recovery-{run_id}")
    require(not backup.exists() and not backup.is_symlink(),
            "IDLE_RESIDUAL_FLAT_REFRESH_BACKUP_EXISTS")
    mode = stat.S_IMODE(metadata.st_mode)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    backup_fd = os.open(backup, flags, mode)
    try:
        if os.name != "nt":
            os.fchown(backup_fd, metadata.st_uid, metadata.st_gid)
        os.fchmod(backup_fd, mode)
        view = memoryview(before_bytes)
        while view:
            view = view[os.write(backup_fd, view):]
        os.fsync(backup_fd)
    finally:
        os.close(backup_fd)
    require(backup.read_bytes() == before_bytes, "IDLE_RESIDUAL_FLAT_REFRESH_BACKUP_MISMATCH")
    after = dict(before)
    after["updatedAt"] = now
    after_bytes = (json.dumps(after, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    temp = path.with_name(path.name + f".{run_id}.flat-stale-recovery.tmp")
    require(not temp.exists() and not temp.is_symlink(), "IDLE_RESIDUAL_FLAT_REFRESH_TEMP_EXISTS")
    temp_fd = os.open(temp, flags, mode)
    try:
        if os.name != "nt":
            os.fchown(temp_fd, metadata.st_uid, metadata.st_gid)
        os.fchmod(temp_fd, mode)
        view = memoryview(after_bytes)
        while view:
            view = view[os.write(temp_fd, view):]
        os.fsync(temp_fd)
    finally:
        os.close(temp_fd)
    try:
        require(path.read_bytes() == before_bytes, "IDLE_RESIDUAL_FLAT_REFRESH_CAS_FAILED")
        os.replace(temp, path)
        temp = None
        if os.name != "nt":
            os.chown(path, metadata.st_uid, metadata.st_gid)
        os.chmod(path, mode)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
    after_metadata = path.lstat()
    require(stat.S_ISREG(after_metadata.st_mode) and not path.is_symlink(),
            "IDLE_RESIDUAL_FLAT_REFRESH_READBACK_UNSAFE")
    require(after_metadata.st_uid == metadata.st_uid and after_metadata.st_gid == metadata.st_gid
            and stat.S_IMODE(after_metadata.st_mode) == mode,
            "IDLE_RESIDUAL_FLAT_REFRESH_METADATA_CHANGED")
    readback = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(readback, dict)
            and readback.get("schema") == "disdex-idle-residual-long-state/v1"
            and str(readback.get("runtimeSha") or "").lower() == target_sha.lower()
            and readback.get("position") is None
            and readback.get("pending") is None
            and readback.get("manualReview") is None
            and readback.get("updatedAt") == now,
            "IDLE_RESIDUAL_FLAT_REFRESH_READBACK_INVALID")
    return {
        "status": "IDLE_RESIDUAL_FLAT_STALE_REFRESH_PASS",
        "statePath": str(path),
        "backupPath": str(backup),
        "fromUpdatedAt": updated,
        "toUpdatedAt": now,
        "ordersSent": 0,
        "cancelsSent": 0,
        "positionChangesSent": 0,
    }


def _prepare_runner_state_lineage(
    state: dict[str, Any], run_id: str | None = None
) -> tuple[int | None, list[dict[str, Any]]]:
    """Migrate strict state and refresh only a stale, flat IDLE residual state."""
    runner = str(state["runner"])
    target = str(state["sourceSha"])
    release = Path(state["locations"]["release"])
    migrations: list[tuple[str, list[str], dict[str, str]]] = []
    direct_migrations: list[tuple[Path, dict[str, Any], str, str, dict[str, Any]]] = []
    idle_review_recovery: tuple[Path, str, str] | None = None
    idle_residual_stale_refresh = False
    if runner == "FET_BRK48_RESIDUAL":
        old, raw = _read_runtime_state(FET_EXECUTION_STATE, ("runtimeCommitSha", "runtimeSha"))
        if old and old != target:
            require(raw is not None, "FET_STATE_LINEAGE_RAW_MISSING")
            direct_migrations.append((FET_EXECUTION_STATE, raw, old, target, state.get("venue") or {}))
    elif runner == "IDLE_PRIORITY_SHORT":
        old, raw = _read_runtime_state(IDLE_EXECUTION_STATE, ("runtimeSha", "runtimeCommitSha"))
        if old and old != target:
            if (raw or {}).get("manualReview") == "IDLE_RUNNER_FAIL_CLOSED:Aster HTTP 502":
                idle_review_recovery = (IDLE_EXECUTION_STATE, old, target)
            migrations.append(("scripts/disdex-idle-priority-short-state-migrate.ts", [
                "--state-path", str(IDLE_EXECUTION_STATE), "--to-sha", target,
            ], {}))
        old_residual, residual_raw = _read_runtime_state(
            IDLE_RESIDUAL_STATE, ("runtimeSha", "runtimeCommitSha")
        )
        if old_residual and old_residual != target:
            migrations.append(("scripts/disdex-idle-residual-long-state-migrate.ts", [
                "--state-path", str(IDLE_RESIDUAL_STATE), "--to-sha", target,
            ], {}))
        elif old_residual == target and residual_raw is not None:
            idle_residual_stale_refresh = _idle_residual_state_is_stale(residual_raw, target)
            if idle_residual_stale_refresh:
                require(run_id is not None, "IDLE_RESIDUAL_FLAT_REFRESH_RUN_ID_REQUIRED")
    elif runner == "V12_V4":
        old, raw = _read_runtime_state(V4_EXECUTION_STATE, ("releaseSha",))
        if old and old != target:
            require(raw is not None, "V4_STATE_LINEAGE_RAW_MISSING")
            owner_uid, owner_gid = _deploy_owner_ids()
            common = {
                "V12_V4_EXECUTION_STORE_PATH": str(V4_EXECUTION_STATE),
                "DISDEX_PENDING_EXPOSURE_REGISTRY_PATH": str(PENDING_EXPOSURE),
                "DISDEX_ACCOUNT_LOCK_PATH": str(ACCOUNT_ORDER_LOCK),
                "V12_V4_STATE_OWNER_UID": owner_uid,
                "V12_V4_STATE_OWNER_GID": owner_gid,
            }
            state_doc = raw.get("state") if isinstance(raw.get("state"), dict) else {}
            flat = (
                isinstance(raw.get("legs"), dict) and not raw["legs"] and
                isinstance(raw.get("intents"), dict) and not raw["intents"] and
                isinstance(raw.get("protections"), dict) and not raw["protections"] and
                state_doc.get("pending") is None
            )
            if flat:
                migrations.append(("scripts/v12-v4-flat-lineage-migration.ts", [
                    "--apply", "--old-sha", old, "--new-sha", target,
                    "--ack", "I_ACK_V12_V4_FLAT_LINEAGE_MIGRATION_AFTER_SIGNED_RECONCILIATION",
                ], common))
            else:
                migrations.append(("scripts/v12-v4-active-lineage-rebind.ts", [
                    "--apply", "--old-sha", old, "--new-sha", target,
                    "--ack", "I_ACK_V12_V4_ACTIVE_LINEAGE_REBIND_AFTER_SIGNED_RECONCILIATION",
                ], common))
    if not migrations and not direct_migrations and not idle_residual_stale_refresh:
        return None, []
    previous_pid = int(state.get("pid") or 0)
    systemctl("stop", state["unit"])
    require(_service_property(state["unit"], "MainPID") in {"", "0"}, "STATE_LINEAGE_SERVICE_NOT_STOPPED:" + state["unit"])
    try:
        state["venue"] = _safe_flat_get(release)
        results: list[dict[str, Any]] = []
        if idle_review_recovery:
            path, from_sha, to_sha = idle_review_recovery
            current_sha, current_raw = _read_runtime_state(path, ("runtimeSha", "runtimeCommitSha"))
            require(current_sha == from_sha and current_raw is not None,
                    "IDLE_STATE_REVIEW_CHANGED_BEFORE_RECOVERY")
            results.append(_recover_idle_flat_review(path, from_sha, to_sha))
        if idle_residual_stale_refresh:
            require(run_id is not None, "IDLE_RESIDUAL_FLAT_REFRESH_RUN_ID_REQUIRED")
            results.append(_refresh_idle_residual_flat_state(IDLE_RESIDUAL_STATE, target, run_id))
        results.extend(_migrate_flat_fet_state(path, raw, old, new, state.get("venue") or {})
                       for path, raw, old, new, _venue in direct_migrations)
        results.extend(_run_release_tsx(release, script, args, env) for script, args, env in migrations)
    except Exception:
        try:
            _restart_service_and_wait(state["unit"], previous_pid, timeout=75)
        except Exception:
            pass
        raise
    return previous_pid, results

def _service_property(unit: str, name: str) -> str:
    return systemctl("show", unit, "--property=" + name, "--value").strip()


def _safe_flat_get(release: Path) -> dict[str, Any]:
    """Run the existing signed read-only account diagnostic.

    This is only called by the root preflight/execute path.  The command is
    intentionally the repository's read-only diagnostic and rejects any
    non-zero mutation counters or non-empty venue state.
    """
    command = (
        "set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env "
        "/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . \"$f\"; done; set +a; "
        f"exec /usr/bin/node {release}/node_modules/tsx/dist/cli.mjs "
        "scripts/disdex-aster-readonly-account-diagnostic.ts"
    )
    result = subprocess.run(["/bin/bash", "-c", command], cwd=str(release), capture_output=True, text=True, timeout=55)
    require(result.returncode == 0, "ASTER_SIGNED_GET_FAILED")
    rows = [line for line in result.stdout.splitlines() if line.startswith("{")]
    require(rows, "ASTER_SIGNED_GET_EMPTY")
    value = json.loads(rows[-1])
    require(value.get("status") == "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "ASTER_SIGNED_GET_NOT_PASS")
    require(all(value.get(k) == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
            "DIAGNOSTIC_NOT_READ_ONLY")
    positions, orders = value.get("positions") or [], value.get("openOrders") or []
    require(isinstance(positions, list) and isinstance(orders, list), "ASTER_SIGNED_GET_SHAPE_INVALID")
    require(not positions and not orders, "SCOPED_ORDER_ENABLE_REQUIRES_FLAT_ACCOUNT")
    return {"observedAt": value.get("observedAt"), "positions": len(positions), "orders": len(orders)}


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _read_hold() -> tuple[dict[str, Any], bytes, str]:
    value, raw = read_json(HOLD_PATH)
    validate_global_hold(value, source_sha=str(value.get("reason", "")).split(":", 1)[-1], now_ms=_now_ms())
    st = HOLD_PATH.stat()
    require(st.st_uid in (0, 1000) and stat.S_IMODE(st.st_mode) == 0o600, "GLOBAL_HOLD_METADATA_INVALID")
    return value, raw, sha256(raw)


# A daemon may need several bounded restart attempts to recover from a transient
# venue/nonce collision. Keep the gate fail-closed, but allow enough time for
# systemd's RestartSec loop to produce one stable PID before aborting the
# all-runner transaction.
RUNNER_STABILITY_TIMEOUT_SECONDS = 180


def _wait_service_stable(unit: str, previous_pid: int, timeout: int = RUNNER_STABILITY_TIMEOUT_SECONDS) -> int:
    deadline = time.monotonic() + timeout
    last_pid = 0
    stable_since: float | None = None
    while time.monotonic() < deadline:
        try:
            state = _service_property(unit, "ActiveState")
            sub = _service_property(unit, "SubState")
            pid = int(_service_property(unit, "MainPID") or "0")
        except Exception:
            time.sleep(2)
            continue
        if state == "active" and sub == "running" and pid > 100 and pid != previous_pid:
            if pid != last_pid:
                last_pid, stable_since = pid, time.monotonic()
            if stable_since is not None and time.monotonic() - stable_since >= 20:
                return pid
        else:
            stable_since = None
        time.sleep(2)
    raise RuntimeError("RUNNER_RESTART_NOT_STABLE")


def _read_approval_store(path: Path, approval_id: str, *, runner: str,
                         source_sha: str, plan_sha256: str, scope: str,
                         operation: str, run_id: str, now_ms: int) -> dict[str, Any]:
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_size <= 4_000_000,
            "APPROVAL_STORE_INVALID")
    rows = json.loads(path.read_bytes())
    require(isinstance(rows, list) and len(rows) <= 10_000, "APPROVAL_STORE_INVALID")
    st = path.stat()
    require(st.st_uid in (0, 1000) and (st.st_mode & 0o022) == 0, "APPROVAL_STORE_UNTRUSTED")
    matches = [row for row in rows if isinstance(row, dict) and row.get("id") == approval_id]
    require(len(matches) == 1, "APPROVAL_NOT_UNIQUE")
    return validate_approval_record(
        matches[0], runner=runner, source_sha=source_sha, plan_sha256=plan_sha256,
        scope=scope, operation=operation, approval_id=approval_id, run_id=run_id,
        now_ms=now_ms,
    )


def _read_bundle_approval_store(path: Path, approval_id: str, *, run_id: str,
                                now_ms: int) -> dict[str, Any]:
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_size <= 4_000_000,
            "APPROVAL_STORE_INVALID")
    rows = json.loads(path.read_bytes())
    require(isinstance(rows, list) and len(rows) <= 10_000, "APPROVAL_STORE_INVALID")
    st = path.stat()
    require(st.st_uid in (0, 1000) and (st.st_mode & 0o022) == 0, "APPROVAL_STORE_UNTRUSTED")
    matches = [row for row in rows if isinstance(row, dict) and row.get("id") == approval_id]
    require(len(matches) == 1, "APPROVAL_NOT_UNIQUE")
    return validate_bundle_approval_record(matches[0], approval_id=approval_id, run_id=run_id, now_ms=now_ms)


def _read_hold_for_source(source_sha: str) -> tuple[dict[str, Any], bytes, str]:
    value, raw = read_json(HOLD_PATH)
    validate_global_hold(value, source_sha=source_sha, now_ms=_now_ms())
    st = HOLD_PATH.stat()
    require(st.st_uid in (0, 1000) and stat.S_IMODE(st.st_mode) == 0o600,
            "GLOBAL_HOLD_METADATA_INVALID")
    return value, raw, sha256(raw)


def _parse_simple_env(path: Path) -> dict[str, str]:
    require(path.is_file() and not path.is_symlink(), "ENV_FILE_INVALID:" + str(path))
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _validate_shared_safety() -> None:
    now_ms = _now_ms()
    risk, _ = read_json(Path("/var/lib/disdex/shared/crypto-daily-risk.json"))
    require(risk.get("sourceComplete") is True and risk.get("tripped") is not True,
            "SHARED_RISK_NOT_HEALTHY")
    updated = risk.get("updatedAt")
    require(type(updated) in (int, float) and -1_000 <= now_ms - updated <= 15 * 60_000,
            "SHARED_RISK_STALE")
    limits = [risk.get(key) for key in ("maximumLossPct", "dailyLossLimit", "maxDailyLossPct", "dailyLossLimitPct")
              if risk.get(key) is not None]
    require(limits and all(abs(float(v) - 0.075) < 1e-9 or abs(float(v) - 7.5) < 1e-9 for v in limits),
            "SHARED_RISK_LIMIT_INVALID")

    margin, _ = read_json(Path("/var/lib/disdex/shared/margin-risk/guard-live.json"))
    require(margin.get("stage") == "HEALTHY" and margin.get("ordersAllowed") is True,
            "MARGIN_GUARD_NOT_HEALTHY")
    checked = margin.get("checkedAt")
    require(type(checked) in (int, float) and -1_000 <= now_ms - checked <= 15 * 60_000,
            "MARGIN_GUARD_STALE")

    pending, _ = read_json(Path("/var/lib/disdex/shared/pending-exposure.json"))
    entries = pending.get("entries")
    require(isinstance(entries, list) and all(isinstance(row, dict) for row in entries),
            "PENDING_EXPOSURE_INVALID")
    require(not any(str(row.get("status", "")).upper() != "RELEASED" for row in entries),
            "PENDING_EXPOSURE_ACTIVE")


def _validate_candidate_source(source_sha: str) -> bytes:
    release = RELEASE_ROOT / source_sha
    marker = release / ".disdex-release-sha"
    root_immutable(marker)
    require(marker.read_text(encoding="utf-8").strip() == source_sha, "RELEASE_MARKER_INVALID")
    source = release / COMMON_MODULE
    st = source.lstat()
    require(stat.S_ISREG(st.st_mode) and not source.is_symlink() and (st.st_mode & 0o222) == 0,
            "COMMON_MODULE_NOT_IMMUTABLE")
    raw = source.read_bytes()
    require(len(raw) <= 2_000_000, "COMMON_MODULE_TOO_LARGE")
    return raw


def normalize_common_module_permissions(path: str | Path) -> None:
    """Normalize ownership/mode without changing the candidate module bytes."""
    target = Path(path)
    st = target.lstat()
    require(stat.S_ISREG(st.st_mode) and not target.is_symlink(),
            "COMMON_MODULE_NOT_REGULAR")
    if os.name != "nt" and (st.st_uid != 0 or st.st_gid != 0):
        try:
            os.chown(target, 0, 0)
        except PermissionError:
            require(os.geteuid() != 0, "COMMON_MODULE_CHOWN_FAILED")
    if st.st_mode & 0o222:
        os.chmod(target, stat.S_IMODE(st.st_mode) & ~0o222)


def trusted_release_root(path: str | Path) -> None:
    """Validate the deploy-owned release parent without broad ownership changes."""
    target = Path(path)
    require(target == RELEASE_ROOT, "RELEASE_ROOT_PATH_INVALID")
    st = target.lstat()
    require(stat.S_ISDIR(st.st_mode) and not target.is_symlink(),
            "RELEASE_ROOT_INVALID")
    require((st.st_mode & 0o022) == 0, "RELEASE_ROOT_WRITABLE")


def normalize_release_directory_permissions(path: str | Path) -> None:
    """Normalize one pinned release directory's metadata without file changes."""
    target = Path(path)
    st = target.lstat()
    require(stat.S_ISDIR(st.st_mode) and not target.is_symlink(),
            "RELEASE_DIR_NOT_DIRECTORY")
    if os.name != "nt" and (st.st_uid != 0 or st.st_gid != 0):
        try:
            os.chown(target, 0, 0)
        except PermissionError:
            require(os.geteuid() != 0, "RELEASE_DIR_CHOWN_FAILED")
    if st.st_mode & 0o222:
        os.chmod(target, stat.S_IMODE(st.st_mode) & ~0o222)


def normalize_release_marker_permissions(path: str | Path) -> None:
    """Normalize release-marker ownership/mode without changing its bytes."""
    target = Path(path)
    st = target.lstat()
    require(stat.S_ISREG(st.st_mode) and not target.is_symlink(),
            "RELEASE_MARKER_NOT_REGULAR")
    before = sha256(target.read_bytes())
    if os.name != "nt" and (st.st_uid != 0 or st.st_gid != 0):
        try:
            os.chown(target, 0, 0)
        except PermissionError:
            require(os.geteuid() != 0, "RELEASE_MARKER_CHOWN_FAILED")
    if st.st_mode & 0o222:
        os.chmod(target, stat.S_IMODE(st.st_mode) & ~0o222)
    require(before == sha256(target.read_bytes()),
            "RELEASE_MARKER_CONTENT_CHANGED")


def _normalize_candidate_source(source_sha: str, runner: str) -> dict[str, Any]:
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    require(PINNED_SOURCE_BY_RUNNER.get(runner) == source_sha,
            "RUNNER_SOURCE_NOT_AUDITED_PIN")
    release = RELEASE_ROOT / source_sha
    marker = release / ".disdex-release-sha"
    trusted_release_root(RELEASE_ROOT)
    normalize_release_directory_permissions(release)
    trusted_dir(release)
    marker_st = marker.lstat()
    require(stat.S_ISREG(marker_st.st_mode) and not marker.is_symlink(),
            "RELEASE_MARKER_NOT_REGULAR")
    normalize_release_marker_permissions(marker)
    root_immutable(marker)
    require(marker.read_text(encoding="utf-8").strip() == source_sha,
            "RELEASE_MARKER_INVALID")
    trusted_dir(release)
    source = release / COMMON_MODULE
    st = source.lstat()
    require(stat.S_ISREG(st.st_mode) and not source.is_symlink(),
            "COMMON_MODULE_NOT_REGULAR")
    before = sha256(source.read_bytes())
    normalize_common_module_permissions(source)
    root_immutable(source)
    after = sha256(source.read_bytes())
    require(before == after, "COMMON_MODULE_CONTENT_CHANGED")
    return {
        "status": "COMMON_MODULE_IMMUTABLE_NORMALIZED",
        "runner": runner,
        "sourceSha": source_sha,
        "commonModule": str(source),
        "commonModuleSha256": after,
        "ordersSent": 0,
        "cancelsSent": 0,
        "positionChangesSent": 0,
    }


def _validate_service_before(unit: str, release: Path) -> int:
    require(_service_property(unit, "ActiveState") == "active"
            and _service_property(unit, "SubState") == "running", "RUNNER_UNIT_NOT_ACTIVE")
    pid = int(_service_property(unit, "MainPID") or "0")
    require(pid > 100, "RUNNER_PID_INVALID")
    require(os.path.realpath(release) == _service_property(unit, "WorkingDirectory"),
            "RUNNER_WORKDIR_INVALID")
    return pid


def _validate_common_wiring(unit: str, runner: str) -> None:
    # The candidate overlay is the only allowed order-enable exception.  The
    # pre-existing broad activation files may remain for legacy diagnostics,
    # but the common kill-switch gate must not be bypassed or disabled.
    pre = systemctl("show", unit, "--property=ExecStartPre", "--value")
    require("disdex-live-operator-activation-gate" in pre or "activation" in pre.lower(),
            "RUNNER_ACTIVATION_GATE_MISSING:" + runner)
    require("--no-kill-switch" not in pre and "KILL_SWITCH_CLEAR" not in pre,
            "RUNNER_KILL_SWITCH_BYPASS_DETECTED")


def _validate_live_candidate_files(source_sha: str, runner: str) -> None:
    """Validate production entry points before any approval is redeemed."""
    release = RELEASE_ROOT / source_sha
    _validate_candidate_source(source_sha)
    required = {
        "V12_V4": "scripts/v12-v4-production-runner.ts",
        "PENGU_V8": "scripts/disdex-pengu-dual-ls-v2-live-runner.ts",
        "QUALITY102_CAUSAL_V1": "scripts/disdex-quality102-causal-v1-live-runner.ts",
        "V52": "scripts/disdex_v52_aster_only_live_engine.py",
        "FET_BRK48_RESIDUAL": "scripts/disdex-fet-brk48-live-runner.ts",
        "IDLE_PRIORITY_SHORT": "scripts/disdex-idle-priority-short-live-runner.ts",
    }
    path = release / required[runner]
    require(path.is_file() and not path.is_symlink(), "LIVE_ENTRYPOINT_MISSING:" + runner)
    gate = release / "scripts/ops/root/disdex-live-operator-activation-gate.mjs"
    require(gate.is_file() and not gate.is_symlink(), "LIVE_ACTIVATION_GATE_MISSING:" + runner)


def _validate_live_wiring(unit: str, runner: str) -> None:
    """Verify the restarted service uses the live entry point and gate."""
    _validate_common_wiring(unit, runner)
    exec_start = _service_property(unit, "ExecStart")
    # systemctl show returns a structured record, not a bare command line.
    # Reject malformed or multiple records before interpreting any arguments.
    record = re.fullmatch(
        r"\{ path=[^;{}]+ ; argv\[\]=([^{}]+?) ; ignore_errors=(?:yes|no)(?: ; [^{}]*)? \}",
        exec_start,
    )
    if record is None:
        raise ValueError("RUNNER_LIVE_COMMAND_PARSE_FAILED:" + runner)
    command = record.group(1).lower()
    try:
        command_tokens = shlex.split(command)
    except ValueError as error:
        raise ValueError("RUNNER_LIVE_COMMAND_PARSE_FAILED:" + runner) from error
    if command_tokens and command_tokens[0] == "/usr/bin/env":
        command_tokens = command_tokens[1:]
    env_assignments: dict[str, str] = {}
    while command_tokens and "=" in command_tokens[0] and not command_tokens[0].startswith(("/", "-")):
        key, value = command_tokens.pop(0).split("=", 1)
        env_assignments[key] = value
    runtime_command = " ".join(command_tokens)
    forbidden_runtime = ("monitor-only", "monitor_only", "shadow-runner", "mode=shadow")
    require(
        not any(value in runtime_command for value in forbidden_runtime),
        "RUNNER_LIVE_COMMAND_REMAINS_MONITOR_ONLY:" + runner,
    )
    require(
        "live_execution_enabled=false" not in command,
        "RUNNER_LIVE_COMMAND_REMAINS_MONITOR_ONLY:" + runner,
    )
    if runner == "V52":
        require(
            env_assignments.get("disdex_v52_monitor_only") != "true",
            "RUNNER_LIVE_COMMAND_REMAINS_MONITOR_ONLY:" + runner,
        )
    expected = {
        "V12_V4": "v12-v4-production-runner.ts",
        "PENGU_V8": "disdex-pengu-dual-ls-v2-live-runner.ts",
        "QUALITY102_CAUSAL_V1": "disdex-quality102-causal-v1-live-runner.ts",
        "V52": "disdex_v52_aster_only_live_engine.py",
        "FET_BRK48_RESIDUAL": "disdex-fet-brk48-live-runner.ts",
        "IDLE_PRIORITY_SHORT": "disdex-idle-priority-short-live-runner.ts",
    }[runner]
    require(expected in command, "RUNNER_LIVE_ENTRYPOINT_NOT_ACTIVE:" + runner)


def _permit_locations(runner: str, source_sha: str) -> dict[str, Path]:
    unit = _runner_spec(runner)["unit_template"].format(sha=source_sha)
    overlay = overlay_dir(runner, source_sha)
    permit = permit_path(runner, source_sha)
    return {
        "release": RELEASE_ROOT / source_sha,
        "unit": Path(unit),
        "common": RELEASE_ROOT / source_sha / COMMON_MODULE,
        "overlay_dir": overlay,
        "overlay_source": overlay / Path(COMMON_MODULE).name,
        "permit_module": overlay / RUNNER_PERMIT_MODULE_NAME,
        "permit": permit,
        "env": PERMIT_ROOT / runner / (source_sha + ".env"),
        "dropin_dir": Path("/etc/systemd/system") / (unit + ".d"),
        "dropin": Path("/etc/systemd/system") / (unit + ".d") / "zzzzzzzzzz-runner-scoped-order-enable.conf",
        "receipt": RECEIPT_ROOT / ("runner-order-enable-" + runner + "-" + source_sha + ".json"),
    }


def _preflight(*, approval_id: str, run_id: str, token: str, runner: str,
               source_sha: str, plan_sha256: str, scope: str, operation: str,
               permit_module_path: Path) -> dict[str, Any]:
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    spec = _runner_spec(runner)
    require(scope == spec["scope"] and operation == spec["operation"], "RUNNER_SCOPE_OPERATION_INVALID")
    require(PINNED_SOURCE_BY_RUNNER.get(runner) == source_sha, "RUNNER_SOURCE_NOT_AUDITED_PIN")
    require(PINNED_PLAN_BY_RUNNER.get(runner) == plan_sha256, "RUNNER_PLAN_NOT_AUDITED_PIN")
    now_ms = _now_ms()
    locations = _permit_locations(runner, source_sha)
    unit = spec["unit_template"].format(sha=source_sha)
    release_raw = _validate_candidate_source(source_sha)
    root_immutable(permit_module_path)
    # The token is checked cryptographically before any file is installed.  A
    # nonce is never logged; only its digest is retained in the permit.
    public_key = Path("/var/lib/disdex/unified-deploy/owner-approval-public.pem")
    if not public_key.exists():
        public_key = Path("/var/lib/disdex/owner-approval-public.pem")
    root_immutable(public_key)
    from disdex_owner_approval import verify
    payload = verify(
        token, public_key, REPO, source_sha, scope, OWNER, plan_sha256,
        now=now_ms // 1000, nonce_dir=None, route="GITHUB_ACTIONS",
        deployment_target=DEPLOYMENT_TARGET, operator_target="DD1296_FINAL_ALLIN_10BPS",
        orders_enabled=True,
    )
    approval_store = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
    approval = _read_approval_store(
        approval_store, approval_id, runner=runner, source_sha=source_sha,
        plan_sha256=plan_sha256, scope=scope, operation=operation,
        run_id=run_id, now_ms=now_ms,
    )
    hold, hold_raw, hold_digest = _read_hold_for_source(source_sha)
    pid = _validate_service_before(unit, locations["release"])
    _validate_common_wiring(unit, runner)
    _validate_shared_safety()
    venue = _safe_flat_get(locations["release"])
    for key in ("overlay_source", "permit_module", "env", "dropin", "permit", "receipt"):
        path = locations[key]
        require(not path.exists() and not path.is_symlink(), "ORDER_ENABLE_ALREADY_INSTALLED:" + str(path))
    # There must not be a second permit for the same runner.  Permits for other
    # runners are intentionally independent and are never touched.
    runner_dir = PERMIT_ROOT / runner
    if runner_dir.exists():
        for existing in runner_dir.glob("*.order-enable.json"):
            require(existing == locations["permit"], "RUNNER_PERMIT_ALREADY_PRESENT")
    return {
        "locations": locations,
        "unit": unit,
        "runner": runner,
        "sourceSha": source_sha,
        "planSha256": plan_sha256,
        "approval": approval,
        "tokenPayload": payload,
        "releaseRaw": release_raw,
        "permitModule": permit_module_path.read_bytes(),
        "hold": hold,
        "holdRaw": hold_raw,
        "killSwitchSha256": hold_digest,
        "pid": pid,
        "venue": venue,
        "tokenNonceSha256": sha256(str(payload["nonce"]).encode("ascii")),
        "nowMs": now_ms,
    }


def _bundle_preflight_runner(*, approval: dict[str, Any], token_payload: dict[str, Any],
                             runner: str, source_sha: str, plan_sha256: str,
                             permit_module_path: Path) -> dict[str, Any]:
    """Preflight one child Runner under the one bundle approval.

    This deliberately does not turn the bundle into six approvals.  The
    bundle record is validated once, while every child still gets its own
    immutable SHA/plan/scope/operation checks and independent permit path.
    """
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    spec = _runner_spec(runner)
    require(PINNED_SOURCE_BY_RUNNER.get(runner) == source_sha, "RUNNER_SOURCE_NOT_AUDITED_PIN")
    require(PINNED_PLAN_BY_RUNNER.get(runner) == plan_sha256, "RUNNER_PLAN_NOT_AUDITED_PIN")
    now_ms = _now_ms()
    locations = _permit_locations(runner, source_sha)
    unit = spec["unit_template"].format(sha=source_sha)
    release_raw = _validate_candidate_source(source_sha)
    root_immutable(permit_module_path)
    hold, hold_raw, hold_digest = _read_hold_for_source(BUNDLE_SOURCE_SHA)
    pid = _validate_service_before(unit, locations["release"])
    # Before the transaction the unit is intentionally monitor-only.  The
    # execute path installs the root activation gate and live ExecStart before
    # restarting it, so readiness validates the immutable entry points here.
    _validate_live_candidate_files(source_sha, runner)
    _validate_shared_safety()
    venue = _safe_flat_get(locations["release"])
    for key in ("overlay_source", "permit_module", "env", "dropin", "permit", "receipt"):
        path = locations[key]
        require(not path.exists() and not path.is_symlink(), "ORDER_ENABLE_ALREADY_INSTALLED:" + str(path))
    runner_dir = PERMIT_ROOT / runner
    if runner_dir.exists():
        for existing in runner_dir.glob("*.order-enable.json"):
            require(existing == locations["permit"], "RUNNER_PERMIT_ALREADY_PRESENT")
    return {
        "locations": locations,
        "unit": unit,
        "runner": runner,
        "sourceSha": source_sha,
        "planSha256": plan_sha256,
        "operation": spec["operation"],
        "scope": spec["scope"],
        "approval": approval,
        "tokenPayload": token_payload,
        "releaseRaw": release_raw,
        "permitModule": permit_module_path.read_bytes(),
        "hold": hold,
        "holdRaw": hold_raw,
        "killSwitchSha256": hold_digest,
        "pid": pid,
        "venue": venue,
        "tokenNonceSha256": sha256(str(token_payload["nonce"]).encode("ascii")),
        "nowMs": now_ms,
    }


def _bundle_readiness_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a stable, non-secret readiness result for pre-redeem checks.

    This function deliberately accepts only the six fixed bundle runners and
    contains no approval, permit, or mutation fields.  The GitHub workflow can
    run it before redeeming a one-time Owner approval, so a failed service
    preflight does not consume that approval.
    """
    expected = [entry["runner"] for entry in BUNDLE_ENTRIES]
    require([row.get("runner") for row in rows] == expected, "BUNDLE_READINESS_RUNNER_SET_INVALID")
    blocked = [row for row in rows if row.get("status") != "READY"]
    return {
        "status": "RUNNER_READINESS_PREFLIGHT_PASS" if not blocked
        else "RUNNER_READINESS_PREFLIGHT_BLOCKED",
        "runners": rows,
        "blockedRunners": [row["runner"] for row in blocked],
        "ordersSent": 0,
        "cancelsSent": 0,
        "positionChangesSent": 0,
    }


def _bundle_readiness_preflight() -> dict[str, Any]:
    """Check all six pinned Runner units without redeeming or mutating anything."""
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    common_error = ""
    try:
        # These checks are read-only.  In particular, GLOBAL HOLD is required
        # to remain active and the signed account diagnostic is GET-only.
        _read_hold_for_source(BUNDLE_SOURCE_SHA)
        _validate_shared_safety()
        # The bundle approval SHA is the signed integration target, while the
        # readiness GET must be executed from an actually installed candidate
        # release.  Use the first pinned bundle Runner (V4) instead of assuming
        # the integration SHA has a runtime directory on every VPS.
        diagnostic_release = RELEASE_ROOT / BUNDLE_ENTRIES[0]["sourceSha"]
        _safe_flat_get(diagnostic_release)
    except Exception as error:
        common_error = str(error)[:240]

    rows: list[dict[str, Any]] = []
    for entry in BUNDLE_ENTRIES:
        runner = entry["runner"]
        unit = entry["unitTemplate"].format(sha=entry["sourceSha"])
        row: dict[str, Any] = {
            "runner": runner,
            "unit": unit,
            "sourceSha": entry["sourceSha"],
            "planSha256": entry["planSha256"],
        }
        try:
            if common_error:
                raise RuntimeError(common_error)
            release = RELEASE_ROOT / entry["sourceSha"]
            _validate_candidate_source(entry["sourceSha"])
            pid = _validate_service_before(unit, release)
            _validate_live_candidate_files(entry["sourceSha"], runner)
            locations = _permit_locations(runner, entry["sourceSha"])
            require(not locations["permit"].exists() and not locations["permit"].is_symlink(),
                    "ORDER_ENABLE_ALREADY_INSTALLED")
            row.update(status="READY", pid=pid)
        except Exception as error:
            row.update(status="BLOCKED", reason=str(error)[:240])
        rows.append(row)
    return _bundle_readiness_summary(rows)
def _bundle_preflight(*, approval_id: str, run_id: str, token: str,
                      permit_module_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    now_ms = _now_ms()
    public_key = Path("/var/lib/disdex/unified-deploy/owner-approval-public.pem")
    if not public_key.exists():
        public_key = Path("/var/lib/disdex/owner-approval-public.pem")
    root_immutable(public_key)
    from disdex_owner_approval import verify
    payload = verify(
        token, public_key, REPO, BUNDLE_SOURCE_SHA, BUNDLE_SCOPE, OWNER, BUNDLE_PLAN_SHA256,
        now=now_ms // 1000, nonce_dir=None, route="GITHUB_ACTIONS",
        deployment_target=DEPLOYMENT_TARGET, operator_target="DD1296_FINAL_ALLIN_10BPS",
        orders_enabled=True,
    )
    approval_store = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
    approval = _read_bundle_approval_store(approval_store, approval_id, run_id=run_id, now_ms=now_ms)
    rows: list[dict[str, Any]] = []
    for entry in BUNDLE_ENTRIES:
        rows.append(_bundle_preflight_runner(
            approval=approval, token_payload=payload,
            runner=entry["runner"], source_sha=entry["sourceSha"], plan_sha256=entry["planSha256"],
            permit_module_path=permit_module_path,
        ))
    require(len(rows) == 6, "BUNDLE_RUNNER_COUNT_INVALID")
    require({row["runner"] for row in rows} == {entry["runner"] for entry in BUNDLE_ENTRIES},
            "BUNDLE_RUNNER_SET_INVALID")
    hold_raw = rows[0]["holdRaw"]
    require(all(row["holdRaw"] == hold_raw for row in rows), "GLOBAL_HOLD_INCONSISTENT")
    return approval, rows


def _bundle_execute(*, approval_id: str, run_id: str, token: str,
                    permit_module_path: Path) -> dict[str, Any]:
    import fcntl

    approval, first_rows = _bundle_preflight(
        approval_id=approval_id, run_id=run_id, token=token,
        permit_module_path=permit_module_path,
    )
    lock_fd = os.open(EXECUTION_LOCK, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    installed: list[Path] = []
    restarted: list[tuple[str, int]] = []
    stopped_for_lineage: list[tuple[str, int]] = []
    states: list[dict[str, Any]] = first_rows
    activation_paths: list[Path] = []
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _, states = _bundle_preflight(
            approval_id=approval_id, run_id=run_id, token=token,
            permit_module_path=permit_module_path,
        )
        baseline_hold = states[0]["holdRaw"]
        artifacts = build_bundle_activation_artifacts(approval, int(approval["approvedAt"]))
        activation_dir = next(iter(BUNDLE_ACTIVATION_PATHS.values())).parent
        if activation_dir.exists():
            trusted_dir(activation_dir)
        else:
            activation_dir.mkdir(parents=True, exist_ok=False)
            os.chown(activation_dir, 0, 0)
            os.chmod(activation_dir, 0o755)
        for group, path in BUNDLE_ACTIVATION_PATHS.items():
            require(not path.exists() and not path.is_symlink(), "BUNDLE_ACTIVATION_ALREADY_INSTALLED:" + group)
            install_exact(path, canonical(artifacts[group]))
            activation_paths.append(path)
            installed.append(path)
        receipts: list[dict[str, Any]] = []
        for state in states:
            locations = state["locations"]
            previous_pid, lineage_migrations = _prepare_runner_state_lineage(state, run_id=run_id)
            if previous_pid is not None:
                stopped_for_lineage.append((state["unit"], previous_pid))
            now_ms = _now_ms()
            permit = build_runner_permit(
                approval_record=approval, runner=state["runner"], source_sha=state["sourceSha"],
                plan_sha256=state["planSha256"], scope=state["scope"], operation=state["operation"],
                kill_switch=state["hold"], kill_switch_sha256=state["killSwitchSha256"],
                nonce_sha256=state["tokenNonceSha256"], issued_at=now_ms,
                expires_at=now_ms + 30 * 86_400_000,
            )
            overlay = build_common_kill_switch_overlay(
                state["releaseRaw"], runner=state["runner"],
                permit_module_path=str(locations["permit_module"]),
            )
            env = build_env(
                runner=state["runner"], source_sha=state["sourceSha"],
                plan_sha256=state["planSha256"], approval_id=approval_id,
                permit=locations["permit"],
            )
            dropin = build_live_dropin(
                unit=state["unit"], runner=state["runner"], source_sha=state["sourceSha"],
                overlay_source=locations["overlay_source"], base_target=locations["common"],
                env_file=locations["env"],
            )
            for directory in (locations["overlay_dir"], locations["dropin_dir"], locations["receipt"].parent):
                if directory.exists():
                    trusted_dir(directory)
                else:
                    directory.mkdir(parents=True, exist_ok=False)
                    os.chown(directory, 0, 0)
                    os.chmod(directory, 0o755)
            install_exact(locations["overlay_source"], overlay); installed.append(locations["overlay_source"])
            install_exact(locations["permit_module"], state["permitModule"]); installed.append(locations["permit_module"])
            install_exact(locations["env"], env); installed.append(locations["env"])
            install_exact(locations["dropin"], dropin); installed.append(locations["dropin"])
            install_exact(locations["permit"], canonical(permit)); installed.append(locations["permit"])
            systemctl("daemon-reload")
            pid = _restart_service_and_wait(state["unit"], int(state["pid"]))
            restarted.append((state["unit"], pid))
            stopped_for_lineage = [row for row in stopped_for_lineage if row[0] != state["unit"]]
            require(_namespace_hash(pid, locations["overlay_source"]) == sha256(overlay),
                    "RUNNER_OVERLAY_NOT_ACTIVE")
            _validate_live_wiring(state["unit"], state["runner"])
            _validate_operator_activation_after_install(state["sourceSha"], state["runner"])
            hold_after, hold_raw_after, hold_digest_after = _read_hold_for_source(BUNDLE_SOURCE_SHA)
            validate_runner_permit(
                json.loads(locations["permit"].read_bytes()), runner=state["runner"],
                source_sha=state["sourceSha"], plan_sha256=state["planSha256"], scope=state["scope"],
                operation=state["operation"], approval_id=approval_id, kill_switch=hold_after,
                kill_switch_sha256=hold_digest_after, now_ms=_now_ms(),
            )
            require(hold_raw_after == baseline_hold, "GLOBAL_HOLD_CHANGED_DURING_BUNDLE_ENABLE")
            receipt = {
                "schema": "disdex-runner-scoped-order-enable/v1",
                "bundleOperation": BUNDLE_OPERATION, "bundleSourceSha": BUNDLE_SOURCE_SHA,
                "bundlePlanSha256": BUNDLE_PLAN_SHA256,
                "runner": state["runner"], "scope": state["scope"], "operation": state["operation"],
                "approvedSha": state["sourceSha"], "planSha256": state["planSha256"],
                "approvalId": approval_id, "killSwitchSha256": state["killSwitchSha256"],
                "contractRevision": BUNDLE_CONTRACT_REVISION,
                "permitSha256": sha256(canonical(permit)), "overlaySha256": sha256(overlay),
                "moduleSha256": sha256(state["permitModule"]), "environmentSha256": sha256(env),
                "dropinSha256": sha256(dropin), "pid": pid, "venueRead": state["venue"],
                "activationPath": str(_activation_path_for_runner(state["runner"])),
                "activationSha256": sha256(canonical(artifacts[BUNDLE_ACTIVATION_GROUP[state["runner"]]])),
                "lineageMigrations": lineage_migrations,
                "status": "RUNNER_SCOPED_LIVE_CONTRACT_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE",
                "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0, "issuedAt": now_ms,
            }
            install_exact(locations["receipt"], canonical(receipt)); installed.append(locations["receipt"])
            receipts.append(receipt)
        return {
            "status": "STABLE4_RUNNER_BUNDLE_LIVE_CONTRACT_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE",
            "operation": BUNDLE_OPERATION, "scope": BUNDLE_SCOPE,
            "approvedSha": BUNDLE_SOURCE_SHA, "planSha256": BUNDLE_PLAN_SHA256,
            "contractRevision": BUNDLE_CONTRACT_REVISION,
            "approvalId": approval_id, "runners": receipts,
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
        }
    except Exception:
        try:
            for state in reversed(states):
                dropin = state["locations"]["dropin"]
                if dropin.exists():
                    _remove_exact(dropin)
            for path in activation_paths:
                if path.exists():
                    _remove_exact(path)
            if states:
                systemctl("daemon-reload")
            for unit, previous_pid in reversed(restarted):
                try:
                    _restart_service_and_wait(unit, previous_pid, timeout=75)
                except Exception:
                    pass
            restarted_units = {unit for unit, _ in restarted}
            for unit, previous_pid in reversed(stopped_for_lineage):
                if unit in restarted_units:
                    continue
                try:
                    _restart_service_and_wait(unit, previous_pid, timeout=75)
                except Exception:
                    pass
        except Exception:
            pass
        for path in reversed(installed):
            try:
                _remove_exact(path)
            except Exception:
                pass
        for state in states:
            for directory in (state["locations"]["overlay_dir"], state["locations"]["dropin_dir"]):
                try:
                    if directory.exists() and not any(directory.iterdir()):
                        directory.rmdir()
                except Exception:
                    pass
        raise
    finally:
        os.close(lock_fd)


def _remove_exact(path: Path) -> None:
    if not (path.exists() or path.is_symlink()):
        return
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not path.is_symlink(),
            "ROLLBACK_TARGET_UNTRUSTED:" + str(path))
    path.unlink()


def _namespace_hash(pid: int, target: Path) -> str:
    result = subprocess.run(
        ["nsenter", "-t", str(pid), "-m", "--", "sha256sum", str(target)],
        capture_output=True, text=True, timeout=20,
    )
    require(result.returncode == 0 and result.stdout.split(), "RUNNER_OVERLAY_HASH_FAILED")
    return result.stdout.split()[0]


def _execute(*, approval_id: str, run_id: str, token: str, runner: str,
             source_sha: str, plan_sha256: str, scope: str, operation: str,
             permit_module_path: Path) -> dict[str, Any]:
    import fcntl

    first = _preflight(
        approval_id=approval_id, run_id=run_id, token=token, runner=runner,
        source_sha=source_sha, plan_sha256=plan_sha256, scope=scope,
        operation=operation, permit_module_path=permit_module_path,
    )
    lock_fd = os.open(EXECUTION_LOCK, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    locations = first["locations"]
    installed: list[Path] = []
    previous_pid = int(first["pid"])
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        second = _preflight(
            approval_id=approval_id, run_id=run_id, token=token, runner=runner,
            source_sha=source_sha, plan_sha256=plan_sha256, scope=scope,
            operation=operation, permit_module_path=permit_module_path,
        )
        now_ms = _now_ms()
        permit = build_runner_permit(
            approval_record=second["approval"], runner=runner, source_sha=source_sha,
            plan_sha256=plan_sha256, scope=scope, operation=operation,
            kill_switch=second["hold"], kill_switch_sha256=second["killSwitchSha256"],
            nonce_sha256=second["tokenNonceSha256"], issued_at=now_ms,
            expires_at=now_ms + 30 * 86_400_000,
        )
        overlay = build_common_kill_switch_overlay(
            second["releaseRaw"], runner=runner,
            permit_module_path=str(locations["permit_module"]),
        )
        module = second["permitModule"]
        env = build_env(
            runner=runner, source_sha=source_sha, plan_sha256=plan_sha256,
            approval_id=approval_id, permit=locations["permit"],
        )
        dropin = build_dropin(
            unit=second["unit"], overlay_source=locations["overlay_source"],
            base_target=locations["common"], env_file=locations["env"],
        )
        for directory in (locations["overlay_dir"], locations["dropin_dir"],
                          locations["receipt"].parent):
            if directory.exists():
                trusted_dir(directory)
            else:
                directory.mkdir(parents=True, exist_ok=False)
                os.chown(directory, 0, 0)
                os.chmod(directory, 0o755)
        install_exact(locations["overlay_source"], overlay); installed.append(locations["overlay_source"])
        install_exact(locations["permit_module"], module); installed.append(locations["permit_module"])
        install_exact(locations["env"], env); installed.append(locations["env"])
        install_exact(locations["dropin"], dropin); installed.append(locations["dropin"])
        install_exact(locations["permit"], canonical(permit)); installed.append(locations["permit"])
        systemctl("daemon-reload")
        pid = _restart_service_and_wait(second["unit"], previous_pid)
        require(_namespace_hash(pid, locations["overlay_source"]) == sha256(overlay),
                "RUNNER_OVERLAY_NOT_ACTIVE")
        hold_after, hold_raw_after, hold_digest_after = _read_hold_for_source(source_sha)
        validate_runner_permit(
            json.loads(locations["permit"].read_bytes()), runner=runner,
            source_sha=source_sha, plan_sha256=plan_sha256, scope=scope,
            operation=operation, approval_id=approval_id, kill_switch=hold_after,
            kill_switch_sha256=hold_digest_after, now_ms=_now_ms(),
        )
        require(hold_raw_after == second["holdRaw"] and hold_digest_after == second["killSwitchSha256"],
                "GLOBAL_HOLD_CHANGED_DURING_ENABLE")
        receipt = {
            "schema": "disdex-runner-scoped-order-enable/v1",
            "runner": runner, "scope": scope, "operation": operation,
            "approvedSha": source_sha, "planSha256": plan_sha256,
            "approvalId": approval_id, "killSwitchSha256": second["killSwitchSha256"],
            "permitSha256": sha256(canonical(permit)), "overlaySha256": sha256(overlay),
            "moduleSha256": sha256(module), "environmentSha256": sha256(env),
            "dropinSha256": sha256(dropin), "pid": pid, "venueRead": second["venue"],
            "status": "RUNNER_SCOPED_ORDER_ENABLE_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE",
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
            "issuedAt": now_ms,
        }
        install_exact(locations["receipt"], canonical(receipt)); installed.append(locations["receipt"])
        return receipt
    except Exception:
        # Remove only artifacts created by this transaction.  If the restart
        # happened, restore the target unit without touching the GLOBAL HOLD or
        # any other Runner's files.
        try:
            if locations["dropin"].exists():
                _remove_exact(locations["dropin"])
                systemctl("daemon-reload")
                _restart_service_and_wait(first["unit"], previous_pid, timeout=75)
        except Exception:
            pass
        for path in reversed(installed):
            try:
                _remove_exact(path)
            except Exception:
                pass
        for directory in (locations["overlay_dir"], locations["dropin_dir"]):
            try:
                if directory.exists() and not any(directory.iterdir()):
                    directory.rmdir()
            except Exception:
                pass
        raise
    finally:
        os.close(lock_fd)


def _rollback(*, runner: str, source_sha: str) -> dict[str, Any]:
    import fcntl

    require(os.geteuid() == 0, "ROOT_REQUIRED")
    locations = _permit_locations(runner, source_sha)
    receipt = locations["receipt"]
    root_immutable(receipt, mode=0o444)
    value, _ = read_json(receipt)
    require(value.get("status") == "RUNNER_SCOPED_ORDER_ENABLE_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE",
            "ORDER_ENABLE_RECEIPT_INVALID")
    _, hold_raw, hold_digest = _read_hold_for_source(source_sha)
    require(hold_digest == value.get("killSwitchSha256"), "GLOBAL_HOLD_CHANGED_ROLLBACK_REQUIRES_REVIEW")
    lock_fd = os.open(EXECUTION_LOCK, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old_pid = int(_service_property(value.get("unit") or _runner_spec(runner)["unit_template"].format(sha=source_sha), "MainPID") or "0")
        _remove_exact(locations["dropin"])
        systemctl("daemon-reload")
        _restart_service_and_wait(_runner_spec(runner)["unit_template"].format(sha=source_sha), old_pid)
        for key in ("permit", "env", "overlay_source", "permit_module", "receipt"):
            _remove_exact(locations[key])
        for directory in (locations["overlay_dir"], locations["dropin_dir"]):
            try:
                if directory.exists() and not any(directory.iterdir()):
                    directory.rmdir()
            except Exception:
                pass
        return {"status": "RUNNER_SCOPED_ORDER_ENABLE_ROLLED_BACK_GLOBAL_HOLD_UNCHANGED",
                "runner": runner, "holdSha256": sha256(hold_raw),
                "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
    finally:
        os.close(lock_fd)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runner", choices=sorted(RUNNER_SPECS))
    parser.add_argument("--source-sha")
    parser.add_argument("--plan-sha256")
    parser.add_argument("--scope")
    parser.add_argument("--operation")
    parser.add_argument("--approval-id")
    parser.add_argument("--run-id")
    parser.add_argument("--permit-module", default=str(SCRIPT_DIR / "runner-order-permit.ts"))
    parser.add_argument("--read-approval-stdin", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight-readonly", action="store_true")
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    mode.add_argument("--normalize-source", action="store_true")
    mode.add_argument("--bundle-preflight-readonly", action="store_true")
    mode.add_argument("--bundle-execute", action="store_true")
    mode.add_argument("--bundle-normalize", action="store_true")
    mode.add_argument("--bundle-readiness-preflight", action="store_true")
    args = parser.parse_args()
    try:
        if args.bundle_normalize:
            require(os.geteuid() == 0, "ROOT_REQUIRED")
            normalized = []
            for entry in BUNDLE_ENTRIES:
                normalized.append(_normalize_candidate_source(entry["sourceSha"], entry["runner"]))
            result = {"status": "STABLE4_RUNNER_BUNDLE_COMMON_MODULES_IMMUTABLE_NORMALIZED",
                      "runners": normalized, "ordersSent": 0, "cancelsSent": 0,
                      "positionChangesSent": 0}
        elif args.bundle_readiness_preflight:
            result = _bundle_readiness_preflight()
            print(json.dumps(result, sort_keys=True))
            return 0 if result["status"] == "RUNNER_READINESS_PREFLIGHT_PASS" else 1
        elif args.normalize_source:
            require(args.runner and args.source_sha, "NORMALIZE_IDENTITY_REQUIRED")
            result = _normalize_candidate_source(args.source_sha, args.runner)
        elif args.rollback:
            require(args.runner and args.source_sha, "ROLLBACK_IDENTITY_REQUIRED")
            result = _rollback(runner=args.runner, source_sha=args.source_sha)
        elif args.bundle_preflight_readonly or args.bundle_execute:
            require(args.approval_id and args.run_id, "BUNDLE_APPROVAL_INPUT_REQUIRED")
            require(args.read_approval_stdin, "BUNDLE_APPROVAL_INPUT_REQUIRED")
            token = sys.stdin.read(16_385).strip()
            require(token and len(token) <= 16_384, "APPROVAL_TOKEN_INVALID")
            if args.bundle_execute:
                result = _bundle_execute(
                    approval_id=args.approval_id, run_id=args.run_id, token=token,
                    permit_module_path=Path(args.permit_module),
                )
            else:
                approval, rows = _bundle_preflight(
                    approval_id=args.approval_id, run_id=args.run_id, token=token,
                    permit_module_path=Path(args.permit_module),
                )
                result = {
                    "status": "STABLE4_RUNNER_BUNDLE_ORDER_ENABLE_PREFLIGHT_PASS_NOT_LIVE",
                    "operation": BUNDLE_OPERATION, "scope": BUNDLE_SCOPE,
                    "approvedSha": BUNDLE_SOURCE_SHA, "planSha256": BUNDLE_PLAN_SHA256,
                    "approvalId": approval["id"],
                    "runners": [{"runner": row["runner"], "approvedSha": row["sourceSha"],
                                 "planSha256": row["planSha256"], "ordersEnabled": False,
                                 "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
                                for row in rows],
                    "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
                }
        else:
            require(all((args.runner, args.source_sha, args.plan_sha256, args.scope,
                         args.operation, args.approval_id, args.run_id)),
                    "APPROVAL_INPUT_REQUIRED")
            require(args.read_approval_stdin, "APPROVAL_INPUT_REQUIRED")
            token = sys.stdin.read(16_385).strip()
            require(token and len(token) <= 16_384, "APPROVAL_TOKEN_INVALID")
            kwargs = {
                "approval_id": args.approval_id, "run_id": args.run_id,
                "token": token, "runner": args.runner, "source_sha": args.source_sha,
                "plan_sha256": args.plan_sha256, "scope": args.scope,
                "operation": args.operation, "permit_module_path": Path(args.permit_module),
            }
            if args.execute:
                result = _execute(**kwargs)
            else:
                _preflight(**kwargs)
                result = {
                    "status": "RUNNER_SCOPED_ORDER_ENABLE_PREFLIGHT_PASS_NOT_LIVE",
                    "runner": args.runner, "scope": args.scope,
                    "operation": args.operation, "approvedSha": args.source_sha,
                    "ordersEnabled": False, "ordersSent": 0,
                    "cancelsSent": 0, "positionChangesSent": 0,
                }
        print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as error:
        print(json.dumps({
            "status": "RUNNER_SCOPED_ORDER_ENABLE_FAIL_CLOSED",
            "reason": str(error)[:240],
            "ordersSent": 0,
            "cancelsSent": 0,
            "positionChangesSent": 0,
        }, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


