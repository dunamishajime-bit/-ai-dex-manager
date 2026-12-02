"""Read-only H48 STOP8 certificate preparation audit. No issuance or venue API.

Use immutable source/plan evidence and sanitized runtime/approval metadata.
This diagnostic never supplies missing approvals, writes certificates, calls
systemctl mutations, or enables orders. PASS is review readiness only.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re

SHA = re.compile(r"[a-f0-9]{40}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
OP = "HYPE_STABLE4_H48_STOP8_LIVE"
POLICY = "H48_R4_RESIDENT_STOP8"
SCOPE = "HYPE_TREND_LONG"
EXPECTED_GROSS = {"crypto": 3, "stock": 4, "total": 4.25, "hype": 1.5}


def positive(x):
    return type(x) in (int, float) and 0 < x < float("inf")


def audit(evidence):
    blockers = []
    source = evidence.get("activeHypeSha")
    plan = evidence.get("plan")
    if not isinstance(plan, dict):
        plan = {}
    if not isinstance(source, str) or not SHA.fullmatch(source):
        blockers.append("ACTIVE_HYPE_SHA_UNVERIFIED")
    if plan.get("sourceSha") != source:
        blockers.append("PLAN_SOURCE_MISMATCH")
    if (plan.get("operation") != OP or plan.get("scope") != SCOPE
        or plan.get("policy") != POLICY or plan.get("certificateOnly") is not True
        or plan.get("separateOrderPermitRequired") is not True):
        blockers.append("NEW_STOP8_CERTIFICATE_ONLY_PLAN_REQUIRED")
    if (plan.get("residentStopRequired") is not True
        or plan.get("residentTakeProfitRequired") is not False
        or plan.get("stopTriggerPct") != 8 or plan.get("stopOrderType") != "STOP_MARKET"
        or plan.get("stopReduceOnly") is not True or plan.get("holdHours") != 48
        or plan.get("entryGridHours") != 6 or plan.get("gross") != EXPECTED_GROSS
        or plan.get("runnerMaximumDdPct") != 30 or plan.get("sharedDailyLossPct") != 7.5):
        blockers.append("EXACT_H48_STOP8_RISK_CONTRACT_REQUIRED")
    if not positive(plan.get("maxEntryNotionalUsd")):
        blockers.append("OWNER_APPROVED_MAX_ENTRY_NOTIONAL_REQUIRED")
    if not positive(plan.get("maxSlippageBps")) or plan["maxSlippageBps"] > 30:
        blockers.append("OWNER_APPROVED_SLIPPAGE_REQUIRED")
    ttl = plan.get("certificateTtlMs")
    if type(ttl) is not int or not 0 < ttl <= 30 * 86400000:
        blockers.append("OWNER_APPROVED_CERTIFICATE_LIFETIME_REQUIRED")
    plan_digest = evidence.get("planSha256")
    if not isinstance(plan_digest, str) or not HEX.fullmatch(plan_digest):
        blockers.append("EXACT_PLAN_DIGEST_REQUIRED")
    else:
        # Bind the digest to the actual canonical plan; no evidence flag alone
        # can make an altered plan look equivalent.
        raw = (json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
        if hashlib.sha256(raw).hexdigest() != plan_digest:
            blockers.append("PLAN_DIGEST_MISMATCH")
    if evidence.get("activeEntrypoint") != evidence.get("reviewedNativeEntrypoint") or not evidence.get("reviewedNativeEntrypoint"):
        blockers.append("ACTIVE_ENTRYPOINT_NOT_REVIEWED_NATIVE_H48")
    if evidence.get("nativeLiveRuntimeReviewed") is not True:
        blockers.append("NATIVE_H48_LIVE_RUNTIME_NOT_REVIEWED")
    if evidence.get("runtimeSourcePinsVerified") is not True:
        blockers.append("IMMUTABLE_RUNTIME_SOURCE_PINS_UNVERIFIED")
    if evidence.get("hpStop8OperationRegistered") is not True:
        blockers.append("HP_STOP8_OPERATION_NOT_REGISTERED")
    if evidence.get("protectedCertificateIssuerReviewed") is not True:
        blockers.append("ROOT_CERTIFICATE_ONLY_ISSUER_NOT_REVIEWED")
    approval = evidence.get("approval") or {}
    if not isinstance(approval, dict) or (
        approval.get("operation"), approval.get("scope"), approval.get("targetSha"),
        approval.get("planSha256"), approval.get("status"), approval.get("ordersEnabled")
    ) != (OP, SCOPE, source, plan_digest, "APPROVED", True):
        blockers.append("EXACT_STOP8_OWNER_APPROVAL_REQUIRED")
    if evidence.get("existingStop8Certificate") is True:
        blockers.append("EXISTING_CERTIFICATE_REQUIRES_IMMUTABLE_READBACK")
    return {
        "schema": "disdex-h48-stop8-certificate-preflight/v1",
        "status": "BLOCKED" if blockers else "REVIEW_READY_NOT_ISSUED",
        "sourceSha": source, "blockers": blockers,
        "certificateIssued": False, "orderPermitIssued": False,
        "orderAuthority": False, "ordersSent": 0, "productionChanged": False,
        "limitations": ["Sanitized evidence is diagnostic only; actual Root issuance must independently authenticate source, plan, HP redemption, signature, and runtime safety."]
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence", type=Path, required=True)
    args = p.parse_args()
    report = audit(json.loads(args.evidence.read_text(encoding="utf-8")))
    print(json.dumps(report, indent=2, ensure_ascii=True, sort_keys=True))
    return 2 if report["status"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
