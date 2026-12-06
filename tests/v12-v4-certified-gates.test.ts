import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from 'node:crypto';
import {PRODUCTION_EXIT_CATALOG} from "../lib/v12-v4-production-lifecycle";
import {V12_V4_V2_POLICY} from "../lib/v12-v4-v2-shadow";
import {validateV4ProductionCertificate,readV4ProductionCertificate,assertV4CertifiedOrder,validateV4SharedExecutionEvidencePayloads,resolveV4EvidenceDigests} from "../lib/v12-v4-certified-gates";
import {V12_V4_CERTIFIED_GROSS_CONTRACT} from "../lib/v12-v4-production-contract";
const sha="a".repeat(40),proof="b".repeat(64),now=Date.parse("2026-10-10T02:00:00Z");
const valid={
 schema:"disdex-v12-v4-production-certification/v2",approvedSha:sha,
 policyId:V12_V4_V2_POLICY,approvedAt:"2026-10-10T01:00:00Z",validUntil:"2026-10-11T01:00:00Z",
 verifiedRoutes:PRODUCTION_EXIT_CATALOG.map(x=>x.route),evidence:{
  sourceParitySha256:proof,exitParitySha256:proof,tradeExecutionSha256:proof,
  portfolioRiskSha256:proof,protectedSameSymbolSha256:proof,independentForwardSha256:proof,
  venueLifecycle:{mode:"AUTHENTIC_PRODUCTION_HISTORY",signedOrdersSha256:proof,
   signedPositionsSha256:proof,restartRecoverySha256:proof,sameSymbolRaceSha256:proof,
   realVenueObserved:true,simulatedOnly:false},
 },approvedGross:{v12:3,crypto:3.5,total:4.75,recovery:2.5},
 forwardUnderperformanceAcknowledged:true,
 operatorAcknowledgement:"I_AUTHORIZE_CERTIFIED_V12_V4_REAL_ORDERS",
};
const evidenceCapturedAt="2026-10-10T01:30:00.000Z";
const evidencePayloads={
 routeSourceParity:{schema:"disdex-v12-v4-evidence/route-source-parity-v1",status:"PASS",candidateSha:sha,capturedAt:evidenceCapturedAt,routeCount:41,sourceParity:true},
 establishedAsterOrders:{schema:"disdex-v12-v4-evidence/established-orders-v1",status:"PASS",candidateSha:sha,capturedAt:evidenceCapturedAt,readOnly:true,mutationCalls:0},
 signedAsterAccount:{schema:"disdex-v12-v4-evidence/signed-account-v1",status:"PASS",candidateSha:sha,capturedAt:evidenceCapturedAt,readOnly:true,signedGet:true,mutationCalls:0},
 v4ExecutionTests:{schema:"disdex-v12-v4-evidence/execution-tests-v1",status:"PASS",candidateSha:sha,capturedAt:evidenceCapturedAt,testPasses:206,failCount:0,typecheck:true},
 sharedRiskAndPeers:{schema:"disdex-v12-v4-evidence/shared-risk-v1",status:"PASS",candidateSha:sha,capturedAt:evidenceCapturedAt,sharedRiskHealthy:true,marginGuardHealthy:true,killSwitch:false,pendingCount:0},
};
test("certificate validation accepts only exact 41-route, SHA-bound and current independent proof metadata",()=>{
 assert.equal(validateV4ProductionCertificate(valid,sha,now).approvedSha,sha);
 assert.throws(()=>validateV4ProductionCertificate({...valid,approvedSha:"c".repeat(40)},sha,now),/CERTIFICATE_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({...valid,verifiedRoutes:valid.verifiedRoutes.slice(1)},sha,now),/41_ROUTE/);
 assert.throws(()=>validateV4ProductionCertificate({...valid,evidence:{...valid.evidence,sourceParitySha256:""}},sha,now),/INDEPENDENT_CERT/);
 assert.throws(()=>validateV4ProductionCertificate({...valid,evidence:{...valid.evidence,venueLifecycle:undefined}},sha,now),/REAL_VENUE_LIFECYCLE/);
 assert.throws(()=>validateV4ProductionCertificate({...valid,evidence:{...valid.evidence,venueLifecycle:{...valid.evidence.venueLifecycle,mode:"SIMULATION"}}},sha,now),/REAL_VENUE_LIFECYCLE/);
 assert.throws(()=>validateV4ProductionCertificate({...valid,evidence:{...valid.evidence,venueLifecycle:{...valid.evidence.venueLifecycle,realVenueObserved:false}}},sha,now),/REAL_VENUE_LIFECYCLE/);
 assert.doesNotThrow(()=>validateV4ProductionCertificate({...valid,evidence:{...valid.evidence,venueLifecycle:{...valid.evidence.venueLifecycle,mode:"ASTER_TESTNET"}}},sha,now));
 assert.doesNotThrow(()=>validateV4ProductionCertificate({...valid,evidence:{...valid.evidence,venueLifecycle:{...valid.evidence.venueLifecycle,mode:"CONTROLLED_PRODUCTION_CANARY"}}},sha,now));
 assert.throws(()=>validateV4ProductionCertificate({...valid,forwardUnderperformanceAcknowledged:false},sha,now),/CERTIFICATE_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({...valid,approvedGross:{...valid.approvedGross,v12:2}},sha,now),/RISK_CAP/);
 assert.throws(()=>validateV4ProductionCertificate(valid,sha,now+10*86400000),/EXPIRED/);
});
test("no application data can replace protected root operator approval path",async()=>{
 await assert.rejects(()=>readV4ProductionCertificate(sha,"/tmp/fake.json"),/PATH_OVERRIDE_DENIED/);
});

test("V4 certificate caps remain bound to the V4 engine, separate from peer caps",()=>{
 assert.deepEqual(V12_V4_CERTIFIED_GROSS_CONTRACT,{v12:3,crypto:3.5,total:4.75,recovery:2.5});
 assert.equal(valid.approvedGross.v12,V12_V4_CERTIFIED_GROSS_CONTRACT.v12);
 assert.equal(valid.approvedGross.crypto,V12_V4_CERTIFIED_GROSS_CONTRACT.crypto);
});

test("current-SHA evidence payloads are content-validated before hashing grants authority",()=>{
 assert.doesNotThrow(()=>validateV4SharedExecutionEvidencePayloads(evidencePayloads,sha,now));
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({
  ...evidencePayloads,
  routeSourceParity:{...evidencePayloads.routeSourceParity,candidateSha:"c".repeat(40)},
 },sha,now),/CANDIDATE_SHA/);
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({
  ...evidencePayloads,
  signedAsterAccount:{...evidencePayloads.signedAsterAccount,mutationCalls:1},
 },sha,now),/MUTATION/);
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({
  ...evidencePayloads,
  sharedRiskAndPeers:{...evidencePayloads.sharedRiskAndPeers,marginGuardHealthy:false},
 },sha,now),/HEALTH/);
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({
  ...evidencePayloads,
  routeSourceParity:{...evidencePayloads.routeSourceParity,capturedAt:"2026-10-01T00:00:00.000Z"},
 },sha,now),/STALE/);
});

test('only the explicit bounded-refresh contract reuses sealed release-static evidence beyond 24h',()=>{
 const old={...evidencePayloads,
  routeSourceParity:{...evidencePayloads.routeSourceParity,capturedAt:'2026-10-01T00:00:00Z'},
  v4ExecutionTests:{...evidencePayloads.v4ExecutionTests,capturedAt:'2026-10-01T00:00:00Z'}};
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads(old,sha,now),/STALE/);
 assert.doesNotThrow(()=>validateV4SharedExecutionEvidencePayloads(old,sha,now,true));
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({...old,
  signedAsterAccount:{...old.signedAsterAccount,capturedAt:'2026-10-01T00:00:00Z'}},sha,now,true),/STALE/);
});

test('certificate evidence never coerces missing or boolean counters into zero',()=>{
 for(const bad of [null,undefined,'',false,true,' ']){
  assert.throws(()=>validateV4SharedExecutionEvidencePayloads({...evidencePayloads,
   sharedRiskAndPeers:{...evidencePayloads.sharedRiskAndPeers,pendingCount:bad}},sha,now),/FIELD_INVALID/);
  assert.throws(()=>validateV4SharedExecutionEvidencePayloads({...evidencePayloads,
   signedAsterAccount:{...evidencePayloads.signedAsterAccount,mutationCalls:bad}},sha,now),/FIELD_INVALID/);
 }
});

test("missing or expired ENTRY certificate cannot trap already signed existing position",async()=>{
 const doc:any={releaseSha:sha,state:{legs:{l1:{id:"l1",status:"OPEN",qty:3,
  candidate:{symbol:"ETHUSDT",effectiveSide:"LONG"}}}}};
 const exit:any={action:"EXIT",legId:"l1",symbol:"ETHUSDT",positionSide:"LONG",
  quantity:3,price:200,sequence:0,signalTs:now};
 assert.deepEqual(await assertV4CertifiedOrder(sha,exit,doc),{authorizedReduction:true});
 assert.deepEqual(await assertV4CertifiedOrder(sha,{...exit,action:"STOP"},doc),{authorizedReduction:true});
 await assert.rejects(()=>assertV4CertifiedOrder(sha,{...exit,action:"ENTRY"},doc));
 await assert.rejects(()=>assertV4CertifiedOrder(sha,{...exit,quantity:4},doc),/QUANTITY_MISMATCH/);
 await assert.rejects(()=>assertV4CertifiedOrder(sha,{...exit,symbol:"BTCUSDT"},doc),/QUANTITY_MISMATCH/);
 await assert.rejects(()=>assertV4CertifiedOrder(sha,exit,undefined),/SIGNED_V4_OWNERSHIP/);
});

const establishedSharedHistory={
 schema:"disdex-v12-v4-production-certification/v3",
 approvedSha:sha,policyId:V12_V4_V2_POLICY,
 approvedAt:"2026-10-10T01:00:00Z",validUntil:"2026-10-11T01:00:00Z",
 verifiedRoutes:PRODUCTION_EXIT_CATALOG.map(x=>x.route),
 venueEvidenceBasis:"ESTABLISHED_ASTER_PRODUCTION_EXECUTION",
 evidenceSha256:{
  routeSourceParity:proof,
  establishedAsterOrders:"c".repeat(64),
  signedAsterAccount:"d".repeat(64),
  v4ExecutionTests:"e".repeat(64),
  sharedRiskAndPeers:"f".repeat(64),
 },
 approvedGross:{v12:3,crypto:3.5,total:4.75,recovery:2.5},
 risksAcknowledged:{v4FirstLiveFillNotYetObserved:true,weakIndependentForwardPerformance:true},
 operatorAcknowledgement:"I_AUTHORIZE_CERTIFIED_V12_V4_REAL_ORDERS",
} as const;

test('bounded refresh requires a new explicit certificate contract; legacy hashes stay sealed',()=>{
 const v4={...establishedSharedHistory,schema:'disdex-v12-v4-production-certification/v4',
  operatorAcknowledgement:'I_AUTHORIZE_CERTIFIED_V12_V4_REAL_ORDERS_WITH_BOUNDED_DYNAMIC_REFRESH',
  dynamicRefreshPolicy:'BOUNDED_ROOT_REFRESH_V1'};
 assert.equal(validateV4ProductionCertificate(v4,sha,now).schema,v4.schema);
 assert.throws(()=>validateV4ProductionCertificate({...v4,dynamicRefreshPolicy:undefined},sha,now),/CERTIFICATE_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({...v4,operatorAcknowledgement:establishedSharedHistory.operatorAcknowledgement},sha,now),/CERTIFICATE_INVALID/);
 const commit={schema:'disdex-v4-dynamic-evidence-commit/v1',sha,
  scope:'V4_EVIDENCE_REFRESH_ONLY',ordersEnabled:false,authorizesTrading:false,
  refreshGeneration:'g',capturedAt:new Date(now-1000).toISOString(),leaseId:'c'.repeat(32),
  leaseApprovedAt:Math.floor(now/1000)-60,leaseExpiresAt:Math.floor(now/1000)+3600,
  planSha256:'d'.repeat(64),evidencePayloads:{establishedAsterOrders:{value:1},signedAsterAccount:{value:1},sharedRiskAndPeers:{value:1}},
  evidenceSha256:Object.fromEntries(['establishedAsterOrders','signedAsterAccount','sharedRiskAndPeers'].map(k=>[k,createHash('sha256').update(JSON.stringify({value:1},null,2)+'\n').digest('hex')]))};
 const sealed=validateV4ProductionCertificate(establishedSharedHistory,sha,now);
 const bounded=validateV4ProductionCertificate(v4,sha,now);
 assert.deepEqual(resolveV4EvidenceDigests(sealed as any,commit,now),establishedSharedHistory.evidenceSha256);
 const hashes=resolveV4EvidenceDigests(bounded as any,commit,now);
 assert.equal(hashes.routeSourceParity,establishedSharedHistory.evidenceSha256.routeSourceParity);
 assert.equal(hashes.v4ExecutionTests,establishedSharedHistory.evidenceSha256.v4ExecutionTests);
 assert.equal(hashes.signedAsterAccount,commit.evidenceSha256.signedAsterAccount);
 assert.throws(()=>resolveV4EvidenceDigests(bounded as any,{...commit,ordersEnabled:true},now),/REFRESH_COMMIT_INVALID/);
});
test("scoped certificates preserve the actual active HOLD and bind it to one bundle", () => {
 const scopedHold={killSwitchSha256:"a".repeat(64),bundlePlanSha256:"b".repeat(64),runnerPlanSha256:"c".repeat(64)};
 const certificate={...establishedSharedHistory,
  schema:"disdex-v12-v4-production-certification/v5",
  operatorAcknowledgement:"I_AUTHORIZE_CERTIFIED_V12_V4_WITH_STABLE4_SCOPED_HOLD",
  dynamicRefreshPolicy:"BOUNDED_ROOT_SCOPED_HOLD_REFRESH_V1",scopedHold};
 assert.equal(validateV4ProductionCertificate(certificate,sha,now).schema,certificate.schema);
 assert.throws(()=>validateV4ProductionCertificate({...certificate,scopedHold:undefined},sha,now),/SCOPED_HOLD_BINDING_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({...establishedSharedHistory,scopedHold},sha,now),/CERTIFICATE_INVALID/);
 const risk={...evidencePayloads.sharedRiskAndPeers,killSwitch:true,scopedHold};
 const scopedPayloads={...evidencePayloads,sharedRiskAndPeers:risk};
 assert.doesNotThrow(()=>validateV4SharedExecutionEvidencePayloads(scopedPayloads,sha,now,true,scopedHold));
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads(scopedPayloads,sha,now,true),/HEALTH_NOT_PASS/);
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({...scopedPayloads,
  sharedRiskAndPeers:{...risk,killSwitch:false}},sha,now,true,scopedHold),/SCOPED_HOLD_MISMATCH/);
 assert.throws(()=>validateV4SharedExecutionEvidencePayloads({...scopedPayloads,
  sharedRiskAndPeers:{...risk,scopedHold:{...scopedHold,bundlePlanSha256:"d".repeat(64)}}},
  sha,now,true,scopedHold),/SCOPED_HOLD_MISMATCH/);
});

test("bounded v4 certificates allow exactly 30 days while legacy certificates retain seven days", () => {
 const validUntil = new Date(now + 30 * 86400000).toISOString();
 const legacy = {...establishedSharedHistory, approvedAt: new Date(now).toISOString(), validUntil};
 const bounded = {...legacy, schema:"disdex-v12-v4-production-certification/v4",
  operatorAcknowledgement:"I_AUTHORIZE_CERTIFIED_V12_V4_REAL_ORDERS_WITH_BOUNDED_DYNAMIC_REFRESH",
  dynamicRefreshPolicy:"BOUNDED_ROOT_REFRESH_V1"};
 assert.equal(validateV4ProductionCertificate(bounded,sha,now).validUntil,validUntil);
 assert.throws(()=>validateV4ProductionCertificate({...bounded,validUntil:new Date(now+30*86400000+1).toISOString()},sha,now),/EXPIRED_OR_FUTURE/);
 assert.throws(()=>validateV4ProductionCertificate(legacy,sha,now),/EXPIRED_OR_FUTURE/);
});
test("new full LIVE production evidence accepts authentic shared Aster history without demanding nonexistent V4 fill",()=>{
 assert.equal(validateV4ProductionCertificate(establishedSharedHistory,sha,now).schema,
   "disdex-v12-v4-production-certification/v3");
 assert.throws(()=>validateV4ProductionCertificate({
  ...establishedSharedHistory,approvedSha:"c".repeat(40)},sha,now),/CERTIFICATE_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({
  ...establishedSharedHistory,verifiedRoutes:establishedSharedHistory.verifiedRoutes.slice(1)},sha,now),/41_ROUTE/);
 assert.throws(()=>validateV4ProductionCertificate({
  ...establishedSharedHistory,evidenceSha256:{...establishedSharedHistory.evidenceSha256,
   signedAsterAccount:"bad"}},sha,now),/EVIDENCE_INCOMPLETE/);
 assert.throws(()=>validateV4ProductionCertificate({
  ...establishedSharedHistory,venueEvidenceBasis:"MOCK_ONLY"},sha,now),/CERTIFICATE_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({
  ...establishedSharedHistory,risksAcknowledged:{...establishedSharedHistory.risksAcknowledged,
    v4FirstLiveFillNotYetObserved:false}},sha,now),/CERTIFICATE_INVALID/);
 assert.throws(()=>validateV4ProductionCertificate({
  ...establishedSharedHistory,approvedGross:{...establishedSharedHistory.approvedGross,total:5}},sha,now),/RISK_CAP/);
 assert.throws(()=>validateV4ProductionCertificate(establishedSharedHistory,sha,now+10*86400000),/EXPIRED/);
});

test("bounded refresh certificate remains tied to its exact release", () => {
 const bounded = {...establishedSharedHistory,
   schema: "disdex-v12-v4-production-certification/v4",
   operatorAcknowledgement: "I_AUTHORIZE_CERTIFIED_V12_V4_REAL_ORDERS_WITH_BOUNDED_DYNAMIC_REFRESH",
   dynamicRefreshPolicy: "BOUNDED_ROOT_REFRESH_V1",
 };
 assert.equal(validateV4ProductionCertificate(bounded, sha, now).schema, bounded.schema);
 assert.throws(() => validateV4ProductionCertificate(bounded, "f".repeat(40), now), /CERTIFICATE_INVALID/);
});
