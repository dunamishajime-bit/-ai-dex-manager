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
import math
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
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
V4_HOLD_PATH_ENV = (
    "DISDEX_SHARED_KILL_SWITCH_FILE",
    "DISDEX_V13D_V11EQ_V96_KILL_SWITCH_FILE",
    "DISDEX_V52_ASTER_ONLY_KILL_SWITCH_FILE",
    "DISDEX_V96_KILL_SWITCH_FILE",
    "PENGU_DUAL_LS_V2_KILL_SWITCH_FILE",
)
PERMIT_ROOT = Path("/etc/disdex/runner-order-enable")
ASTER_CONFIRMED_CACHE = "/var/lib/disdex/shared/aster-confirmed-klines-v1"
CANONICAL_MARGIN_GUARD_DIR = "/var/lib/disdex/shared/margin-risk"
CANONICAL_MARGIN_GUARD_ENV = (
    f"DISDEX_V96_V52_MARGIN_GUARD_STATE_DIR={CANONICAL_MARGIN_GUARD_DIR}",
    f"DISDEX_V96_V52_MARGIN_GUARD_STATE_FILE={CANONICAL_MARGIN_GUARD_DIR}/guard-live.json",
)
RELEASE_ROOT = Path("/home/deploy/disdex-trading/releases")
COMMON_MODULE = "lib/disdex-shared-kill-switch.ts"
RUNNER_PERMIT_MODULE_NAME = "runner-order-permit.ts"
OVERLAY_ROOT = Path("/var/lib/disdex/runner-order-enable")
EXECUTION_LOCK = Path("/var/lib/disdex/unified-deploy/deployment-execution.lock")
RECEIPT_ROOT = Path("/var/lib/disdex/unified-deploy/receipts")
LEGACY_ARCHIVE_ROOT = Path("/var/lib/disdex/unified-deploy/retired-order-enable")
ACK = "I_ACK_REAL_MONEY_LIVE_ACTIVATION"

# One Owner approval may cover exactly these six Runner permits.  HYPE is
# intentionally excluded because it has the independent H48 certificate path.
BUNDLE_OPERATION = "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
BUNDLE_SCOPE = "STABLE4_SCOPED_RUNNERS"
BUNDLE_SOURCE_SHA = "faa64802b343fb8815f99293f9b4084c12cc9233"
# SHA-256 of the canonical bytes in config/stable4-dd30-runner-bundle-manifest.json.
BUNDLE_PLAN_SHA256 = "8b113f277bbbac6977b80befa7bbd5f5691bfa649e8e3172a36eea6b656f3c59"

# Pre-auth runtime safety contracts.  These checks are deliberately read-only and
# run before the one-time Owner approval is redeemed.  They also run inside the
# rollback-protected transaction after the scoped permits are installed.
HEARTBEAT_MAX_AGE_MS = 15 * 60_000
HEARTBEAT_FUTURE_SKEW_MS = 60_000
SERVICE_STABILITY_SAMPLE_COUNT = 3
SERVICE_STABILITY_INTERVAL_SECONDS = 2.0
HEARTBEAT_PATH_BY_RUNNER: dict[str, Path] = {
    "V12_V4": Path("/var/lib/disdex/runner-health/heartbeats/v12-v4.json"),
    "PENGU_V8": Path("/var/lib/disdex/runner-health/heartbeats/pengu-v8.json"),
    "QUALITY102_CAUSAL_V1": Path("/var/lib/disdex/runner-health/heartbeats/quality102-causal-v1.json"),
    "V52": Path("/var/lib/disdex/runner-health/heartbeats/v52.json"),
    "FET_BRK48_RESIDUAL": Path("/var/lib/disdex/runner-health/heartbeats/fet-brk48-residual.json"),
    "IDLE_PRIORITY_SHORT": Path("/var/lib/disdex/runner-health/heartbeats/idle-priority-short.json"),
}
MONITOR_ONLY_ORDER_PERMISSIONS = frozenset({
    "DENIED_BLOCKED", "DENIED_GLOBAL_HOLD", "DENIED_HOLD", "DENIED_MONITOR_ONLY",
})
HEARTBEAT_SCHEMA_BY_RUNNER: dict[str, frozenset[str]] = {
    "V52": frozenset({"disdex-runner-heartbeat/v1", "disdex-v52-monitor-heartbeat/v1"}),
}
HEARTBEAT_RUNNER_IDS_BY_RUNNER: dict[str, frozenset[str]] = {
    "V52": frozenset({"V52", "V52_MONITOR"}),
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
    "V12_V4": "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042",
    "PENGU_V8": "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042",
    "QUALITY102_CAUSAL_V1": "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042",
    "V52": "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042",
    "FET_BRK48_RESIDUAL": "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042",
    "IDLE_PRIORITY_SHORT": "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042",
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
    if row.get("goal") is not None:
        expected_goal = {
            "schema": "disdex-owner-purpose-campaign/v1",
            "kind": "RESTORE_RUNNER_LIVE",
            "operation": BUNDLE_OPERATION, "scope": BUNDLE_SCOPE,
            "subject": BUNDLE_SCOPE, "ordersEnabled": True,
            "target": DEPLOYMENT_TARGET,
            "safeguardProfile": "FAIL_CLOSED_SIGNED_ROOT_V1",
        }
        expected_goal["fingerprint"] = sha256(canonical(expected_goal))
        require(row["goal"] == expected_goal, "BUNDLE_GOAL_IDENTITY_MISMATCH")
        require(row.get("operation") == BUNDLE_OPERATION and row.get("scope") == BUNDLE_SCOPE
                and row.get("ordersEnabled") is True and row.get("requestActor") == OWNER,
                "BUNDLE_GOAL_ENVELOPE_MISMATCH")
        require(row.get("status") == "DISPATCHED", "BUNDLE_GOAL_NOT_CLAIMED")
        claim = row.get("goalActiveClaim")
        require(isinstance(claim, dict) and claim.get("runId") == run_id,
                "BUNDLE_GOAL_RUN_MISMATCH")
        require(SHA_RE.fullmatch(str(claim.get("candidateSha", ""))) is not None
                and SHA256_RE.fullmatch(str(claim.get("planSha256", ""))) is not None
                and RUN_ID_RE.fullmatch(str(claim.get("ciRunId", ""))) is not None
                and claim.get("ordersEnabled") is True, "BUNDLE_GOAL_CLAIM_INVALID")
        created, approved, claimed = (row.get("createdAt"), row.get("approvedAt"), claim.get("claimedAt"))
        require(all(type(x) is int and x > 0 for x in (created, approved, claimed, now_ms))
                and created <= approved <= claimed <= now_ms + 30_000,
                "APPROVAL_TIMELINE_INVALID")
        return row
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
    bundle_plan_sha256: str = BUNDLE_PLAN_SHA256,
) -> dict[str, Any]:
    spec = _runner_spec(runner)
    require(isinstance(value, dict), "PERMIT_NOT_OBJECT")
    fields = {
        "schema", "approvedSha", "planSha256", "deploymentTarget", "operation", "scope", "runner", "policy",
        "ordersEnabled", "killSwitchPath", "killSwitchSha256", "approvalId", "approvalNonceSha256",
        "issuedAt", "expiresAt", "operator", "ordersSent", "cancelsSent", "positionChangesSent",
    }
    bundle = value.get("schema") == "disdex-runner-scoped-order-permit/v2"
    if bundle:
        fields.add("bundleActivationPlanSha256")
        require(SHA256_RE.fullmatch(bundle_plan_sha256) is not None
                and value.get("bundleActivationPlanSha256") == bundle_plan_sha256,
                "PERMIT_BUNDLE_PLAN_INVALID")
    require(set(value) == fields, "PERMIT_FIELDS_INVALID")
    require(value.get("schema") in (PERMIT_SCHEMA, "disdex-runner-scoped-order-permit/v2")
            and value.get("approvedSha") == source_sha,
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
    blocked = 'new Error(`SHARED_KILL_SWITCH_ACTIVE:${state.reason || "UNSPECIFIED"}`)'
    if runner == "V12_V4" and "export class SharedKillSwitchActiveError extends Error" in text:
        blocked = 'new SharedKillSwitchActiveError(state.reason || "UNSPECIFIED")'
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
        f"  if (state.active && {allow_expression}) throw {blocked};\n"
        "  return state;\n"
        "}"
    )
    return (text[:start] + replacement + text[end + 1:]).encode("utf-8")



V96_RISK_MODULE = "lib/disdex-v96-live-risk-controls.ts"
V96_PERMIT_RUNNERS = frozenset({"PENGU_V8", "QUALITY102_CAUSAL_V1"})


def build_v96_kill_switch_overlay(base: bytes, *, runner: str, permit_module_path: str) -> bytes:
    """Connect legacy private risk readers to the same exact scoped permit.

    Only the canonical protective HOLD may be skipped for this process.
    FLATTEN, malformed HOLD, wrong runner/SHA/plan, expired or missing permits
    retain the unmodified legacy behavior.
    """
    require(runner in V96_PERMIT_RUNNERS, "V96_PERMIT_RUNNER_NOT_SUPPORTED")
    require(permit_module_path and not any(c in permit_module_path for c in ('\r', '\n', '"')),
            "PERMIT_MODULE_PATH_INVALID")
    spec = _runner_spec(runner)
    text = base.decode("utf-8")
    anchor = '        if (parsed?.active === false) return undefined;'
    require(text.count(anchor) == 1, "V96_KILL_READER_ANCHOR_MISMATCH")
    injected = (
        anchor + "\n"
        '        if (parsed?.active === true && parsed.action === "HOLD_PROTECTED"\n'
        '            && parsed.scope === "GLOBAL"\n'
        '            && await hasValidRunnerOrderPermit({\n'
        '                runtimeSha: process.env.DISDEX_RUNNER_ORDER_SOURCE_SHA || "",\n'
        f'                runner: "{runner}", scope: "{spec["scope"]}", operation: "{spec["operation"]}",\n'
        '                planSha256: process.env.DISDEX_RUNNER_ORDER_PLAN_SHA256 || "",\n'
        '                approvalId: process.env.DISDEX_RUNNER_ORDER_APPROVAL_ID || "",\n'
        '                permitPath: process.env.DISDEX_RUNNER_ORDER_PERMIT_PATH || "",\n'
        '                killSwitchPath: path, now: Date.now(),\n'
        '            })) return undefined;'
    )
    return (f'import {{ hasValidRunnerOrderPermit }} from "{permit_module_path}";\n'
            + text.replace(anchor, injected)).encode("utf-8")


def _install_v96_permit_overlay(state: dict[str, Any], installed: list[Path]) -> bytes | None:
    if state["runner"] not in V96_PERMIT_RUNNERS:
        return None
    locations = state["locations"]
    base = locations["release"] / V96_RISK_MODULE
    st = base.lstat()
    require(stat.S_ISREG(st.st_mode) and not base.is_symlink()
            and st.st_uid == 0 and (st.st_mode & 0o222) == 0
            and st.st_size <= 2_000_000, "V96_SOURCE_NOT_IMMUTABLE")
    content = build_v96_kill_switch_overlay(
        base.read_bytes(), runner=state["runner"],
        permit_module_path=str(locations["permit_module"]),
    )
    install_exact(locations["v96_overlay"], content)
    installed.append(locations["v96_overlay"])
    return content


def _function_body_opening(text: str, start: int) -> int:
    """Find a function body's opening brace, skipping parameter type braces.

    TypeScript functions may contain object types/defaults in their parameter
    list (for example ``options: { consumer?: ... } = {}``).  A plain
    ``text.find('{')`` therefore selects a parameter brace and leaves the old
    function tail behind when building the overlay.  Track parentheses and
    return the first brace outside the parameter list instead.
    """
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
        if ch in ('"', "'", "`"):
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


def _shell_export_live_command(*, source_sha: str, release: str, command: str, include_q102_runtime: bool = False, extra_exports: tuple[str, ...] = ()) -> str:
    """Override stale inherited EnvironmentFile lineage for the live command.

    Some legacy unit templates still load an older release SHA from an
    EnvironmentFile.  systemd then passes that value to the Runner before the
    permit drop-in is evaluated, so the Runner can reject the candidate as a
    runtime SHA mismatch.  Keep the credentials and other inherited settings,
    but explicitly export the immutable candidate lineage in the shell that
    starts the certified live entrypoint.  Values are validated/derived here;
    no operator-provided shell fragments are accepted.
    """
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    require(release == str(RELEASE_ROOT / source_sha), "RELEASE_ROOT_INVALID")
    require(command and "\r" not in command and "\n" not in command, "LIVE_COMMAND_INVALID")
    exports = [
        f"DISDEX_RELEASE_SHA={source_sha}",
        f"DISDEX_RUNTIME_COMMIT_SHA={source_sha}",
        f"DISDEX_RUNTIME_SHA={source_sha}",
        f"DISDEX_RELEASE_ROOT={release}",
        # Legacy EnvironmentFiles can carry the former 5% contract.  Export
        # the adopted 7.5% shared-loss contract in the process launch shell
        # so the LIVE entrypoint cannot inherit a stale value.
        "DISDEX_SHARED_CRYPTO_MAX_DAILY_LOSS_PCT=7.5",
        "PENGU_DUAL_LS_V2_MAX_DAILY_LOSS_PCT=7.5",
    ]
    if include_q102_runtime:
        exports.append(f"DISDEX_Q102_RUNTIME_SHA={source_sha}")
        exports.extend([
            "QUALITY102_CAUSAL_V1_SELECTOR_MODE=CAUSAL_V4",
            "QUALITY102_CAUSAL_V1_SYMBOLS=SUIUSDT,SEIUSDT,APTUSDT,ARBUSDT,OPUSDT,ENAUSDT,ONDOUSDT,FILUSDT,TRXUSDT",
        ])
    # EnvironmentFile entries are evaluated independently of Environment=.
    # Export runner-specific adopted caps in the launch shell too, so a stale
    # legacy cap cannot make a signed LIVE transition fail closed or drift.
    exports.extend(extra_exports)
    script = f"export {' '.join(exports)}; exec {command}"
    return f"/bin/sh -ec {shlex.quote(script)}"


V52_PREORDER_BRIDGE = "scripts/disdex-stable4-python-order-preflight.ts"
V52_INTEGRATED_MANIFEST = "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"
BUNDLE_V52_MANIFEST_SHA256 = "31196a0809a9f67a1261dae4d2dc8a0809ab7078e672a75a7c364de02ec46f65"
CAPACITY_V52_SOURCE_SHA = "6d3fbf99077bddbf7b427c148140cde431217889"
CAPACITY_V52_MANIFEST_SHA256 = "52e09eb9cae395bc93ade3ecae24ddd6c5b55fdcd5c25fd179a3881304e1584d"
P91_GUARD_RUNTIME = "090092c3db4f68b816b73f80384e89b0ef330752"
GUARD_PEER_SOURCE_SHA = "b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba"
IDLE_VOLUME_SOURCE_SHA = "8496943e5a50c091c98b01f41e61b2517ecb8fd0"
IDLE_TIA_PAUSE_SOURCE_SHA = "71ad3dfd14a2746b40bac01113ece132a98e5874"
IDLE_TIA_PAUSE_PREVIOUS_SHA = "4a5718805a0935c9d86d36cddf7010e4a760ca5d"
IDLE_HOLD_RECOVERY_SOURCE_SHA = "3ecb65175ea8546636e251532989ddb3be402a26"
IDLE_HOLD_ALIASES = (
    "DISDEX_V13D_V11EQ_V96_KILL_SWITCH_FILE", "DISDEX_V52_ASTER_ONLY_KILL_SWITCH_FILE",
    "DISDEX_V96_KILL_SWITCH_FILE", "PENGU_DUAL_LS_V2_KILL_SWITCH_FILE",
)
GUARD_PEER_V52_MANIFEST_SHA256 = "c45ea5a870e0cefdf925f4c549d72ba96520bc500e079e5963e2638da649eb55"
BUNDLE_IDLE_ISSUER = "scripts/disdex-idle-r26-operational-issue.ts"
BUNDLE_IDLE_ISSUER_SHA256 = "6367e45f660425d6b0466221edc3012b38664297848505a866b2d9bf41c87261"
BUNDLE_IDLE_CONTROL_ISSUER = "disdex_idle_r26_operational_control_issuer.mjs"
BUNDLE_IDLE_CONTROL_ISSUER_SHA256 = "f1cd309006830a4a9a8a4406f2e0dcfd527d52392f5d11520869273b53f17a01"


def _bundle_file_metadata(path: Path, *, allow_bundle_gid_normalization: bool) -> os.stat_result:
    if not allow_bundle_gid_normalization:
        return root_immutable(path)
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and st.st_gid in (0, 1000)
            and (st.st_mode & 0o222) == 0, "ROOT_FILE_NOT_IMMUTABLE:" + str(path))
    return st


def _verified_v52_bridge_sha256(release: Path, *, allow_bundle_gid_normalization: bool = False) -> str:
    """Bind the V52 Python launcher to the validated Node pre-order contract."""
    pinned_manifest = {BUNDLE_SOURCE_SHA: BUNDLE_V52_MANIFEST_SHA256,
                       CAPACITY_V52_SOURCE_SHA: CAPACITY_V52_MANIFEST_SHA256,
                       GUARD_PEER_SOURCE_SHA: GUARD_PEER_V52_MANIFEST_SHA256}.get(release.name)
    require(not allow_bundle_gid_normalization or pinned_manifest is not None, "V52_BUNDLE_SOURCE_INVALID")
    manifest_path = release / V52_INTEGRATED_MANIFEST
    bridge_path = release / V52_PREORDER_BRIDGE
    manifest_meta = _bundle_file_metadata(manifest_path, allow_bundle_gid_normalization=allow_bundle_gid_normalization)
    bridge_meta = _bundle_file_metadata(bridge_path, allow_bundle_gid_normalization=allow_bundle_gid_normalization)
    require(0 < manifest_meta.st_size <= 256_000, "V52_BRIDGE_MANIFEST_SIZE_INVALID")
    require(0 < bridge_meta.st_size <= 64_000, "V52_BRIDGE_SOURCE_INVALID")
    manifest, manifest_raw = read_json(manifest_path)
    if pinned_manifest is not None:
        require(sha256(manifest_raw) == pinned_manifest, "V52_BUNDLE_MANIFEST_DIGEST_MISMATCH")
    expected = (manifest.get("sourceSha256") or {}).get(V52_PREORDER_BRIDGE)
    raw = bridge_path.read_bytes()
    require(SHA256_RE.fullmatch(str(expected)) is not None
            and sha256(raw.replace(b"\r\n", b"\n")) == expected, "V52_BRIDGE_SOURCE_MISMATCH")
    # Python verifies the exact installed bytes, including line endings.
    return sha256(raw)


def _normalize_bundle_v52_bridge_metadata(release: Path) -> None:
    # Repair only the deployment-group mismatch after the authenticated
    # workflow installs this Root helper. Verify candidate bytes both times.
    bridge_digest = _verified_v52_bridge_sha256(release, allow_bundle_gid_normalization=True)
    for relative in (V52_INTEGRATED_MANIFEST, V52_PREORDER_BRIDGE):
        path = release / relative
        st = _bundle_file_metadata(path, allow_bundle_gid_normalization=True)
        if st.st_gid != 0:
            os.chown(path, 0, 0, follow_symlinks=False)
    require(_verified_v52_bridge_sha256(release) == bridge_digest, "V52_BRIDGE_CHANGED_DURING_NORMALIZATION")


def _live_runtime_contract(*, runner: str, source_sha: str, unit: str,
                           v52_bridge_sha256: str | None = None,
                           gross_environment: dict[str, str] | None = None,
                           confirmed_bars_cache: bool = False, canonical_margin_guard: bool = False) -> tuple[list[str], str]:
    """Return the SHA-pinned LIVE environment and entrypoint for one Runner.

    The monitor cutover installs a later systemd drop-in whose ``ExecStart``
    deliberately launches a shadow/monitor daemon and exports explicit
    ``*_LIVE_* = false`` values.  Installing only the permit therefore cannot
    make an order path live: systemd keeps the monitor command as the effective
    command.  The order permit transaction must replace that command with the
    certified live entrypoint and override only the Runner-specific flags.

    HYPE is intentionally absent.  It has its own H48 certificate/permit path
    and must never be armed by this six-Runner bundle.
    """
    require(runner in RUNNER_SPECS, "RUNNER_LIVE_CONTRACT_NOT_SUPPORTED")
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    release = f"/home/deploy/disdex-trading/releases/{source_sha}"
    dd_runner = {"V12_V4": "V4", "PENGU_V8": "PENGU", "QUALITY102_CAUSAL_V1": "Q102",
                 "V52": "V52", "FET_BRK48_RESIDUAL": "FET", "IDLE_PRIORITY_SHORT": "IDLE"}[runner]
    shared = [
        "Environment=DISDEX_STABLE4_DD_PREORDER_REQUIRED=true",
        f"Environment=DISDEX_STABLE4_DD_RUNNER={dd_runner}",
        "Environment=DISDEX_STABLE4_DD_STATE_PATH=/var/lib/disdex/shared/stable4-live/dd-ledger.json",
        f"Environment=DISDEX_RELEASE_SHA={source_sha}",
        f"Environment=DISDEX_RUNTIME_COMMIT_SHA={source_sha}",
        f"Environment=DISDEX_RUNTIME_SHA={source_sha}",
        f"Environment=DISDEX_RELEASE_ROOT={release}",
        "Environment=DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock",
        "Environment=DISDEX_PENDING_EXPOSURE_REGISTRY_PATH=/var/lib/disdex/shared/pending-exposure.json",
        "Environment=DISDEX_SHARED_CRYPTO_DAILY_RISK_FILE=/var/lib/disdex/shared/crypto-daily-risk.json",
        "Environment=STRICT_PORTFOLIO_PLANNER_ACTIVE=true",
        "Environment=CRYPTO_GROSS_CAP=3.0",
        "Environment=STOCK_GROSS_CAP=4.0",
        "Environment=TOTAL_GROSS_CAP=4.25",
        "Environment=DISDEX_SHARED_CRYPTO_MAX_DAILY_LOSS_PCT=7.5",
    ]
    if canonical_margin_guard:
        shared.extend(f"Environment={assignment}" for assignment in CANONICAL_MARGIN_GUARD_ENV)
    if runner == "V12_V4":
        env = shared + [
            # Preserve the monitor's verified shared budget + candidate broker.
            # EnvironmentFile has no default path; the proxy rejects an empty
            # path before V4 can start. Pin both in the effective launch shell.
            "Environment=DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json",
            f"Environment=DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET=/run/disdex-v4-budget-{source_sha}/budget.sock",
            "Environment=V12_V4_OPERATION_MODE=CERTIFIED",
            "Environment=V12_V4_ORDERS_ENABLED=true",
            f"Environment=V12_V4_LIVE_ACK={source_sha}",
            f"Environment=V12_V4_SERVICE_UNIT={unit}",
            "Environment=V12_V4_HEALTH_STATE_PATH=/var/lib/disdex/v12-v4/heartbeat.json",
            "Environment=V12_BASE_GROSS_CAP=2.0",
            "Environment=V12_DYNAMIC_GROSS_CAP=2.0",
            "Environment=V12_GROSS_CAP=2.0",
            "Environment=PENGU_GROSS_CAP=1.0",
            *(f"Environment={key}={HOLD_PATH.as_posix()}" for key in V4_HOLD_PATH_ENV),
        ]
        command = f"{release}/node_modules/.bin/tsx scripts/v12-v4-production-runner.ts --daemon"
    elif runner == "PENGU_V8":
        env = shared + [
            "Environment=PENGU_DUAL_LS_V2_MODE=LIVE",
            "Environment=PENGU_DUAL_LS_V2_ENABLED=true",
            "Environment=PENGU_DUAL_LS_V2_LIVE_TRADING_ENABLED=true",
            "Environment=PENGU_DUAL_LS_V2_LIVE_EXECUTION_ENABLED=true",
            "Environment=PENGU_DUAL_LS_V2_MAX_GROSS=1.0",
            "Environment=PENGU_DUAL_LS_V2_PORTFOLIO_GROSS_CAP=3.0",
            "Environment=PENGU_DUAL_LS_V2_MAX_DAILY_LOSS_PCT=7.5",
            "Environment=PENGU_DUAL_LS_V2_STATE_DIR=/var/lib/disdex/pengu-dual-ls-v2",
            "Environment=PENGU_DUAL_LS_V2_KILL_SWITCH_FILE=/var/lib/disdex/shared/kill-switch.json",
        ]
        if source_sha == P91_GUARD_RUNTIME:
            env.append("Environment=DISDEX_STABLE4_PENGU_ENTRY_POLICY=P91")
        command = f"{release}/node_modules/.bin/tsx scripts/disdex-pengu-dual-ls-v2-live-runner.ts --daemon"
    elif runner == "QUALITY102_CAUSAL_V1":
        env = shared + [
            "Environment=QUALITY102_CAUSAL_V1_MODE=LIVE",
            "Environment=QUALITY102_CAUSAL_V1_ENABLED=true",
            "Environment=QUALITY102_CAUSAL_V1_LIVE_TRADING_ENABLED=true",
            "Environment=QUALITY102_CAUSAL_V1_LIVE_EXECUTION_ENABLED=true",
            "Environment=QUALITY102_CAUSAL_V1_OPERATOR_ARMED=true",
            "Environment=QUALITY102_CAUSAL_V1_MAX_GROSS=3.0",
            "Environment=QUALITY102_CAUSAL_V1_MAX_DAILY_LOSS_PCT=7.5",
            # Pin the same disjoint HIGH_VOL universe used by the certified
            # monitor wiring. Without this line systemd's older EnvironmentFile
            # can reintroduce Idle-owned symbols and the LIVE runner fails closed
            # before its daemon loop starts (SYMBOL_UNSAFE_BASE_OVERLAP).
            "Environment=QUALITY102_CAUSAL_V1_SELECTOR_MODE=CAUSAL_V4",
            "Environment=QUALITY102_CAUSAL_V1_SYMBOLS=SUIUSDT,SEIUSDT,APTUSDT,ARBUSDT,OPUSDT,ENAUSDT,ONDOUSDT,FILUSDT,TRXUSDT",
            f"Environment=QUALITY102_CAUSAL_V1_LIVE_ACK={source_sha}",
            "Environment=QUALITY102_CAUSAL_V1_STATE_DIR=/var/lib/disdex/quality102-causal-v1",
            "Environment=QUALITY102_CAUSAL_V1_KILL_SWITCH_FILE=/var/lib/disdex/shared/kill-switch.json",
            "Environment=QUALITY102_LIVE_SELECTOR_PARITY=false",
            # This legacy selector flag must stay false; the certified live
            # gate is the three explicit runtime flags above.
            "Environment=QUALITY102_LIVE_ENABLED=false",
            "Environment=QUALITY102_LIVE_BLOCKED_FAIL_CLOSED=true",
        ]
        command = f"{release}/node_modules/.bin/tsx scripts/disdex-quality102-causal-v1-live-runner.ts --daemon"
    elif runner == "V52":
        env = shared + [
            "Environment=DISDEX_V52_MONITOR_ONLY=false",
            "Environment=DISDEX_V52_ASTER_ONLY_LIVE_EXECUTION_ENABLED=true",
            "Environment=DISDEX_V52_ASTER_ONLY_LIVE_ACKNOWLEDGEMENT=I_ACCEPT_REAL_MONEY_V96_V52_ASTER_ONLY",
            "Environment=DISDEX_V52_REAL_TICK_ENABLED=true",
            "Environment=DISDEX_V52_ASTER_ONLY_STATE_DIR=/var/lib/disdex/v52-aster-only",
            "Environment=DISDEX_V52_ASTER_ONLY_KILL_SWITCH_FILE=/var/lib/disdex/shared/kill-switch.json",
            "Environment=DISDEX_V52_CRYPTO_GROSS_CAP=3.0",
            "Environment=DISDEX_V52_STOCK_GROSS_CAP=4.0",
            "Environment=DISDEX_V52_V11_GROSS_CAP=2.0",
            "Environment=DISDEX_V52_V50_GROSS_CAP=2.0",
            "Environment=DISDEX_V52_PORTFOLIO_GROSS_CAP=4.25",
            f"Environment=DISDEX_V52_SERVICE_UNIT={unit}",
        ]
        if v52_bridge_sha256 is not None:
            require(SHA256_RE.fullmatch(v52_bridge_sha256) is not None, "V52_BRIDGE_SOURCE_INVALID")
            env += [
                f"Environment=DISDEX_STABLE4_PY_BRIDGE_SOURCE_SHA={source_sha}",
                f"Environment=DISDEX_STABLE4_PY_BRIDGE_SHA256={v52_bridge_sha256}",
            ]
        command = f"{release}/.venv2/bin/python scripts/disdex_v52_aster_only_live_engine.py --mode live --daemon"
    elif runner == "FET_BRK48_RESIDUAL":
        env = shared + [
            "Environment=FET_BRK48_LIVE_ENABLED=true",
            "Environment=FET_BRK48_STATE_PATH=/var/lib/disdex/fet-brk48-residual/state.json",
            "Environment=DISDEX_SHARED_CRYPTO_DAILY_RISK_FILE=/var/lib/disdex/shared/crypto-daily-risk.json",
            "Environment=DISDEX_TRADE_FILL_NOTIFICATION_ENABLED=true",
            "Environment=DISDEX_TRADE_FILL_NOTIFICATION_MODE=live",
            "Environment=DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH=/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl",
            "Environment=DISDEX_TRADE_FILL_STRATEGY_ID=FET_BRK48_RESIDUAL",
        ]
        command = f"{release}/node_modules/.bin/tsx scripts/disdex-fet-brk48-live-runner.ts --daemon"
    elif runner == "IDLE_PRIORITY_SHORT":
        env = shared + [
            f"Environment=DISDEX_SHARED_KILL_SWITCH_FILE={HOLD_PATH}",
            f"Environment=DISDEX_RUNTIME_SHA={source_sha}",
            f"Environment=DISDEX_RELEASE_ROOT={release}",
            "Environment=DISDEX_IDLE_PRIORITY_MODE=LIVE",
            "Environment=DISDEX_IDLE_PRIORITY_ENABLED=true",
            "Environment=DISDEX_IDLE_PRIORITY_OPERATOR_ARMED=true",
            "Environment=DISDEX_IDLE_PRIORITY_STATE_PATH=/var/lib/disdex/idle-priority/state.json",
            "Environment=DISDEX_IDLE_PRIORITY_DECISION_PATH=/var/lib/disdex/idle-priority/decision.json",
            "Environment=DISDEX_IDLE_PRIORITY_DECISION_DETAILS_PATH=/var/lib/disdex/idle-priority/decision-details.json",
            "Environment=DISDEX_STABLE4_IDLE_ENTRY_POLICY=R26",
            "Environment=DISDEX_IDLE_R26_LIVE_CERTIFIED=true",
            "Environment=DISDEX_IDLE_R26_CERTIFICATE_POLICY=OPERATIONAL_V3",
            f"Environment=DISDEX_IDLE_R26_ENTRY_CERT_PATH=/etc/disdex/runner-order-enable/IDLE_PRIORITY_SHORT/{source_sha}.r26-operational.json",
            f"Environment=DISDEX_OPERATOR_ACTIVATION_PATH=/etc/disdex/runner-order-enable/IDLE_PRIORITY_SHORT/{source_sha}.operator-activation.json",
            "Environment=DISDEX_TRADE_FILL_NOTIFICATION_ENABLED=true",
            "Environment=DISDEX_TRADE_FILL_NOTIFICATION_MODE=live",
            "Environment=DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH=/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl",
            "Environment=DISDEX_TRADE_FILL_STRATEGY_ID=IDLE_PRIORITY_SHORT",
        ]
        command = f"{release}/node_modules/.bin/tsx scripts/disdex-idle-priority-short-live-runner.ts --daemon"
    else:  # pragma: no cover - guarded by the explicit runner set above
        raise ValueError("RUNNER_LIVE_CONTRACT_NOT_SUPPORTED")
    if gross_environment:
        require(runner == "V12_V4" and all(
            re.fullmatch(r"[A-Z][A-Z0-9_]*", key) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value)
            for key, value in gross_environment.items()), "INVALID_V4_GROSS_START_CONTRACT")
        env = [line for line in env if line.removeprefix("Environment=").partition("=")[0] not in gross_environment]
        env.extend(f"Environment={key}={value}" for key, value in gross_environment.items())
    if confirmed_bars_cache:
        env.extend(("Environment=DISDEX_ASTER_SHARED_CLOSED_BARS=true",
                    f"Environment=DISDEX_ASTER_SHARED_CLOSED_BARS_DIR={ASTER_CONFIRMED_CACHE}"))
    # Force the candidate lineage at process launch so stale base-unit
    # EnvironmentFile values cannot make a valid permit fail closed.
    command = _shell_export_live_command(
        source_sha=source_sha,
        release=release,
        command=command,
        include_q102_runtime=runner == "QUALITY102_CAUSAL_V1",
        extra_exports=tuple(line[len("Environment="):] for line in env) + ((
            "PENGU_DUAL_LS_V2_MAX_GROSS=1.0",
            "PENGU_GROSS_CAP=1.0",
            "PENGU_DUAL_LS_V2_PORTFOLIO_GROSS_CAP=3.0",
        ) if runner == "PENGU_V8" else ()),
    )
    return env, command


def build_dropin(*, unit: str, runner: str, source_sha: str,
                 overlay_source: Path, base_target: Path, env_file: Path,
                 gross_environment: dict[str, str] | None = None,
                 confirmed_bars_cache: bool = False, staging: bool = False,
                 canonical_margin_guard: bool = False) -> bytes:
    require(unit.endswith(".service"), "UNIT_INVALID")
    bridge_sha256 = (_verified_v52_bridge_sha256(RELEASE_ROOT / source_sha, allow_bundle_gid_normalization=staging)
                     if runner == "V52" else None)
    env_lines, command = _live_runtime_contract(
        runner=runner, source_sha=source_sha, unit=unit, v52_bridge_sha256=bridge_sha256,
        gross_environment=gross_environment, confirmed_bars_cache=confirmed_bars_cache,
        canonical_margin_guard=canonical_margin_guard,
    )
    state_wiring = ("ReadWritePaths=/var/lib/disdex/pengu-dual-ls-v2\n"
                    if runner == "PENGU_V8" else "")
    if confirmed_bars_cache:
        state_wiring += f"ReadWritePaths={ASTER_CONFIRMED_CACHE}\n"
    if canonical_margin_guard:
        state_wiring += f"ReadWritePaths={CANONICAL_MARGIN_GUARD_DIR}\n"
    if runner == "IDLE_PRIORITY_SHORT":
        state_wiring += "UnsetEnvironment=" + " ".join(IDLE_HOLD_ALIASES) + "\n"
    v96_wiring = (
        f"BindReadOnlyPaths={overlay_source.parent / Path(V96_RISK_MODULE).name}:"
        f"{RELEASE_ROOT / source_sha / V96_RISK_MODULE}\n"
        if runner in V96_PERMIT_RUNNERS else ""
    )
    return (
        "[Service]\n"
        "# Runner-scoped permit overlay; canonical GLOBAL HOLD remains active.\n"
        f"BindReadOnlyPaths={overlay_source}:{base_target}\n"
        f"EnvironmentFile={env_file}\n"
        + v96_wiring + state_wiring + "ReadWritePaths=/var/lib/disdex/runner-health/ticks\n"
        + "WorkingDirectory=/home/deploy/disdex-trading/releases/" + source_sha + "\n"
        + "\n".join(env_lines) + "\n"
        + "# Reset the monitor-only ExecStart only after the exact permit is installed.\n"
        + "ExecStart=\n"
        + f"ExecStart={command}\n"
    ).encode("utf-8")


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


def trusted_dir(path: Path, mode: int | None = None, *, allow_readiness_deploy_group: bool = False) -> None:
    st = path.lstat()
    group_ok = st.st_gid == 0 or (
        allow_readiness_deploy_group and st.st_gid == 1000 and (st.st_mode & 0o222) == 0
    )
    require(stat.S_ISDIR(st.st_mode) and not path.is_symlink() and st.st_uid == 0 and group_ok,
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


H48_PRIVATE_EVIDENCE_ROOT = Path("/var/lib/disdex/unified-deploy")
H48_RUNTIME_EVIDENCE_ROOT = Path("/etc/disdex/stable4/h48-stop8/runtime-public-evidence")


def prepare_h48_runtime_evidence(source_sha: str | None = None) -> Path:
    """Expose only the public verifier key and exact H48 receipts in a private service mount."""
    require(source_sha is None or SHA_RE.fullmatch(source_sha), "H48_PUBLIC_EVIDENCE_SOURCE_INVALID")
    require(os.geteuid() == 0, "H48_PUBLIC_EVIDENCE_ROOT_REQUIRED")
    trusted_dir(H48_RUNTIME_EVIDENCE_ROOT.parent)
    for folder in (H48_RUNTIME_EVIDENCE_ROOT, H48_RUNTIME_EVIDENCE_ROOT / "h48-stop8-issuance"):
        folder.mkdir(mode=0o755, exist_ok=True)
        trusted_dir(folder, mode=0o755)
    paths = [Path("owner-approval-public.pem")]
    if source_sha is not None:
        paths.append(Path("h48-stop8-issuance") / f"{source_sha}.json")
    for relative in paths:
        source = H48_PRIVATE_EVIDENCE_ROOT / relative
        target = H48_RUNTIME_EVIDENCE_ROOT / relative
        meta = root_immutable(source, mode=0o444)
        require(0 < meta.st_size <= 16_384, "H48_PUBLIC_EVIDENCE_SIZE_INVALID")
        content = source.read_bytes()
        if not target.exists() and not target.is_symlink():
            install_exact(target, content)
        root_immutable(target, mode=0o444)
        require(target.read_bytes() == content, "H48_PUBLIC_EVIDENCE_CHANGED")
    return H48_RUNTIME_EVIDENCE_ROOT


def systemctl(*args: str) -> str:
    result = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=40)
    require(result.returncode == 0, "SYSTEMD_FAILED:" + ":".join(args) + ":" + result.stderr[-160:])
    return result.stdout


def _service_property(unit: str, name: str) -> str:
    return systemctl("show", unit, "--property=" + name, "--value").strip()


def _service_runtime_snapshot(unit: str) -> dict[str, Any]:
    """Read one bounded systemd identity snapshot without mutating the unit."""
    try:
        pid = int(_service_property(unit, "MainPID") or "0")
        n_restarts = int(_service_property(unit, "NRestarts") or "0")
    except (TypeError, ValueError) as error:
        raise ValueError("RUNNER_RUNTIME_SNAPSHOT_INVALID") from error
    return {
        "activeState": _service_property(unit, "ActiveState"),
        "subState": _service_property(unit, "SubState"),
        "pid": pid,
        "nRestarts": n_restarts,
        "workingDirectory": _service_property(unit, "WorkingDirectory"),
    }


def _heartbeat_path_for_runner(runner: str) -> Path:
    path = HEARTBEAT_PATH_BY_RUNNER.get(runner)
    require(path is not None, "RUNNER_HEARTBEAT_PATH_UNCONFIGURED:" + runner)
    return path


def _finite_timestamp(value: object, reason: str) -> int:
    require(type(value) in (int, float) and math.isfinite(float(value)) and float(value) > 0, reason)
    return int(value)


def validate_runner_heartbeat(
    value: object,
    *,
    runner: str,
    source_sha: str,
    unit: str,
    now_ms: int | None = None,
    require_monitor_only: bool = False,
) -> dict[str, Any]:
    """Validate a fresh heartbeat bound to the exact Runner and release SHA."""
    require(isinstance(value, dict), "RUNNER_HEARTBEAT_NOT_OBJECT")
    schema = value.get("schema")
    allowed_schemas = HEARTBEAT_SCHEMA_BY_RUNNER.get(runner, frozenset({"disdex-runner-heartbeat/v1"}))
    require(schema in allowed_schemas, "RUNNER_HEARTBEAT_SCHEMA_INVALID")
    allowed_runner_ids = HEARTBEAT_RUNNER_IDS_BY_RUNNER.get(runner, frozenset({runner}))
    require(value.get("runnerId") in allowed_runner_ids, "RUNNER_HEARTBEAT_RUNNER_MISMATCH")
    require(value.get("serviceUnit") == unit, "RUNNER_HEARTBEAT_UNIT_MISMATCH")
    require(value.get("runtimeSha") == source_sha and value.get("expectedSha") == source_sha,
            "RUNNER_HEARTBEAT_SHA_MISMATCH")
    require(value.get("workingDirectory") == str(RELEASE_ROOT / source_sha),
            "RUNNER_HEARTBEAT_WORKDIR_MISMATCH")
    current = _now_ms() if now_ms is None else now_ms
    require(type(current) is int and current > 0, "RUNNER_HEARTBEAT_CLOCK_INVALID")
    heartbeat_at = _finite_timestamp(value.get("heartbeatAt"), "RUNNER_HEARTBEAT_TIMESTAMP_INVALID")
    age = current - heartbeat_at
    require(-HEARTBEAT_FUTURE_SKEW_MS <= age <= HEARTBEAT_MAX_AGE_MS, "RUNNER_HEARTBEAT_STALE")
    last_tick_raw = value.get("lastTickAt")
    last_tick = None if last_tick_raw is None else _finite_timestamp(last_tick_raw, "RUNNER_TICK_TIMESTAMP_INVALID")
    if last_tick is not None:
        tick_age = current - last_tick
        require(-HEARTBEAT_FUTURE_SKEW_MS <= tick_age <= HEARTBEAT_MAX_AGE_MS, "RUNNER_TICK_STALE")
    if require_monitor_only:
        require(value.get("mode") == "MONITOR_ONLY", "RUNNER_NOT_MONITOR_ONLY")
        require(value.get("newOrdersAllowed") is False, "RUNNER_NEW_ORDERS_NOT_DISABLED")
        permission = value.get("orderPermission")
        if permission is None:
            require(
                runner == "V52"
                and schema == "disdex-v52-monitor-heartbeat/v1"
                and value.get("permissionEvaluation") == "MONITOR_ONLY_NO_ORDER_PATH"
                and value.get("status") == "observing",
                "RUNNER_ORDER_PERMISSION_NOT_DENIED",
            )
        else:
            require(permission in MONITOR_ONLY_ORDER_PERMISSIONS, "RUNNER_ORDER_PERMISSION_NOT_DENIED")
    for key in ("mainPid", "nRestarts"):
        if key in value and value[key] is not None:
            require(type(value[key]) is int and value[key] >= 0, "RUNNER_HEARTBEAT_RUNTIME_FIELD_INVALID:" + key)
    for key in ("ordersSent", "cancelsSent", "positionChangesSent"):
        if key in value:
            require(value[key] == 0, "RUNNER_HEARTBEAT_MUTATION_COUNTER:" + key)
    return {
        "runner": runner,
        "heartbeatAt": heartbeat_at,
        "lastTickAt": last_tick,
        "mainPid": value.get("mainPid"),
        "nRestarts": value.get("nRestarts"),
        "mode": value.get("mode"),
        "newOrdersAllowed": value.get("newOrdersAllowed"),
        "orderPermission": value.get("orderPermission"),
    }


def validate_service_runtime_stability(
    *,
    unit: str,
    runner: str,
    source_sha: str,
    expected_pid: int,
    expected_nrestarts: int,
    sample_count: int = SERVICE_STABILITY_SAMPLE_COUNT,
    interval_seconds: float = SERVICE_STABILITY_INTERVAL_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
    heartbeat_path: Path | None = None,
    require_monitor_only: bool = False,
) -> dict[str, Any]:
    """Require one PID/restart identity and fresh heartbeat across samples."""
    require(sample_count >= 2 and interval_seconds >= 0, "RUNNER_STABILITY_CONFIG_INVALID")
    require(expected_pid > 100 and expected_nrestarts >= 0, "RUNNER_STABILITY_EXPECTATION_INVALID")
    heartbeats: list[dict[str, Any]] = []
    for index in range(sample_count):
        if index:
            sleep_fn(interval_seconds)
        snapshot = _service_runtime_snapshot(unit)
        require(snapshot["activeState"] == "active" and snapshot["subState"] == "running",
                "RUNNER_UNIT_NOT_STABLE")
        require(snapshot["pid"] == expected_pid, "RUNNER_PID_CHANGED")
        require(snapshot["nRestarts"] == expected_nrestarts, "RUNNER_RESTART_COUNT_CHANGED")
        require(snapshot["workingDirectory"] == str(RELEASE_ROOT / source_sha), "RUNNER_WORKDIR_CHANGED")
        if heartbeat_path is not None:
            value, _ = read_json(heartbeat_path)
            checked = validate_runner_heartbeat(
                value, runner=runner, source_sha=source_sha, unit=unit,
                now_ms=_now_ms(), require_monitor_only=require_monitor_only,
            )
            if checked["mainPid"] is not None:
                require(checked["mainPid"] == snapshot["pid"], "RUNNER_HEARTBEAT_PID_MISMATCH")
            if checked["nRestarts"] is not None:
                require(checked["nRestarts"] == snapshot["nRestarts"], "RUNNER_HEARTBEAT_RESTART_COUNT_MISMATCH")
            heartbeats.append(checked)
    latest = heartbeats[-1] if heartbeats else {}
    return {
        "samples": sample_count,
        "pid": expected_pid,
        "nRestarts": expected_nrestarts,
        "heartbeatAt": latest.get("heartbeatAt"),
        "lastTickAt": latest.get("lastTickAt"),
    }


ASTER_RATE_BUDGET_PATH = Path("/var/lib/disdex/shared/aster-rate-budget.json")


def wait_for_aster_rate_budget_quiet(
    *,
    path: Path = ASTER_RATE_BUDGET_PATH,
    quiet_horizon_ms: int = 500,
    max_attempts: int = 40,
    quiet_consecutive: int = 3,
    now_ms: Callable[[], float] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> None:
    """Wait for the shared Aster budget to be stable before signed GETs.

    The readiness preflight and the Root transaction both perform the same
    four-request signed account diagnostic.  Without a quiet window, the
    second diagnostic can race the first (or a Runner's request) and fail
    closed as a transient global-budget saturation.  This helper only reads
    the shared coordination file and never changes venue or order state.
    """
    if quiet_horizon_ms < 0 or max_attempts <= 0 or quiet_consecutive <= 0:
        raise ValueError("ASTER_GLOBAL_RATE_BUDGET_CONFIG_INVALID")
    clock = now_ms or (lambda: time.time() * 1000)
    sleeper = sleep_fn or time.sleep
    lock_paths = (Path(str(path) + ".lock"), Path(str(path) + ".lock.recovery"))
    consecutive = 0
    for attempt in range(max_attempts):
        if any(lock_path.exists() for lock_path in lock_paths):
            consecutive = 0
        else:
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (FileNotFoundError, OSError, json.JSONDecodeError) as error:
                raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_INVALID") from error
            if not isinstance(state, dict) or state.get("schema") != "disdex-aster-rate-budget/v1":
                raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_INVALID")
            try:
                next_allowed_at = float(state["nextAllowedAt"])
                raw_cooldown_until = state.get("cooldownUntil", 0)
                # The shared writer emits null when no venue cooldown is active.
                # Treat that documented idle value as zero; non-null values must
                # still be finite, non-negative numbers and remain fail-closed.
                cooldown_until = 0.0 if raw_cooldown_until is None else float(raw_cooldown_until)
            except (KeyError, TypeError, ValueError) as error:
                raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_INVALID") from error
            if (
                not math.isfinite(next_allowed_at)
                or next_allowed_at < 0
                or not math.isfinite(cooldown_until)
                or cooldown_until < 0
            ):
                raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_INVALID")
            blocked_until = max(next_allowed_at, cooldown_until)
            if max(0.0, blocked_until - float(clock())) <= quiet_horizon_ms:
                consecutive += 1
                if consecutive >= quiet_consecutive:
                    return
            else:
                consecutive = 0
        if attempt + 1 < max_attempts:
            sleeper(1.0)
    raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_NOT_QUIET")


def _safe_flat_get(release: Path) -> dict[str, Any]:
    """Run the existing signed read-only account diagnostic.

    This is only called by the root preflight/execute path.  The command is
    intentionally the repository's read-only diagnostic and rejects any
    non-zero mutation counters or non-empty venue state.
    """
    command = (
        "set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env "
        "/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . \"$f\"; done; set +a; "
        "export DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock "
        "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; "
        f"exec /usr/bin/node {release}/node_modules/tsx/dist/cli.mjs "
        "scripts/disdex-aster-readonly-account-diagnostic.ts"
    )
    for attempt in range(3):
        wait_for_aster_rate_budget_quiet()
        result = subprocess.run(["/bin/bash", "-c", command], cwd=str(release), capture_output=True, text=True, timeout=55)
        if result.returncode == 0:
            break
        # Retry only the same explicit local pre-request rejection recognized
        # by the formal monitor cutover. Never replay a venue failure.
        failures = [line for line in result.stderr.splitlines() if line.startswith("{")]
        try:
            failure = json.loads(failures[-1]) if failures else {}
        except ValueError:
            failure = {}
        require(isinstance(failure, dict) and failure.get("status") == "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_FAIL_CLOSED",
                "ASTER_SIGNED_GET_FAILED")
        saturation = re.fullmatch(r"ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,9})", str(failure.get("message", "")))
        require(saturation is not None, "ASTER_SIGNED_GET_FAILED")
        budget, _ = read_json(ASTER_RATE_BUDGET_PATH)
        cooldown = budget.get("cooldownUntil")
        require(cooldown is None or type(cooldown) in (int, float) and 0 <= cooldown <= _now_ms(),
                "ASTER_SIGNED_GET_COOLDOWN")
        require(attempt < 2, "ASTER_SIGNED_GET_BUDGET_SATURATED")
        time.sleep(min(6.0, max(1.0, int(saturation[1]) / 1000)))
    rows = [line for line in result.stdout.splitlines() if line.startswith("{")]
    require(rows, "ASTER_SIGNED_GET_EMPTY")
    value = json.loads(rows[-1])
    require(value.get("status") == "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "ASTER_SIGNED_GET_NOT_PASS")
    require(all(value.get(k) == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
            "DIAGNOSTIC_NOT_READ_ONLY")
    observed = value.get("observedAt")
    require(type(observed) is int and 0 < observed <= _now_ms() and _now_ms() - observed <= 120_000,
            "ASTER_SIGNED_GET_TIMESTAMP_INVALID")
    positions, orders = value.get("positions"), value.get("openOrders")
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


def _wait_service_stable(unit: str, previous_pid: int, timeout: int = 90) -> int:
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


def _restart_service_and_wait(unit: str, previous_pid: int, timeout: int = 90) -> int:
    """Restart one scoped Runner and require a fresh, stable PID.

    Keeping the restart and freshness check in one helper makes the execute
    transaction auditable: every order-enable path uses the same fail-closed
    service transition and no caller can accidentally restart without waiting
    for a new heartbeat-capable process.
    """
    systemctl("restart", unit)
    return _wait_service_stable(unit, previous_pid, timeout=timeout)



FET_STATE_PATH = Path("/var/lib/disdex/fet-brk48-residual/state.json")


def _validate_flat_fet_state_for_lineage(value: dict[str, Any], *, from_sha: str,
                                         to_sha: str, require_change: bool = True) -> None:
    """Allow only an explicitly flat FET state to cross a release boundary.

    The scoped order-enable transaction starts the certified LIVE FET entrypoint.
    That entrypoint intentionally rejects a state document owned by a different
    runtime SHA.  We therefore use the repository's flat-state migrator, but only
    after proving that there is no pending/manual-review/position state to carry
    across.  A non-flat state remains fail-closed and must use the signed active
    migration path with an independent STOP/venue proof.
    """
    require(SHA_RE.fullmatch(from_sha) is not None, "FET_STATE_SOURCE_SHA_INVALID")
    require(SHA_RE.fullmatch(to_sha) is not None, "FET_STATE_TARGET_SHA_INVALID")
    if require_change:
        require(from_sha != to_sha, "FET_STATE_SHA_UNCHANGED")
    require(value.get("schema") == "fet-brk48-residual-state/v1",
            "FET_STATE_SCHEMA_INVALID")
    require(value.get("strategyId") == "FET_BRK48_RESIDUAL",
            "FET_STATE_STRATEGY_INVALID")
    require(str(value.get("runtimeCommitSha", "")).lower() == from_sha,
            "FET_STATE_SOURCE_SHA_MISMATCH")
    require(value.get("pending") in (None, False), "FET_STATE_PENDING_PRESENT")
    require(value.get("manualReview") in (None, False), "FET_STATE_MANUAL_REVIEW_PRESENT")
    require(value.get("position") in (None, False), "FET_STATE_POSITION_PRESENT")
    active_positions = value.get("activePositions")
    require(active_positions in (None, []) or active_positions == {},
            "FET_STATE_ACTIVE_POSITIONS_PRESENT")



def _trusted_runtime_component(path: Path, *, label: str) -> None:
    """Check one runtime-path component without following untrusted escapes."""
    try:
        st = path.lstat()
    except (FileNotFoundError, OSError) as error:
        raise ValueError("FET_STATE_MIGRATOR_RUNTIME_MISSING") from error
    require(st.st_uid == 0, "FET_STATE_MIGRATOR_RUNTIME_OWNER_INVALID:" + label)
    if stat.S_ISLNK(st.st_mode):
        # Symlink permission bits are not meaningful; its resolved prefix is
        # checked separately and must stay under the immutable release root.
        return
    require(stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode),
            "FET_STATE_MIGRATOR_RUNTIME_TYPE_INVALID:" + label)
    # Root may update a release-owned runtime during the signed transaction;
    # no deploy/non-root actor may write any component in the chain.
    require((st.st_mode & 0o022) == 0,
            "FET_STATE_MIGRATOR_RUNTIME_WRITABLE:" + label)


def _validate_tsx_runtime_for_release(*, release: Path, tsx: Path,
                                      allow_bundle_gid_normalization: bool = False) -> Path:
    """Resolve the candidate tsx runtime through trusted release symlinks.

    Deployments share immutable node_modules trees between releases.  The old
    check incorrectly required the final target to remain under the candidate
    SHA directory, so a valid chain (candidate -> previous release -> shared
    release) was rejected.  Every lexical and resolved prefix is still proven
    root-owned, non-writable, marker-bound, and inside RELEASE_ROOT.
    """
    trusted_release_root(RELEASE_ROOT)
    staged_sources = {RELEASE_ROOT / BUNDLE_SOURCE_SHA, RELEASE_ROOT / P91_GUARD_RUNTIME}
    require(not allow_bundle_gid_normalization or release in staged_sources,
            "BUNDLE_READINESS_RELEASE_INVALID")
    root = RELEASE_ROOT.resolve(strict=True)
    try:
        release_resolved = release.resolve(strict=True)
    except (FileNotFoundError, OSError) as error:
        raise ValueError("FET_STATE_MIGRATOR_RUNTIME_MISSING") from error
    require(release_resolved == release and release_resolved.is_relative_to(root),
            "FET_STATE_MIGRATOR_RUNTIME_RELEASE_INVALID")
    if allow_bundle_gid_normalization:
        trusted_dir(release, allow_readiness_deploy_group=True)
    else:
        trusted_dir(release)
    try:
        lexical_relative = tsx.relative_to(root)
    except ValueError as error:
        raise ValueError("FET_STATE_MIGRATOR_RUNTIME_MISSING") from error

    prefixes: list[Path] = []
    current = root
    for part in lexical_relative.parts:
        current = current / part
        prefixes.append(current)
        try:
            resolved_prefix = current.resolve(strict=True)
        except (FileNotFoundError, OSError) as error:
            raise ValueError("FET_STATE_MIGRATOR_RUNTIME_MISSING") from error
        require(resolved_prefix.is_relative_to(root),
                "FET_STATE_MIGRATOR_RUNTIME_ESCAPE")
        prefixes.append(resolved_prefix)

    try:
        resolved = tsx.resolve(strict=True)
    except (FileNotFoundError, OSError) as error:
        raise ValueError("FET_STATE_MIGRATOR_RUNTIME_MISSING") from error
    require(resolved.is_relative_to(root),
            "FET_STATE_MIGRATOR_RUNTIME_ESCAPE")
    resolved_parts = resolved.relative_to(root).parts
    require(
        len(resolved_parts) >= 5
        and resolved_parts[-4:] == ("node_modules", "tsx", "dist", "cli.mjs"),
        "FET_STATE_MIGRATOR_RUNTIME_SHAPE_INVALID",
    )

    # Validate the source path and the fully resolved path, including every
    # release-hop introduced by a symlink.
    resolved_prefixes: list[Path] = []
    current = root
    for part in resolved_parts:
        current = current / part
        resolved_prefixes.append(current)
    for component in (*prefixes, *resolved_prefixes):
        _trusted_runtime_component(component, label=str(component))

    release_shas: set[str] = set()
    for component in prefixes:
        try:
            relative = component.resolve(strict=True).relative_to(root)
        except (FileNotFoundError, OSError, ValueError):
            continue
        if relative.parts and SHA_RE.fullmatch(relative.parts[0]):
            release_shas.add(relative.parts[0])
    for component in (release, resolved):
        try:
            relative = component.resolve(strict=True).relative_to(root)
        except (FileNotFoundError, OSError, ValueError):
            continue
        if relative.parts and SHA_RE.fullmatch(relative.parts[0]):
            release_shas.add(relative.parts[0])
    for sha in sorted(release_shas):
        release_dir = root / sha
        marker = release_dir / ".disdex-release-sha"
        if allow_bundle_gid_normalization and release_dir == release:
            _bundle_file_metadata(marker, allow_bundle_gid_normalization=True)
        else:
            trusted_dir(release_dir)
            root_immutable(marker)
        require(marker.read_text(encoding="utf-8").strip() == sha,
                "FET_STATE_MIGRATOR_RELEASE_MARKER_INVALID")

    return resolved


def _migrate_flat_fet_state_if_needed(*, source_sha: str,
                                      venue: dict[str, Any],
                                      backup_path: Path | None = None) -> dict[str, Any]:
    """Migrate a flat FET lineage through the candidate release's signed tool.

    This is deliberately executed only after the bundle's signed read-only venue
    proof and Owner token have passed.  It never creates/cancels orders and does
    not touch a non-flat state.  The migrator writes its own byte-identical
    backup and atomic readback; no direct JSON edit is performed here.
    """
    require(not venue.get("positions") and not venue.get("orders"),
            "FET_STATE_MIGRATION_REQUIRES_FLAT_VENUE")
    if not FET_STATE_PATH.exists():
        return {"status": "FET_STATE_LINEAGE_ABSENT", "ordersSent": 0,
                "cancelsSent": 0, "positionChangesSent": 0}
    state, before_raw = read_json(FET_STATE_PATH)
    from_sha = str(state.get("runtimeCommitSha", "")).strip().lower()
    if from_sha == source_sha:
        return {"status": "FET_STATE_LINEAGE_ALREADY_CURRENT", "sourceSha": source_sha,
                "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
    _validate_flat_fet_state_for_lineage(state, from_sha=from_sha, to_sha=source_sha)
    release = RELEASE_ROOT / source_sha
    tsx = release / "node_modules" / ".bin" / "tsx"
    migrator = release / "scripts" / "disdex-flat-state-sha-migrate.ts"
    resolved_tsx = _validate_tsx_runtime_for_release(release=release, tsx=tsx)
    argv = [str(resolved_tsx), str(migrator), "--strategy", "FET", "--state-path", str(FET_STATE_PATH),
            "--from-sha", from_sha, "--to-sha", source_sha]
    if backup_path is not None:
        trusted_dir(backup_path.parent, mode=0o700)
        require(backup_path.parent.resolve() == backup_path.parent
                and not backup_path.exists() and not backup_path.is_symlink(),
                "FET_STATE_LINEAGE_BACKUP_UNTRUSTED")
        argv.extend(["--backup-path", str(backup_path)])
    result = subprocess.run(argv, cwd=str(release), capture_output=True, text=True, timeout=45)
    require(result.returncode == 0,
            "FET_STATE_LINEAGE_MIGRATION_FAILED:" + (result.stderr or result.stdout)[-240:])
    try:
        migration = json.loads((result.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError) as error:
        raise RuntimeError("FET_STATE_LINEAGE_MIGRATION_OUTPUT_INVALID") from error
    require(migration.get("status") == "FLAT_STATE_SHA_MIGRATE_PASS",
            "FET_STATE_LINEAGE_MIGRATION_NOT_CONFIRMED")
    require(migration.get("fromSha") == from_sha and migration.get("toSha") == source_sha,
            "FET_STATE_LINEAGE_MIGRATION_IDENTITY_INVALID")
    if backup_path is not None:
        require(migration.get("backupPath") == str(backup_path)
                and read_json(backup_path)[1] == before_raw
                and all(migration.get(key) == 0 for key in ("ordersSent", "cancelsSent", "positionChangesSent")),
                "FET_STATE_LINEAGE_BACKUP_OR_PROOF_INVALID")
    after, _ = read_json(FET_STATE_PATH)
    _validate_flat_fet_state_for_lineage(
        after, from_sha=source_sha, to_sha=source_sha, require_change=False,
    )
    require(str(after.get("runtimeCommitSha", "")).lower() == source_sha,
            "FET_STATE_LINEAGE_READBACK_SHA_INVALID")
    return {
        "status": "FET_STATE_LINEAGE_MIGRATED_FLAT",
        "fromSha": from_sha, "toSha": source_sha,
        "backupPath": migration.get("backupPath"),
        "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
    }


IDLE_LIVE_STATE_PATH = Path("/var/lib/disdex/idle-priority/state.json")
IDLE_RESIDUAL_LIVE_STATE_PATH = Path("/var/lib/disdex/idle-priority/residual-long-state.json")
IDLE_PREVIOUS_RUNTIME_SHA = "8de75d21b838e495af70744f6381717ba5048292"
IDLE_RECENT_MONITOR_LINEAGE_SHA = "f7da3b96b012a30ecbaa96f5c670ded5fee4020a"
IDLE_RESIDUAL_F7_ARCHIVE_SHA256 = "2f1fd938f9964a8cda3521d6becd9c2ccedf32cdc72bbe9f42eed49fb03d764a"
IDLE_PRECEDING_BUNDLE_LINEAGE_SHA = "11aae8ed3f5bad555dd71cb997c27a28b51b8fc3"
IDLE_VERIFIED_PRODUCTION_LINEAGE_SHA = "2609d22c25e20ea048eb6eca5be477c88597ff9c"
IDLE_STATE_MIGRATOR_SHA256 = "bc68fb0c0d0f47306535f7b2bac45407641b6751061bba7402e0a850b7e85e32"
IDLE_RESIDUAL_STATE_MIGRATOR_SHA256 = "d0bbbbf9ebaf7b7680e987b07525908ca8a34d61f54e43410bd9e717d1431313"


def _validate_idle_flat_lineage(value: dict[str, Any], source_sha: str, *, residual: bool = False) -> None:
    schema = "disdex-idle-residual-long-state/v1" if residual else "disdex-idle-priority-state/v2"
    require(value.get("schema") == schema
            and value.get("runtimeSha") == source_sha, "IDLE_STATE_LINEAGE_IDENTITY_INVALID")
    flat = ("position" in value and value["position"] is None and value.get("positions") in (None, [])) \
        if residual else value.get("positions") == []
    require(flat and value.get("pending") is None
            and value.get("manualReview") is None, "IDLE_STATE_LINEAGE_NOT_FLAT")
    require((residual or isinstance(value.get("lastAcceptedBySymbol"), dict))
            and isinstance(value.get("failures"), list) and len(value["failures"]) <= 100
            and type(value.get("updatedAt")) is int and value["updatedAt"] > 0,
            "IDLE_STATE_LINEAGE_HISTORY_INVALID")


def _validate_idle_lineage_readback(before: dict[str, Any], after: dict[str, Any], target: str, *,
                                    residual: bool = False) -> None:
    _validate_idle_flat_lineage(after, target, residual=residual)
    history = lambda value: {k: v for k, v in value.items() if k not in ("runtimeSha", "updatedAt")}
    require(history(before) == history(after), "IDLE_STATE_LINEAGE_HISTORY_CHANGED")


def _read_idle_flat_lineage(source_sha: str, *, residual: bool = False) -> tuple[dict[str, Any] | None, bytes]:
    require(source_sha in (BUNDLE_SOURCE_SHA, CAPACITY_V52_SOURCE_SHA, GUARD_PEER_SOURCE_SHA, IDLE_VOLUME_SOURCE_SHA,
                           IDLE_TIA_PAUSE_SOURCE_SHA, IDLE_HOLD_RECOVERY_SOURCE_SHA), "IDLE_STATE_LINEAGE_TARGET_INVALID")
    path = IDLE_RESIDUAL_LIVE_STATE_PATH if residual else IDLE_LIVE_STATE_PATH
    if not path.exists() and not path.is_symlink():
        require(not residual, "IDLE_RESIDUAL_STATE_LINEAGE_ABSENT")
        return None, b""
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid in (0,1000)
            and not meta.st_mode & 0o022 and 0 < meta.st_size <= 2_000_000,
            "IDLE_STATE_LINEAGE_FILE_UNSAFE")
    before, before_raw = read_json(path)
    from_sha = before.get("runtimeSha")
    if source_sha == IDLE_HOLD_RECOVERY_SOURCE_SHA:
        require(from_sha in (IDLE_TIA_PAUSE_SOURCE_SHA, source_sha), "IDLE_HOLD_RECOVERY_PREDECESSOR_INVALID")
        _validate_idle_flat_lineage(before, from_sha, residual=residual)
        return before, before_raw
    if source_sha == IDLE_TIA_PAUSE_SOURCE_SHA:
        require(from_sha in (IDLE_TIA_PAUSE_PREVIOUS_SHA, source_sha), "IDLE_TIA_PAUSE_PREDECESSOR_INVALID")
        _validate_idle_flat_lineage(before, from_sha, residual=residual)
        return before, before_raw
    if source_sha in (GUARD_PEER_SOURCE_SHA, IDLE_VOLUME_SOURCE_SHA):
        require(from_sha in (CAPACITY_V52_SOURCE_SHA, GUARD_PEER_SOURCE_SHA, source_sha), "IDLE_STATE_LINEAGE_IDENTITY_INVALID")
        _validate_idle_flat_lineage(before, from_sha, residual=residual)
        return before, before_raw
    if source_sha == CAPACITY_V52_SOURCE_SHA:
        require(from_sha in (BUNDLE_SOURCE_SHA, CAPACITY_V52_SOURCE_SHA), "IDLE_STATE_LINEAGE_IDENTITY_INVALID")
        _validate_idle_flat_lineage(before, from_sha, residual=residual)
        return before, before_raw
    if residual and from_sha == IDLE_RECENT_MONITOR_LINEAGE_SHA:
        # The prior bundle migrated the flat residual journal before its
        # process rollback. Prove that only its runtime identity changed.
        archived_path = path.with_name(path.name + ".before-" + from_sha)
        archived_meta = archived_path.lstat()
        require(stat.S_ISREG(archived_meta.st_mode) and archived_meta.st_uid == 0
                and stat.S_IMODE(archived_meta.st_mode) == 0o600
                and 0 < archived_meta.st_size <= 2_000_000, "IDLE_RESIDUAL_PREDECESSOR_ARCHIVE_UNTRUSTED")
        prior, prior_raw = read_json(archived_path)
        require(sha256(prior_raw) == IDLE_RESIDUAL_F7_ARCHIVE_SHA256, "IDLE_RESIDUAL_PREDECESSOR_ARCHIVE_MISMATCH")
        _validate_idle_flat_lineage(prior, IDLE_PREVIOUS_RUNTIME_SHA, residual=True)
        _validate_idle_lineage_readback(prior, before, from_sha, residual=True)
        return before, before_raw
    allowed = (source_sha, IDLE_PREVIOUS_RUNTIME_SHA)
    if not residual:
        allowed += (IDLE_VERIFIED_PRODUCTION_LINEAGE_SHA, IDLE_PRECEDING_BUNDLE_LINEAGE_SHA, IDLE_RECENT_MONITOR_LINEAGE_SHA)
    require(from_sha in allowed,
            "IDLE_STATE_LINEAGE_IDENTITY_INVALID")
    _validate_idle_flat_lineage(before, from_sha, residual=residual)
    return before, before_raw


def _migrate_idle_execution_lineage(*, source_sha: str, venue: dict[str, Any],
                                    residual: bool = False,
                                    backup_path: Path | None = None) -> dict[str, Any]:
    require(source_sha in (BUNDLE_SOURCE_SHA, CAPACITY_V52_SOURCE_SHA, GUARD_PEER_SOURCE_SHA, IDLE_VOLUME_SOURCE_SHA,
                           IDLE_TIA_PAUSE_SOURCE_SHA, IDLE_HOLD_RECOVERY_SOURCE_SHA)
            and venue.get("positions") == venue.get("orders") == 0
            and type(venue.get("observedAt")) is int and 0 <= _now_ms() - venue["observedAt"] <= 120_000,
            "IDLE_STATE_LINEAGE_REQUIRES_FRESH_SIGNED_FLAT")
    path = IDLE_RESIDUAL_LIVE_STATE_PATH if residual else IDLE_LIVE_STATE_PATH
    before, before_raw = _read_idle_flat_lineage(source_sha, residual=residual)
    if before is None:
        return {"status":"IDLE_STATE_LINEAGE_ABSENT"}
    from_sha = before["runtimeSha"]
    if from_sha == source_sha:
        return {"status":"IDLE_STATE_SHA_MIGRATE_ALREADY_CURRENT","toSha":source_sha}
    release = RELEASE_ROOT / source_sha
    script = release / ("scripts/disdex-idle-residual-long-state-migrate.ts" if residual
                        else "scripts/disdex-idle-priority-short-state-migrate.ts")
    script_digest = IDLE_RESIDUAL_STATE_MIGRATOR_SHA256 if residual else IDLE_STATE_MIGRATOR_SHA256
    _trusted_runtime_component(script, label="IDLE_STATE_MIGRATOR")
    require(sha256(script.read_bytes().replace(b"\r\n", b"\n")) == script_digest,
            "IDLE_STATE_LINEAGE_MIGRATOR_DIGEST_MISMATCH")
    tsx = _validate_tsx_runtime_for_release(release=release, tsx=release / "node_modules/.bin/tsx")
    backup = backup_path or path.with_name(path.name + ".before-" + source_sha)
    if backup_path is not None:
        trusted_dir(backup.parent, mode=0o700)
        require(backup.parent.resolve() == backup.parent, "IDLE_STATE_LINEAGE_BACKUP_UNTRUSTED")
    require(not backup.exists() and not backup.is_symlink() and path.read_bytes() == before_raw,
            "IDLE_STATE_LINEAGE_SOURCE_OR_BACKUP_CHANGED")
    result = subprocess.run([str(tsx), str(script), "--state-path", str(path),
        "--to-sha", source_sha, "--backup-path", str(backup)],
        cwd=release, capture_output=True, text=True, timeout=45)
    require(result.returncode == 0, "IDLE_STATE_LINEAGE_MIGRATOR_FAILED")
    proof = json.loads(result.stdout.strip().splitlines()[-1])
    status = "IDLE_RESIDUAL_STATE_SHA_MIGRATE_PASS" if residual else "IDLE_STATE_SHA_MIGRATE_PASS"
    require(proof.get("status") == status
            and proof.get("fromSha") == from_sha and proof.get("toSha") == source_sha
            and all(proof.get(k) == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent"))
            and backup.read_bytes() == before_raw, "IDLE_STATE_LINEAGE_BACKUP_OR_PROOF_INVALID")
    _validate_idle_lineage_readback(before, read_json(path)[0], source_sha, residual=residual)
    return {"status":proof["status"],"fromSha":proof["fromSha"],"toSha":source_sha}


def _migrate_v4_execution_lineage_if_needed(*, source_sha: str,
                                            venue: dict[str, Any]) -> dict[str, Any]:
    """Reuse the release's lossless, signed-reconciliation migration."""
    require(not venue.get("positions") and not venue.get("orders"),
            "V4_LINEAGE_REQUIRES_FLAT_VENUE")
    path = Path("/var/lib/disdex/v12-v4/orders.json")
    if not path.exists():
        return {"status": "V4_EXECUTION_LINEAGE_ABSENT"}
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink()
            and st.st_size <= 64_000_000 and st.st_uid in (0, 1000)
            and (st.st_mode & 0o022) == 0, "V4_EXECUTION_STATE_UNTRUSTED")
    before = json.loads(path.read_bytes())
    old_sha = str(before.get("releaseSha", ""))
    require(before.get("schema") == 2 and SHA_RE.fullmatch(old_sha) is not None,
            "V4_EXECUTION_LINEAGE_INVALID")
    if old_sha == source_sha:
        return {"status": "V4_EXECUTION_LINEAGE_ALREADY_CURRENT"}
    release = RELEASE_ROOT / source_sha
    migrator = release / "scripts/v12-v4-active-lineage-rebind.ts"
    require(migrator.is_file() and not migrator.is_symlink(), "V4_LINEAGE_TOOL_MISSING")
    tsx = _validate_tsx_runtime_for_release(release=release,
                                           tsx=release / "node_modules/.bin/tsx")
    command = (
        'set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env '
        '/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . "$f"; done; set +a; '
        'export DISDEX_PENDING_EXPOSURE_REGISTRY_PATH=/var/lib/disdex/shared/pending-exposure.json '
        'DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock; '
        'export V12_V4_STATE_OWNER_UID="$(id -u deploy)" V12_V4_STATE_OWNER_GID="$(id -g deploy)"; '
        + "exec " + " ".join(shlex.quote(x) for x in [
            str(tsx), str(migrator), "--apply", "--old-sha", old_sha,
            "--new-sha", source_sha, "--ack",
            "I_ACK_V12_V4_ACTIVE_LINEAGE_REBIND_AFTER_SIGNED_RECONCILIATION"])
    )
    wait_for_aster_rate_budget_quiet()
    result = subprocess.run(["/bin/bash", "-c", command], cwd=str(release),
                            capture_output=True, text=True, timeout=90)
    require(result.returncode == 0,
            "V4_EXECUTION_LINEAGE_MIGRATION_FAILED:" + (result.stderr or result.stdout)[-240:])
    rows = [line for line in result.stdout.splitlines() if line.startswith("{")]
    require(bool(rows), "V4_LINEAGE_RESULT_MISSING")
    proof = json.loads(rows[-1])
    require(proof.get("status") == "V4_ACTIVE_LINEAGE_REBIND_APPLY_PASS"
            and proof.get("oldSha") == old_sha and proof.get("newSha") == source_sha
            and all(proof.get(k) == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
            "V4_LINEAGE_RESULT_INVALID")
    after = json.loads(path.read_bytes())
    require(after.get("releaseSha") == source_sha and old_sha in after.get("legacyReleaseShas", []),
            "V4_LINEAGE_READBACK_INVALID")
    require(all(after.get(k) == before.get(k)
                for k in ("schema", "revision", "state", "intents", "protections")),
            "V4_LINEAGE_HISTORY_CHANGED")
    return {"status": "V4_EXECUTION_LINEAGE_MIGRATED", "fromSha": old_sha,
            "toSha": source_sha, "backupPath": proof.get("backupPath"),
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}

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


def _legacy_tree_fingerprint(path: Path) -> str:
    """Hash a retired file or directory without exposing its contents."""
    if path.is_dir():
        trusted_dir(path)
        rows: list[dict[str, str]] = []
        for child in sorted(path.rglob("*")):
            require(not child.is_symlink(), "LEGACY_ARCHIVE_SYMLINK_FORBIDDEN:" + str(child))
            if child.is_dir():
                trusted_dir(child)
                continue
            root_immutable(child)
            rows.append({"path": str(child.relative_to(path)), "sha256": sha256(child.read_bytes())})
        return sha256(canonical(rows))
    root_immutable(path)
    return sha256(path.read_bytes())


def _archive_legacy_path(source: Path, destination: Path) -> dict[str, Any]:
    """Atomically rename one verified stale artifact to a reversible sibling."""
    require(source.is_absolute() and destination.is_absolute(), "LEGACY_ARCHIVE_PATH_INVALID")
    require(destination.parent == source.parent, "LEGACY_ARCHIVE_CROSS_DEVICE_FORBIDDEN")
    require(source.exists() and not source.is_symlink(), "LEGACY_ARCHIVE_SOURCE_MISSING")
    require(not destination.exists() and not destination.is_symlink(), "LEGACY_ARCHIVE_DESTINATION_EXISTS")
    before = _legacy_tree_fingerprint(source)
    kind = "directory" if source.is_dir() else "file"
    os.rename(source, destination)
    try:
        after = _legacy_tree_fingerprint(destination)
        require(before == after, "LEGACY_ARCHIVE_BYTES_MISMATCH")
    except Exception:
        if destination.exists() and not source.exists():
            os.rename(destination, source)
        raise
    return {"original": str(source), "archive": str(destination), "kind": kind, "sha256": before}


def _ensure_legacy_archive_manifest_root() -> None:
    if LEGACY_ARCHIVE_ROOT.exists():
        trusted_dir(LEGACY_ARCHIVE_ROOT)
        return
    LEGACY_ARCHIVE_ROOT.mkdir(parents=True, exist_ok=False)
    if os.name != "nt":
        os.chown(LEGACY_ARCHIVE_ROOT, 0, 0)
    os.chmod(LEGACY_ARCHIVE_ROOT, 0o755)
    trusted_dir(LEGACY_ARCHIVE_ROOT)


def _legacy_permit_sha(path: Path) -> str:
    suffix = ".order-enable.json"
    require(path.name.endswith(suffix), "LEGACY_PERMIT_FILENAME_INVALID")
    value = path.name[:-len(suffix)]
    require(SHA_RE.fullmatch(value) is not None, "LEGACY_PERMIT_SHA_INVALID")
    return value


def _validate_legacy_permit_artifacts(*, runner: str, permit: Path,
                                      hold_digest: str) -> tuple[str, list[Path], dict[str, Any]]:
    """Validate a stale permit set before it is archived."""
    old_sha = _legacy_permit_sha(permit)
    require(old_sha != BUNDLE_SOURCE_SHA, "LEGACY_PERMIT_IS_CURRENT_SOURCE")
    value, _ = read_json(permit)
    spec = _runner_spec(runner)
    for key, expected in (
        ("schema", PERMIT_SCHEMA), ("approvedSha", old_sha), ("runner", runner),
        ("scope", spec["scope"]), ("operation", spec["operation"]),
        ("policy", PERMIT_POLICY), ("deploymentTarget", DEPLOYMENT_TARGET),
        ("ordersEnabled", True), ("killSwitchPath", str(HOLD_PATH)),
        ("killSwitchSha256", hold_digest), ("operator", PERMIT_OPERATOR),
    ):
        require(value.get(key) == expected, "LEGACY_PERMIT_FIELD_INVALID:" + key)
    require(all(value.get(key) == 0 for key in ("ordersSent", "cancelsSent", "positionChangesSent")),
            "LEGACY_PERMIT_HAS_MUTATIONS")
    require(UUID_RE.fullmatch(str(value.get("approvalId"))), "LEGACY_PERMIT_APPROVAL_INVALID")
    require(SHA256_RE.fullmatch(str(value.get("planSha256"))), "LEGACY_PERMIT_PLAN_INVALID")
    require(type(value.get("issuedAt")) is int and type(value.get("expiresAt")) is int,
            "LEGACY_PERMIT_TIME_INVALID")

    locations = _permit_locations(runner, old_sha)
    required = [locations["env"], locations["overlay_dir"], locations["receipt"]]
    for path in required:
        require(path.exists() and not path.is_symlink(), "LEGACY_ARTIFACT_INCOMPLETE:" + str(path))
    root_immutable(locations["env"])
    env = _parse_simple_env(locations["env"])
    require(env.get("DISDEX_RUNNER_ORDER_SOURCE_SHA") == old_sha, "LEGACY_ENV_SOURCE_INVALID")
    require(env.get("DISDEX_RUNNER_ORDER_PLAN_SHA256") == value.get("planSha256"), "LEGACY_ENV_PLAN_INVALID")
    require(env.get("DISDEX_RUNNER_ORDER_APPROVAL_ID") == value.get("approvalId"), "LEGACY_ENV_APPROVAL_INVALID")
    require(env.get("DISDEX_RUNNER_ORDER_PERMIT_PATH") == str(permit), "LEGACY_ENV_PERMIT_INVALID")
    trusted_dir(locations["overlay_dir"])
    root_immutable(locations["overlay_source"])
    root_immutable(locations["permit_module"])
    root_immutable(locations["receipt"])
    receipt, _ = read_json(locations["receipt"])
    for key, expected in (("runner", runner), ("approvedSha", old_sha), ("killSwitchSha256", hold_digest)):
        require(receipt.get(key) == expected, "LEGACY_RECEIPT_FIELD_INVALID:" + key)
    require(all(receipt.get(key) == 0 for key in ("ordersSent", "cancelsSent", "positionChangesSent")),
            "LEGACY_RECEIPT_HAS_MUTATIONS")
    if locations["dropin"].exists():
        root_immutable(locations["dropin"])
    return old_sha, [locations[key] for key in ("permit", "env", "overlay_dir", "receipt", "dropin")
                     if locations[key].exists()], value


def _validate_legacy_unit_is_inactive(*, runner: str, old_sha: str, new_unit: str) -> None:
    old_unit = _runner_spec(runner)["unit_template"].format(sha=old_sha)
    state = _service_property(old_unit, "ActiveState")
    require(state not in {"active", "activating", "reloading", "deactivating"}, "LEGACY_UNIT_ACTIVE")
    pid = _service_property(old_unit, "MainPID")
    require(not pid or pid == "0", "LEGACY_UNIT_PID_ACTIVE")
    identity = "\n".join(_service_property(new_unit, property_name)
                         for property_name in ("WorkingDirectory", "ExecStart", "EnvironmentFiles", "DropInPaths"))
    require(old_sha not in identity, "CURRENT_UNIT_REFERENCES_LEGACY_SHA")


def _bundle_authorize(*, approval_id: str, run_id: str, token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    now_ms = _now_ms()
    public_key = Path("/var/lib/disdex/unified-deploy/owner-approval-public.pem")
    if not public_key.exists():
        public_key = Path("/var/lib/disdex/owner-approval-public.pem")
    root_immutable(public_key)
    from disdex_owner_approval import verify
    approval_store = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
    approval = _read_bundle_approval_store(approval_store, approval_id, run_id=run_id, now_ms=now_ms)
    signed_sha = (approval["goalActiveClaim"]["candidateSha"]
                  if approval.get("goal") is not None else BUNDLE_SOURCE_SHA)
    payload = verify(token, public_key, REPO, signed_sha, BUNDLE_SCOPE, OWNER, BUNDLE_PLAN_SHA256,
                     now=now_ms // 1000, nonce_dir=None, route="GITHUB_ACTIONS",
                     deployment_target=DEPLOYMENT_TARGET, operator_target="DD1296_FINAL_ALLIN_10BPS",
                     orders_enabled=True)
    return approval, payload


def _bundle_retire_legacy(*, approval_id: str, run_id: str, token: str) -> dict[str, Any]:
    """Retire stale same-runner permits without deleting or touching venues."""
    import fcntl

    require(os.geteuid() == 0, "ROOT_REQUIRED")
    approval, _ = _bundle_authorize(approval_id=approval_id, run_id=run_id, token=token)
    _validate_shared_safety()
    diagnostic_release = RELEASE_ROOT / BUNDLE_SOURCE_SHA
    venue = _safe_flat_get(diagnostic_release)
    hold, hold_raw, hold_digest = _read_hold_for_source(BUNDLE_SOURCE_SHA)
    plans: list[dict[str, Any]] = []
    for entry in BUNDLE_ENTRIES:
        runner = entry["runner"]
        candidates = _legacy_permit_candidates(runner, BUNDLE_SOURCE_SHA)
        require(len(candidates) <= 1, "MULTIPLE_LEGACY_PERMITS:" + runner)
        if not candidates:
            continue
        old_sha, paths, permit = _validate_legacy_permit_artifacts(runner=runner, permit=candidates[0], hold_digest=hold_digest)
        _validate_legacy_unit_is_inactive(runner=runner, old_sha=old_sha,
                                          new_unit=entry["unitTemplate"].format(sha=BUNDLE_SOURCE_SHA))
        plans.append({"runner": runner, "oldSha": old_sha, "paths": paths, "permit": permit})

    if not plans:
        return {"status": "STABLE4_LEGACY_ORDER_ENABLE_PERMITS_NONE", "approvalId": approval["id"],
                "runners": [], "venueRead": venue, "holdSha256": hold_digest,
                "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}

    lock_fd = os.open(EXECUTION_LOCK, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    moved: list[tuple[Path, Path]] = []
    records: list[dict[str, Any]] = []
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _ensure_legacy_archive_manifest_root()
        for plan in plans:
            for source in plan["paths"]:
                destination = _legacy_archive_destination(source, run_id)
                record = _archive_legacy_path(source, destination)
                moved.append((source, destination))
                records.append({"runner": plan["runner"], "oldSha": plan["oldSha"], **record})
        systemctl("daemon-reload")
        _, hold_raw_after, hold_digest_after = _read_hold_for_source(BUNDLE_SOURCE_SHA)
        require(hold_raw_after == hold_raw and hold_digest_after == hold_digest,
                "GLOBAL_HOLD_CHANGED_DURING_LEGACY_RETIREMENT")
        manifest = {"schema": "disdex-runner-scoped-order-enable/legacy-retirement/v1",
                    "operation": BUNDLE_OPERATION, "scope": BUNDLE_SCOPE,
                    "sourceSha": BUNDLE_SOURCE_SHA, "planSha256": BUNDLE_PLAN_SHA256,
                    "approvalId": approval["id"], "runId": run_id,
                    "status": "STABLE4_LEGACY_ORDER_ENABLE_PERMITS_RETIRED", "holdSha256": hold_digest,
                    "artifacts": records, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
        manifest_path = LEGACY_ARCHIVE_ROOT / ("bundle-" + run_id + ".json")
        install_exact(manifest_path, canonical(manifest))
        return {"status": "STABLE4_LEGACY_ORDER_ENABLE_PERMITS_RETIRED", "approvalId": approval["id"],
                "runners": [p["runner"] for p in plans], "archiveManifest": str(manifest_path),
                "venueRead": venue, "holdSha256": hold_digest, "ordersSent": 0,
                "cancelsSent": 0, "positionChangesSent": 0}
    except Exception:
        for source, destination in reversed(moved):
            try:
                if destination.exists() and not source.exists():
                    os.rename(destination, source)
            except Exception:
                pass
        try:
            systemctl("daemon-reload")
        except Exception:
            pass
        raise
    finally:
        os.close(lock_fd)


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


def _candidate_metadata_requires_normalization(marker_st: os.stat_result,
                                               source_st: os.stat_result) -> bool:
    """Allow only root-owned, read-only files to await group normalization.

    Existing releases were created by the deploy account and can retain the
    deploy group even though the bytes are already root-owned and read-only.
    The formal bundle transaction normalizes that metadata after exact Owner
    approval is redeemed.  A non-root owner or writable file remains a hard
    fail-closed error here.
    """
    for label, st in (("marker", marker_st), ("source", source_st)):
        require(stat.S_ISREG(st.st_mode), f"{label.upper()}_NOT_REGULAR")
        require(st.st_uid == 0, f"{label.upper()}_NOT_ROOT_OWNED")
        require((st.st_mode & 0o222) == 0, f"{label.upper()}_WRITABLE")
    return marker_st.st_gid != 0 or source_st.st_gid != 0


def _validate_candidate_source_for_readiness(source_sha: str) -> bool:
    """Validate candidate bytes while reporting metadata-only normalization.

    This is intentionally read-only.  It proves the candidate marker and
    common module are exact, root-owned, non-writable regular files, while
    allowing a non-root group to be repaired by the later, signed Root step.
    """
    release = RELEASE_ROOT / source_sha
    marker = release / ".disdex-release-sha"
    source = release / COMMON_MODULE
    marker_st = marker.lstat()
    source_st = source.lstat()
    needs_normalization = _candidate_metadata_requires_normalization(marker_st, source_st)
    require(not marker.is_symlink() and not source.is_symlink(), "CANDIDATE_SYMLINK_FORBIDDEN")
    require(marker.read_text(encoding="utf-8").strip() == source_sha,
            "RELEASE_MARKER_INVALID")
    require(source_st.st_size <= 2_000_000, "COMMON_MODULE_TOO_LARGE")
    return needs_normalization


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


def _verify_bundle_idle_issuer(release: Path, *, normalize: bool = False) -> bool:
    require(release.name == BUNDLE_SOURCE_SHA, "IDLE_BUNDLE_ISSUER_SOURCE_INVALID")
    source = release / BUNDLE_IDLE_ISSUER
    meta = source.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_gid in (0, 1000)
            and not meta.st_mode & 0o222, "IDLE_BUNDLE_ISSUER_METADATA_INVALID")
    require(sha256(source.read_bytes()) == BUNDLE_IDLE_ISSUER_SHA256, "IDLE_BUNDLE_ISSUER_SOURCE_MISMATCH")
    needs_normalization = meta.st_gid != 0
    if normalize:
        if needs_normalization:
            os.chown(source, 0, 0, follow_symlinks=False)
        root_immutable(source)
        require(sha256(source.read_bytes()) == BUNDLE_IDLE_ISSUER_SHA256, "IDLE_BUNDLE_ISSUER_SOURCE_MISMATCH")
    return needs_normalization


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
    if runner == "V52" and source_sha == BUNDLE_SOURCE_SHA:
        _normalize_bundle_v52_bridge_metadata(release)
    if runner == "IDLE_PRIORITY_SHORT" and source_sha == BUNDLE_SOURCE_SHA:
        _verify_bundle_idle_issuer(release, normalize=True)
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
    snapshot = _service_runtime_snapshot(unit)
    require(snapshot["activeState"] == "active" and snapshot["subState"] == "running",
            "RUNNER_UNIT_NOT_ACTIVE")
    require(snapshot["pid"] > 100, "RUNNER_PID_INVALID")
    require(os.path.realpath(release) == snapshot["workingDirectory"], "RUNNER_WORKDIR_INVALID")
    return snapshot["pid"]


def _baseline_runner_wiring_is_pinned(pre: str) -> bool:
    """Accept the monitor-only baseline before the scoped overlay is installed."""
    require(".disdex-release-sha" in pre and "/usr/bin/grep" in pre,
            "RUNNER_RELEASE_PIN_MISSING")
    return True


def _validate_common_wiring(unit: str, runner: str) -> None:
    # The candidate overlay is the only allowed order-enable exception.  The
    # pre-existing broad activation files may remain for legacy diagnostics,
    # but the common kill-switch gate must not be bypassed or disabled.
    pre = systemctl("show", unit, "--property=ExecStartPre", "--value")
    has_activation_gate = "disdex-live-operator-activation-gate" in pre or "activation" in pre.lower()
    if not has_activation_gate:
        _baseline_runner_wiring_is_pinned(pre)
    require("--no-kill-switch" not in pre and "KILL_SWITCH_CLEAR" not in pre,
            "RUNNER_KILL_SWITCH_BYPASS_DETECTED")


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
        "v96_overlay": overlay / Path(V96_RISK_MODULE).name,
        "permit_module": overlay / RUNNER_PERMIT_MODULE_NAME,
        "permit": permit,
        "env": PERMIT_ROOT / runner / (source_sha + ".env"),
        "dropin_dir": Path("/etc/systemd/system") / (unit + ".d"),
        "dropin": Path("/etc/systemd/system") / (unit + ".d") / "zzzzzzzzzz-runner-scoped-order-enable.conf",
        "receipt": RECEIPT_ROOT / ("runner-order-enable-" + runner + "-" + source_sha + ".json"),
    }


def _legacy_permit_candidates(runner: str, source_sha: str) -> list[Path]:
    """Return only well-formed permit files for a different source SHA."""
    _runner_spec(runner)
    require(SHA_RE.fullmatch(source_sha) is not None, "SOURCE_SHA_INVALID")
    runner_dir = PERMIT_ROOT / runner
    if not runner_dir.exists():
        return []
    require(runner_dir.is_dir() and not runner_dir.is_symlink(), "PERMIT_DIR_INVALID")
    suffix = ".order-enable.json"
    candidates: list[Path] = []
    for path in sorted(runner_dir.glob("*" + suffix)):
        require(path.is_file() and not path.is_symlink(), "PERMIT_FILE_INVALID:" + str(path))
        candidate_sha = path.name[:-len(suffix)]
        require(SHA_RE.fullmatch(candidate_sha) is not None, "LEGACY_PERMIT_SHA_INVALID")
        if candidate_sha != source_sha:
            candidates.append(path)
    return candidates


def _legacy_archive_destination(path: Path, run_id: str) -> Path:
    """Use a same-filesystem sibling name so retirement is reversible."""
    require(RUN_ID_RE.fullmatch(run_id) is not None, "RUN_ID_INVALID")
    require(path.is_absolute(), "LEGACY_ARCHIVE_PATH_INVALID")
    return path.with_name(path.name + ".retired-" + run_id)


def _validate_v4_live_evidence(release: Path, source_sha: str, *, bundle: bool = False,
                               readiness_only: bool = False) -> None:
    """Run the candidate's own read-only certificate checks as the service user."""
    require(not readiness_only or bundle, "V4_BUNDLE_READINESS_REQUIRED")
    tsx = _validate_tsx_runtime_for_release(release=release, tsx=release / "node_modules/.bin/tsx",
                                            allow_bundle_gid_normalization=readiness_only)
    probe = """
import {readV4TimeStopApproval} from "./lib/v12-v4-time-stop-approval.ts";
import {readV4ProductionCertificate} from "./lib/v12-v4-certified-gates.ts";
const sha = process.env.DISDEX_EXPECTED_V4_SHA;
async function verify() {
  try {
    await readV4TimeStopApproval(sha);
  } catch (error) {
    if (error?.code === "ENOENT" || error?.message === "V4_TIME_STOP_OPERATOR_APPROVAL_REQUIRED")
      throw new Error("V4_TIME37_APPROVAL_SHA_MISSING_OR_MISMATCH");
    throw error;
  }
  const certificate = await readV4ProductionCertificate(sha);
  const bundlePlan = process.env.DISDEX_EXPECTED_V4_BUNDLE_PLAN_SHA256;
  if (bundlePlan && (certificate.schema !== "disdex-v12-v4-production-certification/v5" ||
      certificate.scopedHold.bundlePlanSha256 !== bundlePlan ||
      certificate.scopedHold.runnerPlanSha256 !== process.env.DISDEX_EXPECTED_V4_CHILD_PLAN_SHA256))
    throw new Error("V4_SCOPED_CERTIFICATE_BUNDLE_BINDING_MISMATCH");
  console.log("V4_LIVE_EVIDENCE_VALID");
}
verify().catch(error => {
  const reason = error?.message;
  console.error(/^V4_[A-Z0-9_]{1,100}$/.test(reason) ? reason : "V4_LIVE_EVIDENCE_PROBE_FAILED");
  process.exitCode = 1;
});
"""
    env = {"PATH": "/usr/bin:/bin", "DISDEX_EXPECTED_V4_SHA": source_sha}
    if bundle:
        env.update(DISDEX_EXPECTED_V4_BUNDLE_PLAN_SHA256=BUNDLE_PLAN_SHA256,
                   DISDEX_EXPECTED_V4_CHILD_PLAN_SHA256=PINNED_PLAN_BY_RUNNER["V12_V4"])
    result = subprocess.run(
        ["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(tsx), "-e", probe],
        cwd=str(release), env=env,
        capture_output=True, text=True, timeout=20, check=False,
    )
    if result.returncode == 0 and result.stdout.strip() == "V4_LIVE_EVIDENCE_VALID":
        return
    reasons = result.stderr.strip().splitlines()
    reason = reasons[-1] if reasons else ""
    if result.returncode != 0 and re.fullmatch(r"V4_[A-Z0-9_]{1,100}", reason):
        raise ValueError(reason)
    raise ValueError("V4_LIVE_EVIDENCE_PROBE_FAILED")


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
    runtime = _service_runtime_snapshot(unit)
    heartbeat_path = _heartbeat_path_for_runner(runner)
    heartbeat, _ = read_json(heartbeat_path)
    heartbeat_result = validate_runner_heartbeat(
        heartbeat, runner=runner, source_sha=source_sha, unit=unit,
        now_ms=now_ms, require_monitor_only=True,
    )
    stability = validate_service_runtime_stability(
        unit=unit, runner=runner, source_sha=source_sha,
        expected_pid=pid, expected_nrestarts=runtime["nRestarts"],
        heartbeat_path=heartbeat_path, require_monitor_only=True,
    )
    _validate_common_wiring(unit, runner)
    _validate_shared_safety()
    if runner == "V12_V4":
        _validate_v4_live_evidence(locations["release"], source_sha)
    if runner == "V52":
        _verified_v52_bridge_sha256(locations["release"])
    _validate_live_dd_observer(source_sha)
    venue = _safe_flat_get(locations["release"])
    for key in ("overlay_source", "v96_overlay", "permit_module", "env", "dropin", "permit", "receipt"):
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
    runtime = _service_runtime_snapshot(unit)
    heartbeat_path = _heartbeat_path_for_runner(runner)
    heartbeat, _ = read_json(heartbeat_path)
    heartbeat_result = validate_runner_heartbeat(
        heartbeat, runner=runner, source_sha=source_sha, unit=unit,
        now_ms=now_ms, require_monitor_only=True,
    )
    stability = validate_service_runtime_stability(
        unit=unit, runner=runner, source_sha=source_sha,
        expected_pid=pid, expected_nrestarts=runtime["nRestarts"],
        heartbeat_path=heartbeat_path, require_monitor_only=True,
    )
    _validate_common_wiring(unit, runner)
    _validate_shared_safety()
    if runner == "V12_V4":
        _validate_v4_live_evidence(locations["release"], source_sha, bundle=True)
    if runner == "V52":
        _verified_v52_bridge_sha256(locations["release"])
    for key in ("overlay_source", "v96_overlay", "permit_module", "env", "dropin", "permit", "receipt"):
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
        "nRestarts": runtime["nRestarts"],
        "heartbeatAt": heartbeat_result["heartbeatAt"],
        "stabilitySamples": stability["samples"],
        "heartbeatPath": heartbeat_path,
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


def _validate_live_dd_observer(source_sha: str, runner: str | None = None) -> None:
    """Independent Root readiness; observing a bridge call cannot grant orders."""
    require(SHA_RE.fullmatch(source_sha) is not None, "LIVE_DD_SOURCE_INVALID")
    release = RELEASE_ROOT / source_sha
    manifest_path = release / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"
    require(manifest_path.is_file() and not manifest_path.is_symlink(), "LIVE_DD_MANIFEST_MISSING")
    manifest = json.loads(manifest_path.read_bytes())
    for relative in ("lib/stable4-live-preorder-dd.ts", "lib/aster-v3-client.ts"):
        path = release / relative
        require(path.is_file() and not path.is_symlink(), "LIVE_DD_ORDER_PATH_MISSING")
        meta = path.stat()
        require(meta.st_uid == 0 and not meta.st_mode & 0o222, "LIVE_DD_ORDER_PATH_NOT_IMMUTABLE")
        actual = hashlib.sha256(path.read_bytes().replace(bytes([13, 10]), bytes([10]))).hexdigest()
        require(actual == (manifest.get("sourceSha256") or {}).get(relative), "LIVE_DD_ORDER_PATH_DIGEST_MISMATCH")
    path = Path("/var/lib/disdex/shared/stable4-live/dd-ledger.json")
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_uid in (0, 1000)
            and not st.st_mode & 0o007 and st.st_size < 8_000_000, "LIVE_DD_LEDGER_UNTRUSTED")
    snapshot = json.loads(path.read_bytes())
    state = snapshot.get("state") or {}
    evidence = snapshot.get("liveEvidence") or {}
    stamp = state.get("updatedAt")
    require(snapshot.get("schema") == "stable4-cumulative-dd-ledger/v1"
            and state.get("schema") == "disdex-runner-cumulative-dd/v1"
            and SHA_RE.fullmatch(str(state.get("releaseSha"))) is not None, "LIVE_DD_LEDGER_SOURCE_MISMATCH")
    require(type(stamp) is int and 0 < stamp <= _now_ms() and _now_ms()-stamp <= 120_000,
            "LIVE_DD_LEDGER_NOT_FRESH")
    require(evidence.get("source") == "SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE",
            "LIVE_DD_LEDGER_EVIDENCE_SOURCE_INVALID")
    runtime = _service_runtime_snapshot("disdex-stable4-live-dd-writer.service")
    require(runtime["activeState"] == "active" and runtime["subState"] == "running"
            and runtime["pid"] == evidence.get("writerPid")
            and runtime["workingDirectory"] == str(RELEASE_ROOT / state["releaseSha"]), "LIVE_DD_WRITER_RUNTIME_MISMATCH")
    if state["releaseSha"] != source_sha:
        runners = [runner] if runner is not None else ["V4","Q102","PENGU","FET","IDLE","V52"]
        for name in runners:
            require(name in ("V4","Q102","PENGU","FET","IDLE","V52","HYPE"), "LIVE_DD_RUNNER_INVALID")
            binding_path = Path("/etc/disdex/stable4-live-dd-bindings") / name / (source_sha + ".json")
            binding_meta = binding_path.lstat()
            require(stat.S_ISREG(binding_meta.st_mode) and not binding_path.is_symlink()
                    and binding_meta.st_uid == 0 and binding_meta.st_gid == 0
                    and not binding_meta.st_mode & 0o222, "LIVE_DD_BINDING_UNTRUSTED")
            binding = json.loads(binding_path.read_bytes())
            expected_fields = {"schema","runner","runtimeSha","accountingSourceSha","baselineAt",
                               "ownerGoalId","issuedAt","orderAuthority","resetsAccounting"}
            require(set(binding) == expected_fields
                    and binding.get("schema") == "stable4-live-dd-source-binding/v1"
                    and binding.get("runner") == name and binding.get("runtimeSha") == source_sha
                    and binding.get("accountingSourceSha") == state["releaseSha"]
                    and type(binding.get("baselineAt")) is int and binding["baselineAt"] > 0
                    and binding["baselineAt"] == evidence.get("baselineAt")
                    and UUID_RE.fullmatch(str(binding.get("ownerGoalId"))) is not None
                    and type(binding.get("issuedAt")) is int
                    and binding["baselineAt"] <= binding["issuedAt"] <= _now_ms()
                    and binding.get("orderAuthority") is False
                    and binding.get("resetsAccounting") is False, "LIVE_DD_BINDING_INVALID")
    require(evidence.get("status") in ("RECONCILED", "UNRECONCILED"), "LIVE_DD_LEDGER_EVIDENCE_STATUS_INVALID")
    require(evidence.get("status") == "RECONCILED", "LIVE_DD_LEDGER_NOT_RECONCILED")


def _wait_for_live_dd_observer(source_sha: str, runner: str | None = None) -> None:
    """Wait briefly for the same verified writer to publish a real signed mark."""
    for attempt in range(16):
        try:
            _validate_live_dd_observer(source_sha, runner)
            return
        except ValueError as error:
            # Authorize only a successful fresh read of the same signed
            # observer contract. Never accept or rewrite an unreconciled mark.
            if str(error) != "LIVE_DD_LEDGER_NOT_RECONCILED" or attempt == 15:
                raise
            time.sleep(2.0)


def _bundle_readiness_preflight() -> dict[str, Any]:
    """Check all six pinned Runner units without redeeming or mutating anything."""
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    common_error = ""
    try:
        # These checks are read-only.  In particular, GLOBAL HOLD is required
        # to remain active and the signed account diagnostic is GET-only.
        _read_hold_for_source(BUNDLE_SOURCE_SHA)
        _validate_shared_safety()
        _wait_for_live_dd_observer(BUNDLE_SOURCE_SHA)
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
            metadata_normalization_required = _validate_candidate_source_for_readiness(entry["sourceSha"])
            if runner == "V12_V4":
                _validate_v4_live_evidence(release, entry["sourceSha"], bundle=True, readiness_only=True)
            if runner == "V52":
                _verified_v52_bridge_sha256(release, allow_bundle_gid_normalization=True)
                metadata_normalization_required |= any(
                    (release / relative).lstat().st_gid != 0
                    for relative in (V52_INTEGRATED_MANIFEST, V52_PREORDER_BRIDGE)
                )
            if runner == "IDLE_PRIORITY_SHORT":
                _read_idle_flat_lineage(entry["sourceSha"])
                _read_idle_flat_lineage(entry["sourceSha"], residual=True)
                metadata_normalization_required |= _verify_bundle_idle_issuer(release)
            pid = _validate_service_before(unit, release)
            runtime = _service_runtime_snapshot(unit)
            heartbeat_path = _heartbeat_path_for_runner(runner)
            heartbeat, _ = read_json(heartbeat_path)
            heartbeat_result = validate_runner_heartbeat(
                heartbeat, runner=runner, source_sha=entry["sourceSha"], unit=unit,
                now_ms=_now_ms(), require_monitor_only=True,
            )
            stability = validate_service_runtime_stability(
                unit=unit, runner=runner, source_sha=entry["sourceSha"],
                expected_pid=pid, expected_nrestarts=runtime["nRestarts"],
                heartbeat_path=heartbeat_path, require_monitor_only=True,
            )
            _validate_common_wiring(unit, runner)
            locations = _permit_locations(runner, entry["sourceSha"])
            require(not locations["permit"].exists() and not locations["permit"].is_symlink(),
                    "ORDER_ENABLE_ALREADY_INSTALLED")
            row.update(status="READY", pid=pid, nRestarts=runtime["nRestarts"],
                       heartbeatAt=heartbeat_result["heartbeatAt"],
                       stabilitySamples=stability["samples"],
                       metadataNormalizationRequired=metadata_normalization_required)
        except Exception as error:
            row.update(status="BLOCKED", reason=str(error)[:240])
        rows.append(row)
    return _bundle_readiness_summary(rows)
def _bundle_preflight(*, approval_id: str, run_id: str, token: str,
                      permit_module_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    approval, payload = _bundle_authorize(approval_id=approval_id, run_id=run_id, token=token)
    _wait_for_live_dd_observer(BUNDLE_SOURCE_SHA)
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
    # Every Runner uses the same venue account and exact release. After all
    # per-Runner checks, fetch one fresh account-wide inventory for this stage.
    venue = _safe_flat_get(RELEASE_ROOT / BUNDLE_SOURCE_SHA)
    for row in rows:
        row["venue"] = venue
    return approval, rows


def _bundle_post_activation_audit(
    *,
    states: list[dict[str, Any]],
    baseline_hold: bytes,
    sample_count: int = SERVICE_STABILITY_SAMPLE_COUNT,
    interval_seconds: float = SERVICE_STABILITY_INTERVAL_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Audit the live permit transaction before it can report success.

    This remains inside _bundle_execute's existing exception/rollback scope.
    A changed PID, restart count, heartbeat identity, signed account state, or
    GLOBAL HOLD byte stream therefore removes the newly installed artifacts.
    """
    require(len(states) == 6, "BUNDLE_RUNNER_COUNT_INVALID")
    baselines = {
        state["runner"]: {
            "pid": int(state.get("postActivationPid", state["pid"])),
            "nRestarts": int(state.get("postActivationNRestarts", state.get("nRestarts", 0))),
        }
        for state in states
    }
    latest: dict[str, dict[str, Any]] = {}
    for cycle in range(sample_count):
        if cycle:
            sleep_fn(interval_seconds)
        _, hold_raw, _ = _read_hold_for_source(BUNDLE_SOURCE_SHA)
        require(hold_raw == baseline_hold, "GLOBAL_HOLD_CHANGED_DURING_POST_ACTIVATION_AUDIT")
        _validate_shared_safety()
        _safe_flat_get(RELEASE_ROOT / BUNDLE_SOURCE_SHA)
        for state in states:
            runner = state["runner"]
            snap = _service_runtime_snapshot(state["unit"])
            base = baselines[runner]
            require(snap["activeState"] == "active" and snap["subState"] == "running",
                    "RUNNER_POST_ACTIVATION_NOT_ACTIVE")
            require(snap["pid"] == base["pid"], "RUNNER_POST_ACTIVATION_PID_CHANGED")
            require(snap["nRestarts"] == base["nRestarts"], "RUNNER_POST_ACTIVATION_RESTART_COUNT_CHANGED")
            require(snap["workingDirectory"] == str(RELEASE_ROOT / BUNDLE_SOURCE_SHA),
                    "RUNNER_POST_ACTIVATION_WORKDIR_CHANGED")
            checked = _read_bundle_live_tick(state)
            require(checked is not None, "BUNDLE_LIVE_TICK_MISSING_OR_STALE:" + runner)
            latest[runner] = {
                "runner": runner, "pid": snap["pid"], "nRestarts": snap["nRestarts"],
                "lastTickAt": checked["lastTickAt"], "tickPid": checked["tickPid"],
            }
    return {
        "status": "POST_ACTIVATION_STABILITY_PASS",
        "postActivationCycles": sample_count,
        "runners": [latest[state["runner"]] for state in states],
        "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
    }



def verify_idle_issuer_candidate_source(sha: str) -> None:
    """Use the certificate issuer's exact manifest gate before stopping IDLE."""
    source = SCRIPT_DIR / BUNDLE_IDLE_CONTROL_ISSUER
    root_immutable(source, mode=0o444)
    require(sha256(source.read_bytes()) == BUNDLE_IDLE_CONTROL_ISSUER_SHA256,
            "IDLE_OPERATIONAL_CONTROL_ISSUER_DIGEST_MISMATCH")
    release = RELEASE_ROOT / sha
    probe = """
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
const [, marker, path, dir, candidate] = process.argv;
if (marker !== "manifest-preflight") process.exit(2);
const { verifyIdleSourceManifest } = await import(pathToFileURL(path).href);
const read = (name) => readFile(resolve(dir, name));
await verifyIdleSourceManifest(
    await read("docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"), read, candidate,
);
"""
    result = subprocess.run(
        ["/usr/bin/node", "--input-type=module", "--eval", probe, "manifest-preflight",
         str(source), str(release), sha],
        cwd=release, capture_output=True, text=True, timeout=20, check=False,
    )
    require(result.returncode == 0, "IDLE_OPERATIONAL_CANDIDATE_SOURCE_PREFLIGHT_FAILED")


def _issue_idle_r26_operational(state: dict[str, Any], approval: dict[str, Any], run_id: str) -> dict[str, Any]:
    require(state["runner"] == "IDLE_PRIORITY_SHORT", "IDLE_OPERATIONAL_RUNNER_REQUIRED")
    require(approval.get("goal") is not None and (approval.get("goalActiveClaim") or {}).get("runId") == run_id,
            "IDLE_OPERATIONAL_GOAL_CLAIM_REQUIRED")
    release = RELEASE_ROOT / state["sourceSha"]
    source = SCRIPT_DIR / BUNDLE_IDLE_CONTROL_ISSUER
    root_immutable(source, mode=0o444)
    require(sha256(source.read_bytes()) == BUNDLE_IDLE_CONTROL_ISSUER_SHA256,
            "IDLE_OPERATIONAL_CONTROL_ISSUER_DIGEST_MISMATCH")
    samples = [_safe_flat_get(release) for _ in range(3)]
    _validate_shared_safety()
    _wait_for_live_dd_observer(state["sourceSha"], "IDLE")
    _, raw, digest = _read_hold_for_source(state["sourceSha"])
    require(raw == state["holdRaw"] and digest == state["killSwitchSha256"], "IDLE_OPERATIONAL_HOLD_CHANGED")
    request = {"runtimeSha": state["sourceSha"], "goalId": approval["id"],
               "planSha256": state["planSha256"], "rootRunId": run_id, "observations": samples}
    command = ["/usr/bin/node", "--import", "tsx", str(source)]
    result = subprocess.run(command, input=canonical(request).decode(), cwd=str(release),
                            capture_output=True, text=True, timeout=45, check=False)
    if result.returncode != 0:
        code = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else ""
        if not re.fullmatch(r"(?:ROOT_ISSUER_[A-Z_0-9]+|IDLE_OPERATIONAL_[A-Z_0-9]+|IDLE_R26_OPERATIONAL_[A-Z_0-9]+)", code):
            code = "FAILED"
        raise ValueError("IDLE_OPERATIONAL_FORMAL_ISSUER:" + code)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    require(bool(lines), "IDLE_OPERATIONAL_ISSUER_EMPTY")
    receipt = json.loads(lines[-1])
    require(receipt.get("status") == "IDLE_R26_OPERATIONAL_CERTIFICATE_AND_OPERATOR_INSTALLED_NOT_ENTRY_PERMISSION"
            and receipt.get("runtimeSha") == state["sourceSha"] and receipt.get("goalId") == approval["id"]
            and receipt.get("orderAuthority") is False and receipt.get("historicalBtCertification") == "NOT_CERTIFIED",
            "IDLE_OPERATIONAL_ISSUER_RECEIPT_INVALID")
    return receipt


def _recheck_bundle_approval(approval: dict[str, Any], run_id: str) -> None:
    fresh = _read_bundle_approval_store(
        Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json"),
        approval["id"], run_id=run_id, now_ms=_now_ms())
    require(fresh.get("status") == approval.get("status"), "BUNDLE_APPROVAL_CHANGED_BEFORE_COMMIT")
    if approval.get("goal") is not None:
        require(fresh.get("goal") == approval["goal"]
                and fresh.get("goalActiveClaim") == approval.get("goalActiveClaim"),
                "BUNDLE_GOAL_CLAIM_CHANGED_BEFORE_COMMIT")
    else:
        require(fresh == approval, "BUNDLE_APPROVAL_CHANGED_BEFORE_COMMIT")


BUNDLE_PERMIT_SCHEMA = "disdex-runner-scoped-order-permit/v2"


def _bundle_activation_path() -> Path:
    require(SHA256_RE.fullmatch(BUNDLE_PLAN_SHA256) is not None, "BUNDLE_ACTIVATION_PLAN_INVALID")
    return PERMIT_ROOT / "bundles" / (BUNDLE_PLAN_SHA256 + ".active.json")


def _build_bundle_activation(states: list[dict[str, Any]], permits: list[dict[str, Any]], *,
                             approval_id: str, hold_digest: str, now_ms: int,
                             plan_sha256: str | None = None) -> dict[str, Any]:
    if plan_sha256 is None:
        plan_sha256 = BUNDLE_PLAN_SHA256
    require(SHA256_RE.fullmatch(plan_sha256) is not None, "BUNDLE_ACTIVATION_PLAN_INVALID")
    expected = {entry["runner"] for entry in BUNDLE_ENTRIES}
    require(len(states) == len(permits) == 6
            and {row["runner"] for row in states} == expected
            and {row["runner"] for row in permits} == expected, "BUNDLE_ACTIVATION_MEMBERS_INVALID")
    by_runner = {row["runner"]: row for row in states}
    for permit in permits:
        state = by_runner[permit["runner"]]
        require(permit.get("schema") == BUNDLE_PERMIT_SCHEMA
                and permit.get("bundleActivationPlanSha256") == plan_sha256
                and permit.get("approvalId") == approval_id
                and permit.get("killSwitchSha256") == hold_digest
                and permit.get("approvedSha") == state["sourceSha"]
                and permit.get("planSha256") == state["planSha256"]
                and permit.get("issuedAt", now_ms + 1) <= now_ms < permit.get("expiresAt", 0),
                "BUNDLE_ACTIVATION_PERMIT_MISMATCH")
    return {
        "schema": "disdex-runner-bundle-activation/v1",
        "operator": "disdex-runner-bundle-order-enable",
        "scope": BUNDLE_SCOPE, "executionPlanSha256": plan_sha256,
        "approvalId": approval_id, "killSwitchSha256": hold_digest, "active": True,
        "issuedAt": now_ms, "expiresAt": min(row["expiresAt"] for row in permits),
        "runners": [{"runner": row["runner"], "sourceSha": row["sourceSha"],
                     "planSha256": row["planSha256"]} for row in states],
    }


def _publish_bundle_activation(path: Path, raw: bytes, *, plan_sha256: str | None = None) -> None:
    # The hard link is the single visibility/commit point. Readers never see a
    # partially written marker; an existing activation cannot be overwritten.
    import secrets
    if plan_sha256 is None:
        expected = _bundle_activation_path()
    else:
        require(SHA256_RE.fullmatch(plan_sha256) is not None, "BUNDLE_ACTIVATION_PLAN_INVALID")
        expected = PERMIT_ROOT / "bundles" / (plan_sha256 + ".active.json")
        require(json.loads(raw).get("executionPlanSha256") == plan_sha256, "BUNDLE_ACTIVATION_PLAN_INVALID")
    require(path == expected, "BUNDLE_ACTIVATION_PATH_INVALID")
    if path.parent.exists():
        trusted_dir(path.parent)
    else:
        path.parent.mkdir(parents=True, exist_ok=False)
        os.chown(path.parent, 0, 0)
        os.chmod(path.parent, 0o755)
    require(not path.exists() and not path.is_symlink(), "BUNDLE_ALREADY_ACTIVATED")
    temporary = path.with_name("." + path.name + "." + secrets.token_hex(12))
    try:
        install_exact(temporary, raw)
        os.link(temporary, path, follow_symlinks=False)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary.exists():
            temporary.unlink()


def _validate_bundle_live_tick(value: dict[str, Any], state: dict[str, Any], now_ms: int) -> dict[str, Any] | None:
    completed = value.get("tickCompletedAt")
    started = value.get("tickStartedAt")
    if type(started) is not int or started < state["liveStartRequestedAt"]:
        return None
    require(value.get("schema") == "disdex-runner-tick/v1" and value.get("runnerId") == state["runner"]
            and value.get("runtimeSha") == value.get("expectedSha") == state["sourceSha"]
            and value.get("serviceUnit") == state["unit"]
            and value.get("workingDirectory") == str(RELEASE_ROOT / state["sourceSha"]),
            "BUNDLE_LIVE_TICK_IDENTITY_INVALID:" + state["runner"])
    require(type(completed) is int and started <= completed <= now_ms
            and type(value.get("mainPid")) is int and value["mainPid"] > 0,
            "BUNDLE_LIVE_TICK_CLOCK_OR_PID_INVALID:" + state["runner"])
    require(value.get("newOrdersAllowed") is False and all(value.get(key, 0) == 0 for key in
            ("ordersSent", "cancelsSent", "positionChangesSent")),
            "BUNDLE_LIVE_TICK_UNEXPECTED_ORDER_PERMISSION:" + state["runner"])
    status = value.get("status")
    require(isinstance(status, str) and status, "BUNDLE_LIVE_TICK_STATUS_INVALID:" + state["runner"])
    if now_ms - completed > HEARTBEAT_MAX_AGE_MS or status in ("locked", "manual-review", "failed", "error"):
        return None
    return {"lastTickAt": completed, "tickPid": value["mainPid"], "status": status}


def _read_bundle_live_tick(state: dict[str, Any]) -> dict[str, Any] | None:
    # Monitor-generation heartbeat files remain useful for readiness, but
    # post-restart audit must read the actual LIVE process's completed ticks.
    heartbeat = _heartbeat_path_for_runner(state["runner"])
    path = heartbeat.parent.parent / "ticks" / heartbeat.name
    try:
        value, _ = read_json(path)
        tick = _validate_bundle_live_tick(value, state, _now_ms())
        if tick is None:
            return None
        actual = (Path("/proc") / str(tick["tickPid"]) / "cgroup").read_bytes()
        unit = (Path("/proc") / str(state["postActivationPid"]) / "cgroup").read_bytes()
    except FileNotFoundError:
        return None
    # tsx may launch a child whose PID differs from systemd's MainPID.
    require(actual and actual == unit and ("/" + state["unit"]).encode() in unit,
            "BUNDLE_LIVE_TICK_NOT_IN_SERVICE:" + state["runner"])
    return tick


def _bundle_wait_real_processing_cycles(states: list[dict[str, Any]], baseline_hold: bytes, *,
                                        cycles: int = 3, max_polls: int = 120,
                                        interval_seconds: float = 5.0,
                                        sleep_fn: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    require(cycles >= 3 and max_polls >= cycles, "BUNDLE_PROCESSING_CYCLES_INVALID")
    previous: dict[str, float] = {}
    completed = 0
    latest: list[dict[str, Any]] = []
    for attempt in range(max_polls):
        if attempt:
            sleep_fn(interval_seconds)
        _, hold_raw, _ = _read_hold_for_source(BUNDLE_SOURCE_SHA)
        require(hold_raw == baseline_hold, "GLOBAL_HOLD_CHANGED_BEFORE_BUNDLE_COMMIT")
        _validate_shared_safety()
        _wait_for_live_dd_observer(BUNDLE_SOURCE_SHA)
        rows = []
        for state in states:
            runtime = _service_runtime_snapshot(state["unit"])
            require(runtime["activeState"] == "active" and runtime["subState"] == "running"
                    and runtime["pid"] == state["postActivationPid"]
                    and runtime["nRestarts"] == state["postActivationNRestarts"]
                    and runtime["workingDirectory"] == str(RELEASE_ROOT / state["sourceSha"]),
                    "BUNDLE_PROCESSING_RUNTIME_CHANGED")
            checked = _read_bundle_live_tick(state)
            if checked is not None:
                rows.append({"runner": state["runner"], **checked,
                             "pid": runtime["pid"], "nRestarts": runtime["nRestarts"]})
        if len(rows) != len(states):
            continue
        require(all(row["lastTickAt"] >= previous.get(row["runner"], 0) for row in rows),
                "BUNDLE_PROCESSING_TIME_REGRESSED")
        if all(row["lastTickAt"] > previous.get(row["runner"], 0) for row in rows):
            _safe_flat_get(RELEASE_ROOT / BUNDLE_SOURCE_SHA)
            completed += 1
            latest = rows
            previous = {row["runner"]: row["lastTickAt"] for row in rows}
            if completed == cycles:
                return latest
    raise ValueError("BUNDLE_THREE_REAL_PROCESSING_CYCLES_NOT_OBSERVED")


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
    states: list[dict[str, Any]] = first_rows
    activation_path = _bundle_activation_path()
    activation_raw: bytes | None = None
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _, states = _bundle_preflight(
            approval_id=approval_id, run_id=run_id, token=token,
            permit_module_path=permit_module_path,
        )
        require(not activation_path.exists() and not activation_path.is_symlink(), "BUNDLE_ALREADY_ACTIVATED")
        baseline_hold = states[0]["holdRaw"]
        permits: list[dict[str, Any]] = []
        receipts: list[dict[str, Any]] = []
        lineage_migrations: list[dict[str, Any]] = []
        for state in states:
            locations = state["locations"]
            now_ms = _now_ms()
            if state["runner"] == "FET_BRK48_RESIDUAL":
                lineage_migrations.append(_migrate_flat_fet_state_if_needed(
                    source_sha=state["sourceSha"], venue=state["venue"],
                ))
            if state["runner"] == "V12_V4":
                lineage_migrations.append(_migrate_v4_execution_lineage_if_needed(
                    source_sha=state["sourceSha"], venue=state["venue"],
                ))
            if state["runner"] == "IDLE_PRIORITY_SHORT":
                lineage_migrations.append(_issue_idle_r26_operational(state, approval, run_id))
                idle_venue = _safe_flat_get(locations["release"])
                lineage_migrations.append(_migrate_idle_execution_lineage(
                    source_sha=state["sourceSha"], venue=idle_venue,
                ))
                lineage_migrations.append(_migrate_idle_execution_lineage(
                    source_sha=state["sourceSha"], venue=idle_venue, residual=True,
                ))
            permit = build_runner_permit(
                approval_record=approval, runner=state["runner"], source_sha=state["sourceSha"],
                plan_sha256=state["planSha256"], scope=state["scope"], operation=state["operation"],
                kill_switch=state["hold"], kill_switch_sha256=state["killSwitchSha256"],
                nonce_sha256=state["tokenNonceSha256"], issued_at=now_ms,
                expires_at=now_ms + 30 * 86_400_000,
            )
            permit["schema"] = BUNDLE_PERMIT_SCHEMA
            permit["bundleActivationPlanSha256"] = BUNDLE_PLAN_SHA256
            permits.append(permit)
            overlay = build_common_kill_switch_overlay(
                state["releaseRaw"], runner=state["runner"],
                permit_module_path=str(locations["permit_module"]),
            )
            env = build_env(
                runner=state["runner"], source_sha=state["sourceSha"],
                plan_sha256=state["planSha256"], approval_id=approval_id,
                permit=locations["permit"],
            )
            dropin = build_dropin(
                unit=state["unit"], runner=state["runner"], source_sha=state["sourceSha"],
                overlay_source=locations["overlay_source"],
                base_target=locations["common"], env_file=locations["env"],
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
            v96_overlay = _install_v96_permit_overlay(state, installed)
            install_exact(locations["env"], env); installed.append(locations["env"])
            install_exact(locations["dropin"], dropin); installed.append(locations["dropin"])
            install_exact(locations["permit"], canonical(permit)); installed.append(locations["permit"])
            systemctl("daemon-reload")
            # Include a Runner in monitor rollback even when its LIVE startup fails.
            restarted.append((state["unit"], int(state["pid"])))
            state["liveStartRequestedAt"] = _now_ms()
            pid = _restart_service_and_wait(state["unit"], int(state["pid"]))
            restarted[-1] = (state["unit"], pid)
            post_runtime = _service_runtime_snapshot(state["unit"])
            require(post_runtime["pid"] == pid and post_runtime["activeState"] == "active"
                    and post_runtime["subState"] == "running", "RUNNER_POST_RESTART_NOT_ACTIVE")
            if v96_overlay is not None:
                require(_namespace_hash(pid, locations["release"] / V96_RISK_MODULE) == sha256(v96_overlay),
                        "RUNNER_V96_OVERLAY_NOT_ACTIVE")
            state["postActivationPid"] = pid
            state["postActivationNRestarts"] = post_runtime["nRestarts"]
            require(_namespace_hash(pid, locations["overlay_source"]) == sha256(overlay),
                    "RUNNER_OVERLAY_NOT_ACTIVE")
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
                "permitSha256": sha256(canonical(permit)), "overlaySha256": sha256(overlay),
                "moduleSha256": sha256(state["permitModule"]), "environmentSha256": sha256(env),
                "dropinSha256": sha256(dropin), "pid": pid, "venueRead": state["venue"],
                "status": "RUNNER_SCOPED_ORDER_ENABLE_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE",
                "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0, "issuedAt": now_ms,
            }
            install_exact(locations["receipt"], canonical(receipt)); installed.append(locations["receipt"])
            receipts.append(receipt)
        real_cycles = _bundle_wait_real_processing_cycles(states, baseline_hold)
        post_audit = _bundle_post_activation_audit(
            states=states, baseline_hold=baseline_hold,
        )
        _wait_for_live_dd_observer(BUNDLE_SOURCE_SHA)
        _, final_hold_raw, final_hold_digest = _read_hold_for_source(BUNDLE_SOURCE_SHA)
        require(final_hold_raw == baseline_hold, "GLOBAL_HOLD_CHANGED_BEFORE_BUNDLE_COMMIT")
        _recheck_bundle_approval(approval, run_id)
        activation_raw = canonical(_build_bundle_activation(states, permits, approval_id=approval_id,
            hold_digest=final_hold_digest, now_ms=_now_ms()))
        _publish_bundle_activation(activation_path, activation_raw)
        # No flat-account assertion or rollback after this commit point. A valid
        # natural order may now exist; its protection must remain installed.
        return {
            "activationSha256": sha256(activation_raw),
            "realProcessingCycles": 3, "processingEvidence": real_cycles,
            "status": "STABLE4_RUNNER_BUNDLE_ORDER_ENABLE_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE",
            "operation": BUNDLE_OPERATION, "scope": BUNDLE_SCOPE,
            "approvedSha": BUNDLE_SOURCE_SHA, "planSha256": BUNDLE_PLAN_SHA256,
            "approvalId": approval_id, "runners": receipts,
            "lineageMigrations": lineage_migrations,
            "postActivationStatus": post_audit["status"],
            "postActivationCycles": post_audit["postActivationCycles"],
            "postActivationAudit": post_audit["runners"],
            "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
        }
    except Exception:
        if activation_raw is not None and activation_path.is_file() and activation_path.read_bytes() == activation_raw:
            # Publication may have succeeded before directory fsync raised.
            # Keep the now-authorized exits/STOPs and require an independent audit.
            return {"status": "BUNDLE_COMMITTED_REQUIRES_POSTCOMMIT_AUDIT",
                    "activationSha256": sha256(activation_raw),
                    "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
        try:
            for state in reversed(states):
                dropin = state["locations"]["dropin"]
                if dropin.exists():
                    _remove_exact(dropin)
            if states:
                systemctl("daemon-reload")
            for unit, previous_pid in reversed(restarted):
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
            unit=second["unit"], runner=runner, source_sha=source_sha,
            overlay_source=locations["overlay_source"],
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
        v96_overlay = _install_v96_permit_overlay(second, installed)
        install_exact(locations["env"], env); installed.append(locations["env"])
        install_exact(locations["dropin"], dropin); installed.append(locations["dropin"])
        install_exact(locations["permit"], canonical(permit)); installed.append(locations["permit"])
        systemctl("daemon-reload")
        pid = _restart_service_and_wait(second["unit"], previous_pid)
        require(_namespace_hash(pid, locations["overlay_source"]) == sha256(overlay),
                "RUNNER_OVERLAY_NOT_ACTIVE")
        if v96_overlay is not None:
            require(_namespace_hash(pid, locations["release"] / V96_RISK_MODULE) == sha256(v96_overlay),
                    "RUNNER_V96_OVERLAY_NOT_ACTIVE")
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
        for key in ("permit", "env", "overlay_source", "v96_overlay", "permit_module", "receipt"):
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
    mode.add_argument("--bundle-retire-legacy", action="store_true")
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
        elif args.bundle_retire_legacy:
            require(args.approval_id and args.run_id, "BUNDLE_APPROVAL_INPUT_REQUIRED")
            require(args.read_approval_stdin, "BUNDLE_APPROVAL_INPUT_REQUIRED")
            token = sys.stdin.read(16_385).strip()
            require(token and len(token) <= 16_384, "APPROVAL_TOKEN_INVALID")
            result = _bundle_retire_legacy(approval_id=args.approval_id, run_id=args.run_id, token=token)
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
