import assert from "node:assert/strict";
import {createHash,generateKeyPairSync,sign} from "node:crypto";
import test from "node:test";
import {canonicalJson} from "../lib/deploy-approval-token";
import {prepareV4ScopedHoldIssuance} from "../lib/v12-v4-scoped-hold-issuance";
import {V12_V4_TIME_EMERGENCY_RESEARCH_ID} from "../lib/v12-v4-time-emergency-stop-research";
import {RUNNER_ORDER_PERMIT_HOLD_OPERATOR,RUNNER_ORDER_PERMIT_HOLD_REASON,RUNNER_ORDER_PERMIT_HOLD_STRATEGY} from "../lib/runner-order-permit";
import {bindV4ScopedBundle} from "../scripts/ops/root/disdex-v4-scoped-hold-preflight";
import {V4_SCOPED_PUBLICATION_KEYS} from "../lib/v12-v4-scoped-hold-publication";

const now = Date.parse("2026-12-06T14:00:00Z");
const sha = "a".repeat(40);
const approvalSourceSha = "1".repeat(40);
const digest = (bytes: Uint8Array) => createHash("sha256").update(bytes).digest("hex");
const json = (value: unknown) => Buffer.from(JSON.stringify(value) + "\n");
const {publicKey,privateKey} = generateKeyPairSync("ed25519");
const identity = {status:"PASS",candidateSha:sha,capturedAt:new Date(now - 1000).toISOString()};
const staticEvidence = {
  routeSourceParity:json({...identity,routeCount:41,sourceParity:true}),
  v4ExecutionTests:json({...identity,testPasses:30,failCount:0,typecheck:true}),
};
const holdBytes = json({active:true,action:"HOLD_PROTECTED",scope:"GLOBAL",
  operator:RUNNER_ORDER_PERMIT_HOLD_OPERATOR,strategyId:RUNNER_ORDER_PERMIT_HOLD_STRATEGY,reason:RUNNER_ORDER_PERMIT_HOLD_REASON});
const scopedHold = {killSwitchSha256:digest(holdBytes),bundlePlanSha256:"b".repeat(64),runnerPlanSha256:"c".repeat(64)};
const plan = {schema:"disdex-v4-scoped-hold-issuance-plan/v1",sourceSha:sha,ordersEnabled:false,scopedHold,
  collectorSha256:"f".repeat(64),
  time37Policy:V12_V4_TIME_EMERGENCY_RESEARCH_ID, time37Acknowledgement:"I_APPROVE_V12_V4_TIME37_FIXED8_EMERGENCY_STOP",
  productionAcknowledgement:"I_AUTHORIZE_CERTIFIED_V12_V4_WITH_STABLE4_SCOPED_HOLD",
  risksAcknowledged:{v4FirstLiveFillNotYetObserved:true,weakIndependentForwardPerformance:true},
  staticEvidenceSha256:{routeSourceParity:digest(staticEvidence.routeSourceParity),v4ExecutionTests:digest(staticEvidence.v4ExecutionTests)}};

function input(planBytes = json(plan), patch: Record<string,unknown> = {}) {
  const payload = {schema:"disdex-owner-deployment-approval/v2",repository:"dunamishajime-bit/-ai-dex-manager",
    deploymentTarget:"professional-dismanager.net",operatorTarget:"DD1296_FINAL_ALLIN_10BPS",route:"GITHUB_ACTIONS",
    sourceSha:approvalSourceSha,scope:"STABLE4_SCOPED_RUNNERS",operator:"dunamishajime-bit",nonce:"d".repeat(32),
    issuedAt:now/1000-150,expiresAt:now/1000+150,planSha256:digest(planBytes),ordersEnabled:false,...patch};
  const signature = sign(null,Buffer.from(canonicalJson(payload)),privateKey).toString("base64");
  const token = Buffer.from(canonicalJson({payload,signature})).toString("base64");
  return {planBytes,sourceSha:sha,approvalSourceSha,now,ownerSignedToken:token,trustedOwnerPublicPem:publicKey.export({type:"spki",format:"pem"}),
    holdBytes,staticEvidence,bundleBinding:scopedHold,collectorSha256:plan.collectorSha256};
}

test("only a matching no-order Owner token prepares the exact V4 evidence refresh lease", () => {
  const request = input();
  const issuance = prepareV4ScopedHoldIssuance(request);
  assert.equal(issuance.lease.planSha256,digest(request.planBytes));
  assert.equal(issuance.lease.scope,"V4_EVIDENCE_REFRESH_ONLY");
  assert.equal(issuance.lease.ordersEnabled,false);
  assert.equal(issuance.time37.approvedSha,sha);
  assert.equal(issuance.time37.routeCount,37);
  assert.equal(issuance.ordersEnabled,false);
  assert.equal(issuance.lease.scopedHold.killSwitchSha256,scopedHold.killSwitchSha256);
});

test("preflight binds V4 to the exact six-Runner manifest with HYPE separate", () => {
  const v4 = {runner:"V12_V4",sourceSha:sha,scope:"V12_V4",operation:"V12_V4_SCOPED_ORDER_ENABLE",planSha256:"c".repeat(64)};
  const bundles = {schema:"STABLE4_RUNNER_BUNDLE_MANIFEST_V1",sourceSha:sha,scope:"STABLE4_SCOPED_RUNNERS",ordersEnabled:true,
    operation:"STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE",safety:{globalHold:"must_remain_active",residentStop:"preserve",h48:"separate_exact_scope"},
    runners:[v4,...["FET_BRK48_RESIDUAL","IDLE_PRIORITY_SHORT","PENGU_V8","QUALITY102_CAUSAL_V1","V52"].map(runner=>({runner}))]};
  const bytes = json(bundles);
  assert.deepEqual(bindV4ScopedBundle(bytes,holdBytes,sha),{...scopedHold,bundlePlanSha256:digest(bytes)});
  assert.throws(() => bindV4ScopedBundle(json({...bundles,runners:[...bundles.runners,{runner:"HYPE_TREND_LONG"}]}),holdBytes,sha), /PREFLIGHT_BUNDLE/);
  assert.throws(() => bindV4ScopedBundle(json({...bundles,runners:[{...v4,scope:"FULL_PROJECT"},...bundles.runners.slice(1)]}),holdBytes,sha), /V4_CHILD_PLAN/);
});

test("publication requires predecessor digests under the exact signed v2 plan", () => {
  const previousSha256 = Object.fromEntries(V4_SCOPED_PUBLICATION_KEYS.map(key => [key,null]));
  const signed = {...plan,schema:"disdex-v4-scoped-hold-issuance-plan/v2",previousSha256};
  assert.deepEqual(prepareV4ScopedHoldIssuance(input(json(signed))).previousSha256,previousSha256);
  assert.equal(prepareV4ScopedHoldIssuance(input()).previousSha256,undefined);
  assert.throws(() => prepareV4ScopedHoldIssuance(input(json({...signed,previousSha256:{certificate:null}}))), /PREDECESSORS_INVALID/);
  const original = input(json(signed));
  assert.throws(() => prepareV4ScopedHoldIssuance({...original,planBytes:json({...signed,
    previousSha256:{...previousSha256,certificate:"f".repeat(64)}})}), /TOKEN/);
});

test("V4-only issuance requires its own exact no-order token and predecessor plan", () => {
  const previousSha256 = Object.fromEntries(V4_SCOPED_PUBLICATION_KEYS.map(key => [key,null]));
  const bytes = json({...plan,schema:"disdex-v4-scoped-hold-issuance-plan/v3",previousSha256});
  const result = prepareV4ScopedHoldIssuance(input(bytes,{scope:"V12_V4"}));
  assert.equal(result.ordersEnabled,false);
  assert.equal(result.time37.approvedSha,sha);
  assert.deepEqual(result.previousSha256,previousSha256);
  for (const patch of [{scope:"FULL_PROJECT"},{scope:"STABLE4_SCOPED_RUNNERS"},{scope:"V12_V4",ordersEnabled:true}]) {
    assert.throws(() => prepareV4ScopedHoldIssuance(input(bytes,patch)), /TOKEN/);
  }
  assert.throws(() => prepareV4ScopedHoldIssuance(input(json({...plan,
    schema:"disdex-v4-scoped-hold-issuance-plan/v3",previousSha256:{certificate:null}}),{scope:"V12_V4"})), /PREDECESSORS/);
});

test("rejects changed plan bytes, HOLD, static facts, expiry, or authority", () => {
  const request = input();
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,planBytes:Buffer.concat([request.planBytes,Buffer.from(" ")])}), /TOKEN/);
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,holdBytes:json({active:false})}), /HOLD/);
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,staticEvidence:{...staticEvidence,routeSourceParity:json({...identity,routeCount:40})}}), /STATIC/);
  for (const patch of [{ordersEnabled:true},{scope:"V12_V4"},{sourceSha:"e".repeat(40)},{expiresAt:now/1000-1}]) {
    assert.throws(() => prepareV4ScopedHoldIssuance(input(json(plan),patch)), /TOKEN/);
  }
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,bundleBinding:{...scopedHold,runnerPlanSha256:"e".repeat(64)}}), /BUNDLE/);
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,collectorSha256:"e".repeat(64)}), /COLLECTOR_DIGEST/);
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,sourceSha:"e".repeat(40)}), /POLICY/);
  assert.throws(() => prepareV4ScopedHoldIssuance({...request,approvalSourceSha:sha}), /TOKEN/);
});

test("exact lease, signed account inventory and current HOLD are required for the v5 certificate", () => {
  const issuance = prepareV4ScopedHoldIssuance(input());
  const capturedAt = new Date(now + 1000).toISOString();
  const refreshGeneration = "test-fresh-round";
  const frame = {...identity,capturedAt,refreshGeneration,readOnly:true,signedGet:true,mutationCalls:0};
  const positions = [{symbol:"BTCUSDT",positionAmt:"0"}];
  const payloads = {establishedAsterOrders:{...frame,positions,openOrders:[]},signedAsterAccount:{...frame,positions,openOrders:[]},
    sharedRiskAndPeers:{...frame,sharedRiskHealthy:true,marginGuardHealthy:true,pendingCount:0,killSwitch:true,scopedHold}};
  function commit(evidencePayloads = payloads) {
    return {schema:"disdex-v4-dynamic-evidence-commit/v1",sha,scope:issuance.lease.scope,
      ordersEnabled:false,authorizesTrading:false,capturedAt,refreshGeneration,leaseId:issuance.lease.leaseId,
      planSha256:issuance.lease.planSha256,leaseApprovedAt:issuance.lease.approvedAt,leaseExpiresAt:issuance.lease.expiresAt,
      evidencePayloads,evidenceSha256:Object.fromEntries(Object.entries(evidencePayloads).map(([key,value]) =>
        [key,digest(Buffer.from(JSON.stringify(value,null,2)+"\n"))]))};
  }
  const verifiedAt = now + 2000;
  const certificate = issuance.buildCertificate(commit(),holdBytes,verifiedAt);
  assert.equal(certificate.schema,"disdex-v12-v4-production-certification/v5");
  assert.deepEqual(certificate.scopedHold,scopedHold);
  assert.equal(certificate.verifiedRoutes.length,41);
  assert.throws(() => issuance.buildCertificate({...commit(),leaseId:"e".repeat(32)},holdBytes,verifiedAt), /LEASE_BINDING/);
  assert.throws(() => issuance.buildCertificate(commit(),holdBytes,now+151000), /TOKEN_EXECUTION_EXPIRED/);
  assert.throws(() => issuance.buildCertificate(commit({...payloads,signedAsterAccount:{...payloads.signedAsterAccount,
    positions:[{symbol:"BTCUSDT",positionAmt:"0.001"}]}}),holdBytes,verifiedAt), /VENUE_NOT_FLAT/);
  assert.throws(() => issuance.buildCertificate(commit(),json({active:false}),verifiedAt), /HOLD/);
});
