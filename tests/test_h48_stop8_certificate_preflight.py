import hashlib
import json
import unittest
from scripts.research.h48_stop8_certificate_preflight import audit

def evidence():
    sha = "a" * 40
    plan = dict(schema="disdex-h48-stop8-certificate-plan/v1",
                repository="dunamishajime-bit/-ai-dex-manager", deploymentTarget="professional-dismanager.net",
                sourceSha=sha, operation="HYPE_STABLE4_H48_STOP8_LIVE", scope="HYPE_TREND_LONG",
                policy="H48_R4_RESIDENT_STOP8", certificateOnly=True, separateOrderPermitRequired=True,
                residentStopRequired=True, residentTakeProfitRequired=False, stopTriggerPct=8,
                stopOrderType="STOP_MARKET", stopReduceOnly=True, holdHours=48, entryGridHours=6,
                gross=dict(crypto=3, stock=4, total=4.25, hype=1.5), runnerMaximumDdPct=30,
                sharedDailyLossPct=7.5, maxEntryNotionalUsd=100, maxSlippageBps=20, certificateTtlMs=86400000)
    digest = hashlib.sha256((json.dumps(plan,sort_keys=True,separators=(",",":"))+"\n").encode()).hexdigest()
    return dict(activeHypeSha=sha, plan=plan, planSha256=digest, activeEntrypoint="reviewed-h48-test",
                reviewedNativeEntrypoint="reviewed-h48-test", nativeLiveRuntimeReviewed=True,
                runtimeSourcePinsVerified=True, hpStop8OperationRegistered=True, protectedCertificateIssuerReviewed=True,
                existingStop8Certificate=False, approval=dict(operation=plan["operation"], scope=plan["scope"],
                    targetSha=sha, planSha256=digest, status="APPROVED", ordersEnabled=True))

class Tests(unittest.TestCase):
    def test_review_ready_never_issues(self):
        r=audit(evidence())
        self.assertEqual(r["status"],"REVIEW_READY_NOT_ISSUED")
        for k in ("certificateIssued","orderPermitIssued","orderAuthority","productionChanged"):
            self.assertIs(r[k],False)
    def test_legacy_entrypoint(self):
        e=evidence();e["activeEntrypoint"]="scripts/disdex-hype-trend-live-runner.ts"
        self.assertIn("ACTIVE_ENTRYPOINT_NOT_REVIEWED_NATIVE_H48",audit(e)["blockers"])
    def test_plan_digest_binds_limits(self):
        e=evidence();e["plan"]["maxEntryNotionalUsd"]=200
        self.assertIn("PLAN_DIGEST_MISMATCH",audit(e)["blockers"])
    def test_missing_limits_not_defaulted(self):
        e=evidence();e["plan"].update(maxEntryNotionalUsd=None,maxSlippageBps=None,certificateTtlMs=None)
        r=audit(e)
        for k in ("OWNER_APPROVED_MAX_ENTRY_NOTIONAL_REQUIRED","OWNER_APPROVED_SLIPPAGE_REQUIRED","OWNER_APPROVED_CERTIFICATE_LIFETIME_REQUIRED"):
            self.assertIn(k,r["blockers"])
    def test_wrong_scope_and_old_approval(self):
        e=evidence();e["approval"]["operation"]="HYPE_STABLE4_H48_TIME_ONLY_LIVE"
        self.assertIn("EXACT_STOP8_OWNER_APPROVAL_REQUIRED",audit(e)["blockers"])
    def test_existing_certificate_not_overwritten(self):
        e=evidence();e["existingStop8Certificate"]=True
        self.assertIn("EXISTING_CERTIFICATE_REQUIRES_IMMUTABLE_READBACK",audit(e)["blockers"])
    def test_unreviewed_issuer_and_runtime(self):
        e=evidence();e.update(nativeLiveRuntimeReviewed=False,protectedCertificateIssuerReviewed=False)
        r=audit(e)
        self.assertIn("NATIVE_H48_LIVE_RUNTIME_NOT_REVIEWED",r["blockers"])
        self.assertIn("ROOT_CERTIFICATE_ONLY_ISSUER_NOT_REVIEWED",r["blockers"])
