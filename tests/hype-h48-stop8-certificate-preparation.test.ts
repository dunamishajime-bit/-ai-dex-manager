import {test} from "node:test";
import assert from "node:assert/strict";
import {createHash,generateKeyPairSync,sign} from "node:crypto";
import {prepareH48Stop8Certificate,prepareH48Stop8ScopedPermit,validateH48CertificatePlan,type H48CertificatePlan,type RedeemedH48Approval} from "../lib/hype-h48-stop8-certificate-preparation";
import {RUNNER_ORDER_PERMIT_HOLD_OPERATOR,RUNNER_ORDER_PERMIT_HOLD_REASON,RUNNER_ORDER_PERMIT_HOLD_STRATEGY} from "../lib/runner-order-permit";
const sha="a".repeat(40), now=1760000000000, id="11111111-1111-4111-8111-111111111111",runId="12345";
const canonical=(v:unknown):string=>JSON.stringify(Array.isArray(v)?v.map(x=>JSON.parse(canonical(x))):v&&typeof v==="object"?Object.fromEntries(Object.entries(v as Record<string,unknown>).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>[k,JSON.parse(canonical(x))])):v);
const plan:H48CertificatePlan={schema:"disdex-h48-stop8-certificate-plan/v1",repository:"dunamishajime-bit/-ai-dex-manager",
 deploymentTarget:"professional-dismanager.net",sourceSha:sha,operation:"HYPE_STABLE4_H48_STOP8_LIVE",scope:"HYPE_TREND_LONG",
 policy:"H48_R4_RESIDENT_STOP8",certificateOnly:true,separateOrderPermitRequired:true,residentStopRequired:true,residentTakeProfitRequired:false,
 stopTriggerPct:8,stopOrderType:"STOP_MARKET",stopReduceOnly:true,holdHours:48,entryGridHours:6,
 gross:{crypto:3,stock:4,total:4.25,hype:1.5},runnerMaximumDdPct:30,sharedDailyLossPct:7.5,
 maxEntryNotionalUsd:100,maxSlippageBps:20,certificateTtlMs:86400000}; // TEST VALUES ONLY
const bytes=Buffer.from(canonical(plan)+"\n"),digest=createHash("sha256").update(bytes).digest("hex");
const keys=generateKeyPairSync("ed25519"); // ephemeral unit-test key, never a production credential
const payload={schema:"disdex-owner-deployment-approval/v2",repository:plan.repository,deploymentTarget:plan.deploymentTarget,
 operatorTarget:"DD1296_FINAL_ALLIN_10BPS",route:"GITHUB_ACTIONS",sourceSha:sha,scope:plan.scope,operator:"dunamishajime-bit",
 nonce:"1".repeat(32),issuedAt:now/1000-10,expiresAt:now/1000+200,planSha256:digest,ordersEnabled:true};
const token=(p:Omit<typeof payload,"scope">&{scope:string})=>Buffer.from(canonical({payload:p,signature:sign(null,Buffer.from(canonical(p)),keys.privateKey).toString("base64")})).toString("base64");
const approval:RedeemedH48Approval={id,operation:plan.operation,scope:plan.scope,targetSha:sha,planSha256:digest,requestActor:"dunamishajime-bit",
 ordersEnabled:true,status:"REDEEMED",redeemedByRunId:runId,createdAt:now-90000,approvedAt:now-30000,redeemedAt:now-10000,requestExpiresAt:now+60000};
const input={sourceSha:sha,planBytes:bytes,approval,runId,ownerSignedToken:token(payload),
 trustedOwnerPublicPem:Buffer.from(keys.publicKey.export({format:"pem",type:"spki"})),now};
test("exact approved plan produces only certificate and no-order receipt in memory",()=>{
 const out=prepareH48Stop8Certificate(input);const b=JSON.parse(out.certificateBytes.toString()),r=JSON.parse(out.receiptBytes.toString());
 assert.equal(b.maxEntryNotionalUsd,100);assert.equal(b.residentStopRequired,true);assert.equal(b.planSha256,digest);
 assert.equal(r.ordersEnabled,false);assert.equal(r.orderPermitIssued,false);assert.equal(out.productionChanged,false);assert.equal(out.orderAuthority,false);
 assert.equal(r.certificateSha256,createHash("sha256").update(out.certificateBytes).digest("hex"));
});
test("old TIME_ONLY approval, mismatched source/run and unredeemed records fail",()=>{
 for(const delta of [{operation:"HYPE_STABLE4_H48_TIME_ONLY_LIVE"},{targetSha:"b".repeat(40)},{redeemedByRunId:"99"},{status:"APPROVED"}])
 assert.throws(()=>prepareH48Stop8Certificate({...input,approval:{...approval,...delta}}),/EXACT_REDEEMED_OWNER_APPROVAL_REQUIRED/);
});

test("STOP8 purpose claim binds a separate control SHA to the immutable runtime plan",()=>{
 const controlSha="c".repeat(40);
 const hold=Buffer.from(canonical({active:true,action:"HOLD_PROTECTED",scope:"GLOBAL",
   operator:RUNNER_ORDER_PERMIT_HOLD_OPERATOR,strategyId:RUNNER_ORDER_PERMIT_HOLD_STRATEGY,
   reason:RUNNER_ORDER_PERMIT_HOLD_REASON})+"\n");
 const killSwitchSha256=createHash("sha256").update(hold).digest("hex");
 const scoped=Buffer.from(canonical({...plan,schema:"disdex-h48-stop8-certificate-plan/v2",killSwitchSha256,
  targetHypeGross:1.5,sizingAsset:"USDT",sizingAccount:"ASTER_FUTURES",certificateTtlMs:72*3600000})+"\n");
 const planSha256=createHash("sha256").update(scoped).digest("hex");
 const goal={schema:"disdex-owner-purpose-campaign/v1",kind:"SWITCH_STRATEGY_LOGIC",operation:plan.operation,
  scope:plan.scope,subject:plan.scope,strategyId:plan.policy,ordersEnabled:true,target:plan.deploymentTarget,
  safeguardProfile:"FAIL_CLOSED_SIGNED_ROOT_V1"};
 const expected={...goal,fingerprint:createHash("sha256").update(canonical(goal)).digest("hex")};
 const claimed={...approval,status:"DISPATCHED",goal:expected,goalActiveClaim:{
  runId,candidateSha:controlSha,planSha256:"e".repeat(64),ordersEnabled:true,ciRunId:"678",claimedAt:now-10000,
 }};
 const candidate={...input,approval:claimed,planBytes:scoped,
  ownerSignedToken:token({...payload,sourceSha:controlSha,planSha256})};
 const out=prepareH48Stop8Certificate(candidate);
 assert.deepEqual([JSON.parse(out.certificateBytes.toString()).approvedSha,
  JSON.parse(out.certificateBytes.toString()).controlPlaneSha,out.orderAuthority],[sha,controlSha,false]);
 assert.throws(()=>prepareH48Stop8Certificate({...candidate,approval:{...claimed,goalActiveClaim:{...claimed.goalActiveClaim,runId:"99"}}}));
 assert.throws(()=>prepareH48Stop8Certificate({...candidate,ownerSignedToken:token({...payload,sourceSha:sha,planSha256})}));
 assert.throws(()=>prepareH48Stop8Certificate({...candidate,approval:{...claimed,goal:{...expected,strategyId:"H48_TIME_ONLY"}}}));
 const permitRun="54321";
 const permitApproval={...claimed,goalActiveClaim:{...claimed.goalActiveClaim,runId:permitRun}};
 const permitInput={...candidate,runId:permitRun,approval:permitApproval,
   ownerSignedToken:token({...payload,sourceSha:controlSha,planSha256,nonce:"2".repeat(32)}),
   installedCertificate:out.certificateBytes,installedReceipt:out.receiptBytes,currentHold:hold};
 const issued=prepareH48Stop8ScopedPermit(permitInput);
 assert.equal(issued.orderAuthority,false);
 assert.equal(issued.expiresAt,now+24*3600000-120000);
 const permit=JSON.parse(issued.permitBytes.toString());
 assert.deepEqual([permit.approvedSha,permit.planSha256,permit.killSwitchSha256,permit.approvalId],
   [sha,planSha256,killSwitchSha256,id]);
 assert.throws(()=>prepareH48Stop8ScopedPermit({...permitInput,currentHold:Buffer.concat([hold,Buffer.from(" ")])}),/HOLD_DIGEST_MISMATCH/);
 assert.throws(()=>prepareH48Stop8ScopedPermit({...permitInput,installedReceipt:Buffer.from("{}")}),/IMMUTABLE_RECEIPT_NOT_ATTESTED/);
 assert.throws(()=>prepareH48Stop8ScopedPermit({...permitInput,approval:{...permitApproval,
   goalActiveClaim:{...permitApproval.goalActiveClaim,ordersEnabled:false}}}));
 assert.throws(()=>prepareH48Stop8ScopedPermit({...permitInput,...candidate}),/ORDER_PERMIT_REQUIRES_SEPARATE_PROTECTED_RUN/);
});
test("missing limit, excessive slippage and old stop contract fail",()=>{
 for(const changed of [{maxEntryNotionalUsd:null},{maxSlippageBps:31},{residentStopRequired:false},{gross:{...plan.gross,hype:2}}])
 assert.throws(()=>validateH48CertificatePlan(Buffer.from(canonical({...plan,...changed})+"\n"),sha),/H48_CERT_PREPARE/);
});
test("changed signed plan limits cannot reuse approval",()=>{
 assert.throws(()=>prepareH48Stop8Certificate({...input,planBytes:Buffer.from(canonical({...plan,maxEntryNotionalUsd:101})+"\n")}),/EXACT_REDEEMED_OWNER_APPROVAL_REQUIRED/);
});
test("expired, reversed, wrong-scope tokens and wrong public key fail",()=>{
 for(const p of [{...payload,issuedAt:now/1000-200,expiresAt:now/1000-1},{...payload,expiresAt:payload.issuedAt-1},{...payload,scope:"V12_V4"}])
 assert.throws(()=>prepareH48Stop8Certificate({...input,ownerSignedToken:token(p)}));
 const wrong=generateKeyPairSync("ed25519").publicKey.export({format:"pem",type:"spki"});
 assert.throws(()=>prepareH48Stop8Certificate({...input,trustedOwnerPublicPem:Buffer.from(wrong)}),/SIGNATURE_INVALID/);
});
test("stale redemption and noncanonical plan fail",()=>{
 assert.throws(()=>prepareH48Stop8Certificate({...input,approval:{...approval,createdAt:now-500000,approvedAt:now-400000,redeemedAt:now-310000}}));
 assert.throws(()=>validateH48CertificatePlan(Buffer.from(JSON.stringify(plan)),sha));
});

import {assertH48CertificateMatchesPlan} from "../lib/hype-h48-stop8-certificate-plan";
test("runtime readback rejects certificate limit drift despite unchanged signed plan digest",()=>{
 const out=prepareH48Stop8Certificate(input);
 const cert=JSON.parse(out.certificateBytes.toString());
 const base={planBytes:bytes,sourceSha:sha,planSha256:digest,certificate:cert};
 assert.doesNotThrow(()=>assertH48CertificateMatchesPlan(base));
 for(const change of [{maxEntryNotionalUsd:101},{maxSlippageBps:21},{expiresAt:cert.expiresAt+1}])
   assert.throws(()=>assertH48CertificateMatchesPlan({...base,certificate:{...cert,...change}}),/CERTIFICATE_LIMITS_NOT_BOUND/);
 assert.throws(()=>assertH48CertificateMatchesPlan({...base,planBytes:Buffer.from(canonical({...plan,maxEntryNotionalUsd:101})+"\n")}),/CERTIFICATE_LIMITS_NOT_BOUND/);
});

import {mkdtemp,readFile,writeFile,rm,lstat,mkdir} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {installH48CertificateOnly} from "../lib/hype-h48-stop8-certificate-installation";
test("certificate-only publication uses immutable files and refuses overwrite",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"h48-install-test-"));
 const p={plan:join(dir,"plan.json"),certificate:join(dir,"cert.json"),receipt:join(dir,"receipt.json"),permit:join(dir,"permit.json"),lock:join(dir,"lock")};
 try{
  const result=await installH48CertificateOnly(input,p);
  assert.equal(result.orderAuthority,false);assert.equal(result.orderPermitIssued,false);
  assert.deepEqual(await readFile(p.plan),bytes);
  assert.equal(JSON.parse(await readFile(p.receipt,"utf8")).ordersEnabled,false);
  await assert.rejects(lstat(p.permit),{code:"ENOENT"});
  const prior=await readFile(p.certificate);
  await assert.rejects(installH48CertificateOnly(input,p),/EXISTING_ARTIFACT/);
  assert.deepEqual(await readFile(p.certificate),prior);
 }finally{await rm(dir,{recursive:true,force:true})}
});
test("preexisting permit, partial artifact, and busy lock reject without new receipt",async()=>{
 for(const kind of ["permit","certificate","lock"] as const){
  const dir=await mkdtemp(join(tmpdir(),"h48-block-test-"));
  const p={plan:join(dir,"plan.json"),certificate:join(dir,"cert.json"),receipt:join(dir,"receipt.json"),permit:join(dir,"permit.json"),lock:join(dir,"lock")};
  try{
   if(kind==="lock")await mkdir(p.lock);else await writeFile(p[kind],"fixture");
   await assert.rejects(installH48CertificateOnly(input,p));
   await assert.rejects(lstat(p.receipt),{code:"ENOENT"});
   await assert.rejects(lstat(p.plan),{code:"ENOENT"});
  }finally{await rm(dir,{recursive:true,force:true})}
 }
});

test("a receipt publication failure removes only this attempt's uncommitted certificate files",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"h48-install-rollback-"));
 const missing=join(dir,"not-yet-created");
 const p={plan:join(dir,"plan.json"),certificate:join(dir,"cert.json"),receipt:join(missing,"receipt.json"),
  permit:join(dir,"permit.json"),lock:join(dir,"lock")};
 try{
   await assert.rejects(installH48CertificateOnly(input,p),{code:"ENOENT"});
   for(const path of [p.plan,p.certificate,p.receipt,p.permit])await assert.rejects(lstat(path),{code:"ENOENT"});
   await mkdir(missing);
   const result=await installH48CertificateOnly(input,p);
   assert.equal(result.orderAuthority,false);
   assert.deepEqual(await readFile(p.plan),bytes);
 }finally{await rm(dir,{recursive:true,force:true})}
});

import {validateH48ProtectedShadowPlan} from "../lib/hype-h48-stop8-certificate-plan";
test("protected shadow requires exact independently pinned canonical plan",()=>{
 assert.deepEqual(validateH48ProtectedShadowPlan(bytes,sha,digest),{planSha256:digest,orderAuthority:false});
 assert.throws(()=>validateH48ProtectedShadowPlan(bytes,sha,""),/SHADOW_PLAN_PIN_REQUIRED/);
 assert.throws(()=>validateH48ProtectedShadowPlan(bytes,sha,"f".repeat(64)),/SHADOW_PLAN_DIGEST_MISMATCH/);
 assert.throws(()=>validateH48ProtectedShadowPlan(bytes,"b".repeat(40),digest));
});
