import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import vm from "node:vm";
import ts from "typescript";
import { renderToStaticMarkup } from "react-dom/server";

const req = createRequire(import.meta.url);
const blocked = "H48_STOP8_REVIEWED_EXACT_PLAN_REQUIRED";
const id = "11111111-1111-4111-8111-111111111111";
const op = "HYPE_STABLE4_H48_STOP8_LIVE";
const sha = "a".repeat(40), plan = "b".repeat(64);
const env = Object.freeze({
  ADMIN_CONTACT_EMAIL: "offline@example.invalid",
  DISDEX_DEPLOY_OTP_PEPPER: "offline-fixture-only",
  DISDEX_HP_APPROVAL_BRIDGE_SECRET: "offline-fixture-bridge",
  NEXT_PUBLIC_APP_URL: "http://localhost:3000",
});
function forbidden(name) { return () => { throw Error("UNEXPECTED_SIDE_EFFECT:" + name); }; }
function load(file, modules) {
  const code = ts.transpileModule(readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
      esModuleInterop: true, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  const mod = {exports:{}};
  const safeRequire = name => {
    if (Object.hasOwn(modules,name)) return modules[name];
    throw Error("UNMOCKED_IMPORT:" + name);
  };
  vm.runInNewContext(code, {module:mod,exports:mod.exports,require:safeRequire,
    process:{env},Buffer,Date,URL,console}, {filename:file});
  return mod.exports;
}
const policy = load("lib/deploy-approval-token.ts", {
  crypto:req("node:crypto"), fs:{readFileSync:forbidden("key read")},
});
const next = req("next/server");
const reactRuntime = req("react/jsx-runtime");
function fixture(status="PENDING", overrides={}) {
  return {id,operation:op,scope:"HYPE_TREND_LONG",ordersEnabled:true,
    targetSha:sha,planSha256:plan,requestActor:"dunamishajime-bit",
    createdAt:Date.now()-1000,requestExpiresAt:Date.now()+3600000,status,...overrides};
}
function harness(initial, opts={}) {
  let state=initial; const counts={mail:0,challenge:0,consume:0,sign:0,create:0,mutation:0};
  const store={
    getDeploymentApproval:async()=>state,
    getDeploymentApprovalInbox:async()=>({pending:opts.history?[]:[state],history:opts.history?[state]:[]}),
    createPendingDeploymentApproval:()=>{counts.create++;throw Error("unexpected creation");},
    mutateDeploymentApprovalAtomic:async(_id,fn)=>{
      counts.mutation++;const r=fn(state);if(r.next)state=r.next;return r.result;
    },
  };
  const modules={
    "node:crypto":req("node:crypto"),crypto:req("node:crypto"),"next/server":next,
    "@/lib/deploy-approval-token":{...policy,
      issueDeploymentApprovalToken:()=>{counts.sign++;throw Error("signing forbidden");},
      loadDeploymentApprovalPrivateKey:()=>{counts.sign++;throw Error("key access forbidden");}},
    "@/lib/server/deploy-approval-store":store,
    "@/lib/mail-service":{sendEmail:async(to)=>{assert.equal(to,"offline@example.invalid");counts.mail++;return {success:true,simulated:false};}},
    "@/lib/server/otp-challenge-store":{
      createOtpChallenge:async(input)=>{counts.challenge++;assert.equal(input.expiresAt-input.now,300000);return {id:"fixture-challenge"};},
      consumeOtpChallenge:async()=>{counts.consume++;return {ok:true};}},
    "@/lib/server/owner-session":{verifyRequestSession:()=>{if(opts.unauth)throw Error("unauthenticated");return {subject:"fixture"};},
      OWNER_SESSION_COOKIE:"fixture-session",loadOwnerSessionKey:()=>Buffer.alloc(32),verifyOwnerSession:()=>{}},
    "@/lib/server/request-security":{requireSameOriginMutation:()=>{}},
    "@/lib/deploy-all-runners-task":{},"@/lib/stable4-runner-bundle":{},
    "@/lib/owner-goal-approval":{},"@/lib/server/owner-goal-attestation":{},
    "next/headers":{cookies:async()=>({get:()=>({value:"fixture"})}),headers:async()=>({get:()=>"localhost"})},
    "next/navigation":{redirect:forbidden("redirect")},
    "react/jsx-runtime":reactRuntime,
  };
  return {counts,modules,state:()=>state};
}
function form(intent) {
  const f=new URLSearchParams({intent,requestId:id,approvalCode:"123456"});
  return new next.NextRequest("http://localhost:3000/api/production-approval",{
    method:"POST",headers:{"content-type":"application/x-www-form-urlencoded",cookie:"disdex_production_otp_challenge=fixture; disdex_admin_deploy_otp_challenge=fixture"},body:f});
}
function json(body, auth=true) {
  return new next.NextRequest("http://localhost:3000/api/system/deploy-approval",{
    method:"POST",headers:{"content-type":"application/json",authorization:auth?"Bearer offline-fixture-bridge":"Bearer invalid"},body:JSON.stringify(body)});
}
const empty={mail:0,challenge:0,consume:0,sign:0,create:0,mutation:0};
for(const route of ["app/api/production-approval/route.ts","app/api/admin/deploy-approval/route.ts"]){
  for(const [status,intent] of [["PENDING","request-otp"],["OTP_SENT","verify-otp"]]){
    test(route+" rejects unreviewed "+status+" before email/OTP/sign",async()=>{
      const h=harness(fixture(status));const {POST}=load(route,h.modules);
      const res=await POST(form(intent));
      assert.equal(new URL(res.headers.get("location")).searchParams.get("error"),blocked);
      assert.equal(h.state().status,status);assert.deepEqual(h.counts,empty);
    });
  }
  test(route+" expires old pending record without email or sign",async()=>{
    const h=harness(fixture("PENDING",{requestExpiresAt:Date.now()-1}));
    const res=await load(route,h.modules).POST(form("request-otp"));
    assert.equal(res.status,307);assert.equal(h.state().status,"EXPIRED");
    assert.deepEqual(h.counts,{...empty,mutation:1});
  });
  test(route+" denies unauthenticated request",async()=>{
    const h=harness(fixture(),{unauth:true});const res=await load(route,h.modules).POST(form("request-otp"));
    assert.equal(res.status,403);assert.deepEqual(h.counts,empty);
  });
}
test("legacy non-STOP8 mock email preserves five-minute OTP and pending is not approved",async()=>{
  const legacy="V12_V4_LIVE", p=policy.DEPLOY_APPROVAL_OPERATION_POLICY[legacy];
  const h=harness(fixture("PENDING",{operation:legacy,scope:p.scope,ordersEnabled:p.ordersEnabled}));
  const res=await load("app/api/production-approval/route.ts",h.modules).POST(form("request-otp"));
  assert.equal(res.status,307);assert.equal(h.state().status,"OTP_SENT");assert.deepEqual(h.counts,{...empty,mail:1,challenge:1,mutation:1});
});
test("system legacy publish refuses STOP8 across exact-policy and legacy-policy variants",async()=>{
  const h=harness(fixture());const {POST}=load("app/api/system/deploy-approval/route.ts",h.modules);
  for(const h48_policy of ["H48_R4_RESIDENT_STOP8","H48_TIME_ONLY"]){
    const res=await POST(json({action:"publish",operation:op,target_sha:sha,plan_sha256:plan,actor:"dunamishajime-bit",h48_policy}));
    assert.equal(res.status,400);assert.equal((await res.json()).error,"invalid production approval request");
  }
  assert.deepEqual(h.counts,empty);
});
test("system legacy redeem refuses even stored approved STOP8 before mutation or signing",async()=>{
  const h=harness(fixture("APPROVED",{approvedAt:Date.now()}));
  const {POST}=load("app/api/system/deploy-approval/route.ts",h.modules);
  const res=await POST(json({action:"redeem",operation:op,approval_id:id,target_sha:sha,plan_sha256:plan,run_id:"123"}));
  assert.equal(res.status,400);assert.equal((await res.json()).error,"invalid redemption request");
  assert.equal(h.state().status,"APPROVED");assert.deepEqual(h.counts,empty);
});
for(const status of ["PENDING","OTP_SENT","APPROVED","REDEEMED","EXPIRED"]){
  test("HP actual page renders unreviewed "+status+" as blocked, no approval action",async()=>{
    const h=harness(fixture(status));const page=load("app/production-approval/page.tsx",h.modules);
    const html=renderToStaticMarkup(await page.default({}));
    assert.match(html,/BLOCKED_UNREVIEWED/);assert.match(html,/CERTIFICATE ONLY/);
    assert.deepEqual([...html.matchAll(/name="intent" value="([^"]+)"/g)].map(m=>m[1]),["PENDING","OTP_SENT"].includes(status)?["cancel"]:[]);
    assert.doesNotMatch(html,/本人認証済みです|GitHub Actionが承認証明を取得済み/);
  });
}
test("HP history does not display unreviewed APPROVED as valid",async()=>{
  const h=harness(fixture("APPROVED"),{history:true});const page=load("app/production-approval/page.tsx",h.modules);
  const html=renderToStaticMarkup(await page.default({searchParams:Promise.resolve({view:"history"})}));
  assert.match(html,/BLOCKED_UNREVIEWED/);assert.doesNotMatch(html,/Status: APPROVED/);
});


// Generic non-H48 legacy orchestration remains covered here. STOP8 legacy
// publish/redeem is always denied; canonical H48 goals are exercised by
// hype-h48-gpt05-owner-goal-route.test.mjs. These isolated VM tokens are
// deliberately unsigned and cannot be used by a real service.
const legacyOp = "V12_V4_LIVE";
function positiveHarness(){
  const h=harness(null);
  let record=null, challenge=null, mail=null, minted=0, keyReads=0, subject="fixture", mailFails=false;
  const exact=x=>x.targetSha===sha&&x.planSha256===plan&&x.actor==="dunamishajime-bit";
  const policyMock={...policy,
    loadDeploymentApprovalPrivateKey:()=>{keyReads++;return "NOT-A-KEY-OFFLINE-FIXTURE";},
    issueDeploymentApprovalToken:x=>{
      assert.equal(x.privateKey,"NOT-A-KEY-OFFLINE-FIXTURE");
      assert.equal(x.targetSha,sha);assert.equal(x.planSha256,plan);
      assert.equal(x.ttlSeconds,300);
      assert.equal(x.scope,policy.DEPLOY_APPROVAL_OPERATION_POLICY[legacyOp].scope);
      assert.equal(x.ordersEnabled,policy.DEPLOY_APPROVAL_OPERATION_POLICY[legacyOp].ordersEnabled);
      return {token:"UNSIGNED_OFFLINE_FIXTURE_"+(++minted),payload:{expiresAt:Math.floor(Date.now()/1000)+300}};
    }};
  h.modules["@/lib/deploy-approval-token"]=policyMock;
  h.modules["@/lib/server/deploy-approval-store"]={
    createPendingDeploymentApproval:async x=>{
      assert.equal(x.operation,legacyOp);assert.ok(exact({...x,actor:x.requestActor}));
      record=fixture("PENDING",{...x,requestExpiresAt:Date.now()+86400000});return record;
    },
    getDeploymentApproval:async()=>record,
    getDeploymentApprovalInbox:async()=>({pending:record?[record]:[],history:[]}),
    sanitizeDeploymentApproval:x=>{const {approvalToken,...safe}=x;return safe;},
    mutateDeploymentApprovalAtomic:async(_id,fn)=>{const r=fn(record);if(r.next)record=r.next;return r.result;},
  };
  h.modules["@/lib/server/owner-session"].verifyRequestSession=()=>({subject});
  h.modules["@/lib/mail-service"].sendEmail=async(to,_title,body)=>{
    assert.equal(to,"offline@example.invalid");mail=body;return {success:!mailFails,simulated:false};
  };
  h.modules["@/lib/server/otp-challenge-store"]={
    createOtpChallenge:async x=>{
      assert.equal(x.expiresAt-x.now,300000);assert.equal(x.maxAttempts,5);
      challenge={...x,id:"fixture",used:false,remaining:5};return challenge;
    },
    consumeOtpChallenge:async x=>{
      if(!challenge||challenge.used||challenge.expiresAt<Date.now()||x.id!==challenge.id||x.subject!==challenge.subject||x.purpose!==challenge.purpose)
        return {ok:false,reason:"EXPIRED"};
      if(x.codeHash!==challenge.codeHash){
        challenge.remaining--;if(!challenge.remaining)challenge.used=true;
        return {ok:false,reason:"INVALID_CODE",remainingAttempts:challenge.remaining};
      }
      challenge.used=true;return {ok:true};
    }
  };
  return {modules:h.modules,state:()=>record,mail:()=>mail,challenge:()=>challenge,minted:()=>minted,keyReads:()=>keyReads,
    alter:x=>{record={...record,...x}},setSubject:x=>{subject=x},failMail:()=>{mailFails=true}};
}
const publishBody={action:"publish",operation:legacyOp,target_sha:sha,plan_sha256:plan,actor:"dunamishajime-bit"};
const redeemBody={action:"redeem",operation:legacyOp,approval_id:id,target_sha:sha,plan_sha256:plan,run_id:"123"};
function otpForm(intent,code="123456"){
 const f=new URLSearchParams({intent,requestId:id,approvalCode:code});
 return new next.NextRequest("http://localhost:3000/api/production-approval",{
  method:"POST",headers:{"content-type":"application/x-www-form-urlencoded",cookie:"disdex_production_otp_challenge=fixture; disdex_admin_deploy_otp_challenge=fixture"},body:f});
}
async function setupPositive(route="app/api/production-approval/route.ts"){
 const h=positiveHarness(),system=load("app/api/system/deploy-approval/route.ts",h.modules),hp=load(route,h.modules);
 const res=await system.POST(json(publishBody));assert.equal(res.status,201);
 assert.equal(h.state().status,"PENDING");
 return {h,system,hp};
}
function codeFromMail(h){return h.mail().match(/承認コード: (\d{6})/)[1];}
for(const route of ["app/api/production-approval/route.ts","app/api/admin/deploy-approval/route.ts"]){
 test("fixture-only non-H48 legacy complete approval/redeem "+route,async()=>{
   const {h,system,hp}=await setupPositive(route);
   assert.equal((await system.POST(json(redeemBody))).status,409);
   await hp.POST(otpForm("request-otp"));
   assert.equal(h.state().status,"OTP_SENT");assert.equal(h.minted(),0);
   assert.doesNotMatch(h.mail(),/H48 STOP8|証明書発行専用/);
   assert.ok(h.mail().includes(sha)&&h.mail().includes(plan));
   const code=codeFromMail(h);
   await hp.POST(otpForm("verify-otp",code==="000000"?"000001":"000000"));
   assert.equal(h.state().status,"OTP_SENT");assert.equal(h.minted(),0);
   await hp.POST(otpForm("verify-otp",code));
   assert.equal(h.state().status,"APPROVED");assert.equal(h.minted(),1);
   assert.equal(h.state().approvalToken,"UNSIGNED_OFFLINE_FIXTURE_1");
   await hp.POST(otpForm("verify-otp",code));assert.equal(h.minted(),1);
   for(const altered of [{target_sha:"c".repeat(40)},{plan_sha256:"d".repeat(64)},{operation:"HYPE_STABLE4_H48_TIME_ONLY_LIVE"}]){
     assert.equal((await system.POST(json({...redeemBody,...altered}))).status,409);
   }
   const res=await system.POST(json(redeemBody));assert.equal(res.status,200);
   assert.equal((await res.json()).token,"UNSIGNED_OFFLINE_FIXTURE_2");
   assert.equal(h.state().status,"REDEEMED");assert.equal(h.state().redeemedByRunId,"123");
   assert.equal((await system.POST(json({...redeemBody,run_id:"124"}))).status,409);
   const replay=await system.POST(json(redeemBody));assert.equal(replay.status,200);
   assert.equal((await replay.json()).replay,true);assert.equal(h.minted(),2);
   assert.equal(h.keyReads(),2);
 });
}
test("STOP8 legacy publish and redeem remain blocked even if exact-plan helpers accept",async()=>{
 const initial=fixture("APPROVED",{approvedAt:Date.now()});
 const h=harness(initial);
 h.modules["@/lib/deploy-approval-token"]={
   ...h.modules["@/lib/deploy-approval-token"],
   isExactH48Stop8ApprovalIdentity:()=>true,
   isExactH48Stop8ApprovalRequest:()=>true,
 };
 const system=load("app/api/system/deploy-approval/route.ts",h.modules);
 for(const altered of [{},{actor:"other"},{target_sha:"c".repeat(40)},{plan_sha256:"d".repeat(64)},{h48_policy:"H48_TIME_ONLY"}]){
   const res=await system.POST(json({...publishBody,operation:op,h48_policy:"H48_R4_RESIDENT_STOP8",...altered}));
   assert.equal(res.status,400);assert.equal((await res.json()).error,"invalid production approval request");
 }
 const redeemed=await system.POST(json({...redeemBody,operation:op}));
 assert.equal(redeemed.status,400);assert.equal((await redeemed.json()).error,"invalid redemption request");
 assert.deepEqual(h.state(),initial);assert.deepEqual(h.counts,empty);
});
test("fixture-only OTP expires independently of pending request",async()=>{
 const {h,hp}=await setupPositive();await hp.POST(otpForm("request-otp"));
 h.challenge().expiresAt=Date.now()-1;await hp.POST(otpForm("verify-otp",codeFromMail(h)));
 assert.ok(h.state().requestExpiresAt>Date.now());assert.equal(h.state().status,"OTP_SENT");assert.equal(h.minted(),0);
});
test("fixture-only expired request cannot be approved with fresh OTP",async()=>{
 const {h,hp}=await setupPositive();await hp.POST(otpForm("request-otp"));
 h.alter({requestExpiresAt:Date.now()-1});await hp.POST(otpForm("verify-otp",codeFromMail(h)));
 assert.equal(h.state().status,"EXPIRED");assert.equal(h.minted(),0);
});
test("fixture-only wrong session cannot consume production OTP",async()=>{
 const {h,hp}=await setupPositive();await hp.POST(otpForm("request-otp"));
 h.setSubject("other-session");await hp.POST(otpForm("verify-otp",codeFromMail(h)));
 assert.equal(h.state().status,"OTP_SENT");assert.equal(h.minted(),0);
});
test("fixture-only failed email never creates OTP or approval",async()=>{
 const {h,hp}=await setupPositive();h.failMail();await hp.POST(otpForm("request-otp"));
 assert.equal(h.challenge(),null);assert.equal(h.state().status,"PENDING");assert.equal(h.minted(),0);
});
test("fixture-only legacy STOP8 cannot reuse an earlier non-H48 OTP",async()=>{
 const {h,hp}=await setupPositive();await hp.POST(otpForm("request-otp"));
 h.alter({operation:op,scope:policy.DEPLOY_APPROVAL_OPERATION_POLICY[op].scope,
   ordersEnabled:policy.DEPLOY_APPROVAL_OPERATION_POLICY[op].ordersEnabled,
   planSha256:"d".repeat(64)});
 const res=await hp.POST(otpForm("verify-otp",codeFromMail(h)));
 assert.equal(new URL(res.headers.get("location")).searchParams.get("error"),blocked);
 assert.equal(h.challenge().used,false);assert.equal(h.minted(),0);assert.equal(h.keyReads(),0);
});
test("fixture-only legacy page advances V12 state but never promotes an altered STOP8 record",async()=>{
 const {h,hp}=await setupPositive(),page=load("app/production-approval/page.tsx",h.modules);
 let html=renderToStaticMarkup(await page.default({}));
 assert.match(html,/Status: PENDING/);assert.doesNotMatch(html,/本人認証済みです/);
 await hp.POST(otpForm("request-otp"));html=renderToStaticMarkup(await page.default({}));
 assert.match(html,/Status: OTP_SENT/);assert.doesNotMatch(html,/本人認証済みです/);
 await hp.POST(otpForm("verify-otp",codeFromMail(h)));html=renderToStaticMarkup(await page.default({}));
 assert.match(html,/Status: APPROVED/);assert.match(html,/本人認証済みです/);
 h.alter({operation:op,scope:policy.DEPLOY_APPROVAL_OPERATION_POLICY[op].scope,
   ordersEnabled:policy.DEPLOY_APPROVAL_OPERATION_POLICY[op].ordersEnabled});
 html=renderToStaticMarkup(await page.default({}));
 assert.match(html,/BLOCKED_UNREVIEWED/);assert.match(html,/CERTIFICATE ONLY/);
 assert.doesNotMatch(html,/本人認証済みです|Orders: ENABLED/);
});
