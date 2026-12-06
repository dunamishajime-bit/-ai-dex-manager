import test from "node:test";
import assert from "node:assert/strict";
import {generateKeyPairSync,sign} from "node:crypto";
import {assertIdleOperationalEnvironment,assertIdleR26OperationalCertificate,operationalCertificatePayload,verifyIdleR26OperationalSignature,IDLE_R26_OPERATIONAL_SOURCE_FILES} from "../lib/idle-r26-operational-certificate";
const sha="a".repeat(40),plan="b".repeat(64),goal="8f987580-4c83-4838-b18f-92c4c2f256bf",now=1_800_000_000_000;
function fixture():any{return {schema:"disdex-idle-r26-operational-entry-certificate/v3",runner:"IDLE_PRIORITY_SHORT",
 policy:"IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL",approvedSha:sha,controlPlaneSha:"c".repeat(40),goalId:goal,planSha256:plan,
 sourceFiles:Object.fromEntries(IDLE_R26_OPERATIONAL_SOURCE_FILES.map(p=>[p,"1".repeat(64)])),verifierSha256:"2".repeat(64),ddGuardSha256:"5".repeat(64),
 safeguardProfile:{cryptoGross:3,stockGross:4,totalGross:4.25,sharedDailyLossPct:7.5,runnerDdEntryHoldPct:30,
 ddScope:"PERSISTENT_NEW_ENTRY_HOLD",stopAndExitProtection:"EXISTING_POLICY_PRESERVED",marginGuard:"REQUIRED",pendingExposure:"REQUIRED",sharedRiskWriter:"SINGLE"},
 evidence:{candidateCiRunId:"47568107222",rootRunId:"47530898442",signedVenueGets:3,venueObservedAt:now,preflightSha256:"3".repeat(64),
 adoptedResearchSha:"2f18e00f540c49173ab9330e1c69a6e7b32fe1f1"},
 research:{historicalBtCertification:"NOT_CERTIFIED",historicalDataCoverage:"PARTIAL",nativeVenueHistoryCertification:"NOT_CERTIFIED",maxDrawdown30Guaranteed:false},
 issuedAt:now,expiresAt:now+86400000,issuerSignatureBase64:""};}
const expected={runtimeSha:sha,planSha256:plan,goalId:goal};
test("operational contract is independent of historical BT certification",()=>{
 const c=fixture();assert.equal(assertIdleR26OperationalCertificate(c,expected,now).research.historicalBtCertification,"NOT_CERTIFIED");
});
test("all risk and protection requirements are mandatory",()=>{
 for(const [key,value] of Object.entries({cryptoGross:3.5,stockGross:1.5,totalGross:3.5,sharedDailyLossPct:5,
  runnerDdEntryHoldPct:31,ddScope:"GUARANTEED_HARD_CAP",stopAndExitProtection:"DISABLED",marginGuard:"OPTIONAL",pendingExposure:"OPTIONAL",sharedRiskWriter:"MULTIPLE"})){
  const c=fixture();c.safeguardProfile[key]=value;assert.throws(()=>assertIdleR26OperationalCertificate(c,expected,now));
 }
});
test("wrong Runner/source/goal/plan and forged research claims fail",()=>{
 for(const [key,value] of Object.entries({runner:"HYPE_TREND_LONG",approvedSha:"d".repeat(40),goalId:"other",planSha256:"e".repeat(64)})){
  const c=fixture();c[key]=value;assert.throws(()=>assertIdleR26OperationalCertificate(c,expected,now));
 }
 for(const [key,value] of Object.entries({historicalBtCertification:"CERTIFIED",historicalDataCoverage:"COMPLETE",nativeVenueHistoryCertification:"CERTIFIED",maxDrawdown30Guaranteed:true})){
  const c=fixture();c.research[key]=value;assert.throws(()=>assertIdleR26OperationalCertificate(c,expected,now));
 }
});
test("missing source, missing CI, stale issuance evidence and oversized lifetime fail",()=>{
 const cases=[(c:any)=>delete c.sourceFiles[IDLE_R26_OPERATIONAL_SOURCE_FILES[0]],
 (c:any)=>c.evidence.candidateCiRunId="",
 (c:any)=>c.evidence.signedVenueGets=2,(c:any)=>c.evidence.venueObservedAt=now-300001,
 (c:any)=>c.expiresAt=now+31*86400000,(c:any)=>c.issuedAt=now+1];
 for(const change of cases){const c=fixture();change(c);assert.throws(()=>assertIdleR26OperationalCertificate(c,expected,now));}
});
test("real Ed25519 signature rejects tampering, wrong issuer and expiry",()=>{
 const {privateKey,publicKey}=generateKeyPairSync("ed25519");const c=fixture();
 c.issuerSignatureBase64=sign(null,Buffer.from(operationalCertificatePayload(c)),privateKey).toString("base64");
 const pub=publicKey.export({type:"spki",format:"pem"}).toString();
 verifyIdleR26OperationalSignature(c,pub,expected,now);
 const bad=structuredClone(c);bad.sourceFiles[IDLE_R26_OPERATIONAL_SOURCE_FILES[0]]="4".repeat(64);
 assert.throws(()=>verifyIdleR26OperationalSignature(bad,pub,expected,now));
 const other=generateKeyPairSync("ed25519").publicKey.export({type:"spki",format:"pem"}).toString();
 assert.throws(()=>verifyIdleR26OperationalSignature(c,other,expected,now));
 assert.throws(()=>verifyIdleR26OperationalSignature(c,pub,expected,c.expiresAt));
});

test("operational proof requires real pre-order DD wiring",()=>{
 const env={DISDEX_STABLE4_DD_PREORDER_REQUIRED:"true",DISDEX_STABLE4_DD_RUNNER:"IDLE",DISDEX_STABLE4_DD_STATE_PATH:"/var/lib/disdex/shared/stable4-live/dd-ledger.json"};
 assert.doesNotThrow(()=>assertIdleOperationalEnvironment(env));
 for(const bad of [{},{...env,DISDEX_STABLE4_DD_PREORDER_REQUIRED:"false"},{...env,DISDEX_STABLE4_DD_RUNNER:"FET"},{...env,DISDEX_STABLE4_DD_STATE_PATH:"/tmp/fake"}])assert.throws(()=>assertIdleOperationalEnvironment(bad));
});
