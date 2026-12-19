"""STABLE4 DD30 source-only release integrity gate. Never redeems or enables orders."""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"
REQUIRED_TOKENS = {
    "lib/disdex-q102-qaon7-runtime-path.ts": ["QAON7_CURRENT_CLOSED_HOUR_MISSING","QAON7_CURRENT_AVAX_OPEN_MISSING","QAON7_OUTSIDE_ENTRY_GRID"],
    "config/v12-v4-evidence-validity.json": ["\"certificateDays\": 30"],
    "lib/v12-v4-refresh-commit.ts": ["validateV4RefreshCommit","V4_EVIDENCE_REFRESH_ONLY"],
    "scripts/disdex-pengu-dual-ls-v2-live-runner.ts": ["loadP91PublicObservation","createResilientPublicGet"],
    "lib/pengu-adopted-p91.ts": ["validatePrefetchedP91","P91_EXACT_SOURCE_EXIT_CERT_REQUIRED"],
    "lib/v12-v4-production-lifecycle.ts": ["INTEGRATED_PRODUCTION_RISK_POLICY.v12DynamicAggregateGrossCap","R21_SINGLE_SLOT_OCCUPIED"],
    "lib/v12-v4-certified-gates.ts": ["R21_EXACT_NEW_ROUTE_ORDER_CERT_REQUIRED","V4_REDUCE_ONLY_OWNER_OR_QUANTITY_MISMATCH"],
    "lib/v12-v4-scoped-hold-evidence.ts": ["assertV4ScopedHoldBytes","assertV4ScopedHoldPermit"],
    "lib/v12-v4-scoped-hold-issuance.ts": ["prepareV4ScopedHoldIssuance","TOKEN_EXECUTION_EXPIRED","VENUE_NOT_FLAT"],
    "scripts/ops/root/disdex-v4-scoped-hold-preflight.ts": ["bindV4ScopedBundle","createV4EvidenceFetch","ISSUANCE_PREFLIGHT_PASS"],
    "lib/v12-v4-scoped-hold-publication.ts": ["commitV4ScopedProofs","PREDECESSOR_MISMATCH","ROLLBACK_CONFLICT"],
    "lib/hype-h48-stop8-certificate-plan.ts": ["SCOPED_HOLD_DIGEST_REQUIRED","stopTriggerPct:8","hype:1.5"],
    "lib/hype-h48-stop8-root-authority.ts": ["assertH48ScopedHold","SCOPED_ROOT_ORDER_PERMIT_INVALID","H48_R4_RESIDENT_STOP8"],
    "lib/hype-h48-allrunner-risk-precheck.ts": ["checkH48Stop8RootAuthorizationEvidence","HYPE_OPEN_ORDER_REQUIRES_SIGNED_OWNERSHIP_RECONCILIATION"],
    "lib/hype-h48-authenticated-readback.ts": ["getHypePortfolioPositions","getHypePortfolioOpenOrders","ASTER_SIGNED_READ_ONLY"],
    "lib/hype-h48-entry-sizing-dd-candidate.ts": ["H48_LIVE_TARGET_GROSS","H48_SIGNED_USDT_WALLET_MISMATCH"],
    "lib/hype-h48-stop8-certificate-installation.ts": ["rollbackPublication","orderPermitIssued:false"],
    "lib/hype-h48-stop8-certificate-preparation.ts": ["EXACT_STOP8_OWNER_GOAL_CLAIM_REQUIRED","TOKEN_NOT_FRESH"],
    "scripts/disdex-hype-h48-native-shadow.ts": ["H48_SHADOW_GET_ONLY","h48FuturesUsdtReadOnlyExecutor"],
    "scripts/disdex-hype-h48-stop8-issue-certificate.ts": ["IMMUTABLE_RELEASE_REQUIRED","assertCurrentH48ScopedHold","installH48CertificateOnly"],
    "scripts/ops/deploy/disdex_v4_scoped_certification_action.py": ["claim_goal_release","orders_enabled=False","finish_goal_release"],
    ".github/workflows/disdex-stable4-v4-scoped-certification.yml": ["name: disdex-production","disdex-unified-production","workflow_dispatch"],
    "deploy/v4-staged-overlay/files/scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts.src": [
        "SCOPED_REFRESH_LEASE_SCHEMA","readV4ScopedHoldBytes","validateV4RefreshCommit"],
    "scripts/v12-v4-production-runner.ts": ["r21NativeSource.attach","r21NativeSource.observe","attestV4HypeShadowHandoff"],
    "lib/v12-v4-peer-service-attestation.ts": ["observeCurrentV4PeerService","parseV4SystemdShow"],
    "lib/v12-v4-peer-state-owners.ts": ["HYPE_SHADOW_PEER_INVALID","ALL_EIGHT_PEER_SOURCES_REQUIRED"],
    "lib/v12-v4-hype-shadow-peer.ts": ["V4_HYPE_LEGACY_REVIEW_OR_LINEAGE_CHANGED","V4_HYPE_SHADOW_ENVIRONMENT_INVALID"],
    "lib/v12-v4-r21-public-decision.ts": ["createV4R21PublicDecisionSource","attachAdoptedR21CandidateBatch"],
    "lib/stable4-r21-public-observation-feed.ts": ["loadR21PublicObservationBundle","rawHourly"],
    "lib/v12-v4-adopted-r21.ts": ["attachAdoptedR21CandidateBatch","R21_GROSS=.30"],
    "lib/stable4-r21-market-observation.ts": ["observationAt","r21Old24","r21New48Score"],
    "lib/idle-r26-operational-issuer.ts": ["issueIdleR26OperationalCertificate","NOT_CERTIFIED","verifyIdleR26OperationalSignature"],
    "scripts/disdex-idle-r26-operational-issue.ts": ["ROOT_ISSUER_APPROVED_ACTIVE_GOAL_REQUIRED","ROOT_ISSUER_SOURCE_MANIFEST_MISMATCH","ROOT_ISSUER_KEY_PAIR_MISMATCH"],
    "lib/stable4-live-dd-source-binding.ts": ["validateStable4DdSourceBinding","orderAuthority:false","resetsAccounting:false"],
    "scripts/ops/deploy/disdex_runner_scoped_order_enable.py": ["_validate_live_dd_observer","DISDEX_STABLE4_DD_PREORDER_REQUIRED=true"],
    ".github/workflows/disdex-stable4-dd30-monitor-cutover.yml": ["prepare-accounting","claim_goal_release"],
    "scripts/ops/deploy/disdex_stable4_dd30_monitor_cutover.py": ["prepare_live_accounting_transaction","ROOT_PLAN_CONTENT_DIGEST_MISMATCH"],
    "lib/runner-order-permit.ts": ["validateRunnerBundleActivation","bundleActivationPlanSha256"],
    "lib/stable4-live-dd-baseline.ts": ["buildFlatLiveDdBaseline","FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT","historicalRunnerPnlCertified:false"],
    "scripts/disdex-stable4-live-dd-baseline.ts": ["EXISTING_DD_MIGRATION_REQUIRED","O_EXCL","BASELINE_APPROVED_GLOBAL_HOLD_REQUIRED"],
    "scripts/ops/deploy/disdex_stable4_live_dd_prepare.py": ["prepare_live_accounting","--no-fork --exclusive --nonblock","DD_WRITER_THREE_REAL_OBSERVATIONS_REQUIRED"],
    "scripts/disdex_stable4_preorder_bridge.py": ["prepare_signed_order","STABLE4_PY_BRIDGE_SOURCE_MISMATCH"],
    "scripts/disdex-stable4-python-order-preflight.ts": ["hasValidRunnerOrderPermit","assertCurrentStable4PreOrderDd"],
    "scripts/disdex_aster_shared_nonce.py": ["next_signer_nonce","_NONCE_SCRIPT"],
    "scripts/disdex_v13d_v11eq_stock_live_engine.py": ["prepare_stable4_signed_order","next_aster_signer_nonce"],
    "scripts/disdex_v52_aster_only_live_engine.py": ["stable4_entry_readiness","stable4_permit_is_valid"],
    "scripts/disdex-stable4-live-dd-writer.ts": ["Stable4LiveDdWriter","STABLE4_DD_BASELINE_NOT_ROOT_PINNED"],
    "lib/aster-venue-json.ts": ["parseVenueJson","Number.MAX_SAFE_INTEGER"],
    "lib/stable4-live-preorder-dd.ts": ["prepareStable4SignedOrder","assertCurrentStable4PreOrderDd","Stable4PreOrderRejection"],
    "lib/hype-h48-entry-sizing-dd-candidate.ts": ["H48_LIVE_TARGET_GROSS", "assertCurrentStable4PreOrderDd"],
    "lib/hype-h48-execution-journal.ts": ["reconcileH48ResidentStopFill", "reconcileH48Attempt"],
    "lib/hype-h48-journal-store.ts": ["saveAfterResidentStop", "assertH48JournalTransition"],
    "lib/hype-h48-live-sizing-evidence.ts": ["h48FuturesUsdtEquity", "readCurrentStable4DdAdmission"],
    "lib/hype-h48-native-stop8-coordinator.ts": ["prepareH48Stop8TimeExit", "reconcileResidentStopFill"],
    "lib/hype-h48-shadow-market.ts": ["replayMissedH48ResearchGrids", "observeH48ShadowMarket"],
    "scripts/disdex-hype-h48-native-live.ts": ["FileH48Stop8RootAuthority", "assertProtectedReduceOnlyExitAllowed"],
    "lib/v12-v4-hype-native-peer.ts": ["checkH48Stop8ScopedCertificateEvidence", "verifyV4NativeHypePeerStop"],
    "lib/v12-v4-peer-state-owners.ts": ["HYPE_NATIVE_PEER_UNATTESTED", "validateH48ExecutionJournal"],
    "lib/stable4-live-accounting.ts": ["reconcileStable4LiveMark","ACCOUNT_RECONCILIATION_FAILED"],
    "lib/stable4-live-dd-writer.ts": ["Stable4LiveDdWriter","committedLedger","UNRECONCILED"],
    "lib/idle-r26-operational-certificate.ts": ["disdex-idle-r26-operational-entry-certificate/v3","NOT_CERTIFIED"],
    "lib/idle-r26-entry-certificate.ts": ["OPERATIONAL_V3"],
    "lib/idle-priority-short-runner.ts": ["OPERATIONAL_V3"],
    "config/idlePriorityShortRuntime.ts": ["OPERATIONAL_V3"],
    "lib/stable4-cumulative-dd-ledger.ts": ["Stable4CumulativeDdLedger","rotateRelease"],
    "lib/disdex-runner-cumulative-dd.ts": ["evaluateRunnerDdEntry","maximumDd"],
    "config/v12V4AdoptionRiskPolicy.ts": ["V12_V4_MAXIMUM_DRAWDOWN = 0.30"],
    "lib/v12-v4-account-freshness.ts": ["V4_SIGNED_ACCOUNT_MAX_AGE_MS"],
    "config/integratedProductionRiskPolicy.ts": ["cryptoGrossCap: 3.0", "totalGrossCap: 4.25"],
    "config/v52V50Runtime.json": ['"stockAggregateGross": 4.0', '"slotGross": 2.0'],
    "config/hypeTrendLongPolicy.ts": ["maximumGross: 1.5"],
    "config/q102FamilySideGross.json": ['"HIGH_VOL"', '"PB"', '"MR"', '"BRK"'],
    "lib/v12-v4-shared-reservations.ts": [
        "V12_V4_MAXIMUM_DRAWDOWN", "V4_SHARED_RESERVATION_HOLD"],
    "lib/aster-v3-client.ts": ["AsterUserTradeRow", "AsterIncomeRow", "getUserTrades"],
    "lib/disdex-aster-shared-reads.ts": ["shareAsterClosedKlines", "ASTER_CLOSED_KLINES_INCOMPLETE"],
    "lib/disdex-aster-global-rate-budget.ts": ["ASTER_SAFETY_RESERVATION_SWITCH", "planAsterRateSlot"],
    "lib/disdex-aster-rate-budget-policy.ts": ["ASTER_LEGACY_QUEUE_FRACTION", "RESERVED_QUEUE_FRACTION"],
    "scripts/disdex_aster_shared_capacity.py": ["disdex-aster-rate-budget/v1", "record_venue_cooldown"],
    "deploy/systemd/aster-trade-history-git-sync.timer.d/50-aster-background-phase.conf": ["OnCalendar=*-*-* *:03/5:17 UTC", "Persistent=false"],
    "lib/aster-shared-nonce.ts": ["nextAsterSignerNonce", "fcntl.flock", "os.fsync"],
    "lib/direct-trade-executor.ts": ["requireVenueMargin5xCross", "prepareVenueMargin5xCross", "localPreTransmissionRejection"],
    "lib/v12-v4-durable-orders.ts": ["V4_LOCAL_DD_REJECTION_EVIDENCE_INVALID", "rejectV4UnsentPreSubmitEntry"],
    "lib/disdex-v96-live-risk-controls.ts": ["formalStable4Hold", "oldV96Flatten"],
    "lib/disdex-v96-operator-override-audit.ts": ["V96_OPERATOR_OVERRIDE_EXPIRY_REQUIRED"],
    "lib/v12-v4-runner-engine.ts": [
        "attestV4CompletedExitMissingStop", "reconcileEntriesAndProtection"],
    "lib/v12-v4-entry-safety.ts": ["assertV4EntrySafety", "V4_MARGIN_GUARD_BLOCK", "assertSharedKillSwitchAllowsNewEntry"],
    "lib/v12-aster-live-adapter.ts": ["averagePriceText: typeof raw.avgPrice", "normalizeStopPrice"],
    "lib/v12-v4-venue-fills.ts": ["matchesV4ExecutionQuote", "TRADE_HISTORY_INCOMPLETE", "TRADE_QUOTE_HISTORY_CONFLICT"],
    "lib/v12-v4-venue-exit.ts": ["reconcileV4ExternalFlatClose", "matchesV4ExecutionQuote"],
    "lib/pengu-dual-ls-v2-portfolio-runner.ts": ["penguForeignOrderConflictsWithAction"],
    "lib/disdex-runner-tick-heartbeat.ts": ["writeStable4ScopedLiveTick", "assertCurrentStable4EntryAdmission"],
    "scripts/disdex-fet-brk48-live-runner.ts": ["writeStable4ScopedLiveTick", "await runner.tick()"],
    "scripts/disdex-quality102-causal-v1-live-runner.ts": ["writeStable4ScopedLiveTick", "await built.runner.tick()"],
    "lib/disdex-quality102-causal-v1-runner.ts": ["Q102 existing-position H1 history unavailable"],
    "scripts/disdex_v52_aster_only_legacy_engine.py": [
        "strategy_daily_loss_held = self.enforce_daily_loss()"],
    "scripts/disdex_v96_v52_margin_guard_runtime.py": ["SerializedMarginGuard"],
    "scripts/disdex_v12_v52_margin_guard_runtime.py": [
        "disdex_v96_v52_margin_guard_runtime.py", "runpy.run_path"],
    "scripts/ops/root/disdex-v4-resident-stop-crosscheck.py": [
        "load_v4_pin", '"/etc/disdex/runner-pins.json"', "V4_ROOT_PIN_FILE_OWNER_INVALID"],
    "scripts/ops/deploy/disdex_owner_approval.py": ["def verify("],
    "lib/owner-goal-approval.ts": ["assertOwnerGoalCandidate", "GOAL_RELEASE_PLAN_SCHEMA"],
    "lib/server/owner-goal-attestation.ts": ["verifyOwnerGoalRelease"],
    ".github/workflows/disdex-owner-goal-candidate-ci.yml": ["candidate-goal-contract"],
    "app/api/system/deploy-approval/route.ts": ["publish_goal"],
}
STOP_ROOT = "scripts/ops/root/disdex-v4-resident-stop-crosscheck.py"
FORMAL_OLD_ROOT = "scripts/ops/deploy/disdex_stable4_safety_repair_cutover.py"
OLD_TARGET = "c7310d34ba1b6de07071d8883a2ed0de8dcce2a7"


def normalized_digest(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def verify(root: pathlib.Path = ROOT, manifest: dict | None = None) -> dict:
    root = root.resolve()
    data = manifest if manifest is not None else json.loads(
        (root / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json").read_text(encoding="utf-8"))
    if data.get("schema") != "disdex-stable4-dd30-integrated-source/v1":
        raise AssertionError("INTEGRATED_MANIFEST_SCHEMA_INVALID")
    if data.get("liveOrderAuthority") is not False or data.get("productionInstalled") is not False:
        raise AssertionError("UNVERIFIED_LIVE_AUTHORITY_FORBIDDEN")
    if data.get("ownerApprovalVerified") is not False or data.get("formalCutoverComplete") is not False:
        raise AssertionError("OLD_OWNER_APPROVAL_CANNOT_BE_REUSED")
    if data.get("v4DdEntryHold") != 0.30 or data.get("portfolioDrawdownGuaranteedBelow30") is not False:
        raise AssertionError("DD30_SCOPE_INVALID")
    expected = data.get("sourceSha256") or {}
    if set(expected) != set(REQUIRED_TOKENS):
        raise AssertionError("INTEGRATED_SOURCE_LIST_INCOMPLETE")
    contents = {}
    for rel, digest in expected.items():
        parts = pathlib.PurePosixPath(rel)
        if parts.is_absolute() or ".." in parts.parts:
            raise AssertionError("UNSAFE_SOURCE_PATH")
        path = root / rel
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            raise AssertionError("SOURCE_MISSING_OR_UNSAFE:" + rel)
        value = path.read_bytes()
        if normalized_digest(value) != digest:
            raise AssertionError("INTEGRATED_SOURCE_SHA_MISMATCH:" + rel)
        contents[rel] = value.decode("utf-8-sig")
    for rel, tokens in REQUIRED_TOKENS.items():
        for token in tokens:
            if token not in contents[rel]:
                raise AssertionError("INTEGRATED_SOURCE_PROTECTION_NOT_CONNECTED:" + rel)
    if "53a0be396719f0284af4e11b35c66a4ac7d58f79" in contents[STOP_ROOT]:
        raise AssertionError("STALE_V4_DIAGNOSTIC_PIN_NOT_REMOVED")
    # Existing master Root cutover is strictly tied to old c731 and its old
    # approval. We keep that immutable safety workflow untouched.
    old_root = (root / FORMAL_OLD_ROOT).read_text(encoding="utf-8")
    if OLD_TARGET not in old_root:
        raise AssertionError("OLD_FORMAL_CUTOVER_UNEXPECTED_CHANGE")
    if data.get("oldC731FormalCutoverMayBeUsed") is not False:
        raise AssertionError("OLD_PLAN_MUST_REMAIN_BLOCKED")
    return {
        "integratedFilesVerified": len(contents),
        "ownerGoalApprovalCode": "PRESERVED",
        "v4Dd30EntryHold": "PASS",
        "v4StopDiagnosticDynamicPin": "PASS",
        "marginGuardExpectedEntrypointPresent": "PASS",
        "v52PenguQ102ProtectedExitSources": "PASS",
        "oldC731Cutover": "BLOCKED_REQUIRES_NEW_EXACT_SHA_GOAL_PLAN",
        "productionInstalled": False,
        "liveOrderAuthorization": False,
    }


def main() -> int:
    try:
        result = verify()
    except Exception as exc:
        print("STABLE4_DD30_INTEGRATED_SOURCE_BLOCKED:" + str(exc), file=sys.stderr)
        return 2
    print("STABLE4_DD30_INTEGRATED_SOURCE_OFFLINE_PASS")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
