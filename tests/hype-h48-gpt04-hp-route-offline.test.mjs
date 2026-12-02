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
test("system publish refuses unreviewed STOP8 across exact-policy and legacy-policy variants",async()=>{
  const h=harness(fixture());const {POST}=load("app/api/system/deploy-approval/route.ts",h.modules);
  for(const h48_policy of ["H48_R4_RESIDENT_STOP8","H48_TIME_ONLY"]){
    const res=await POST(json({action:"publish",operation:op,target_sha:sha,plan_sha256:plan,actor:"dunamishajime-bit",h48_policy}));
    assert.equal(res.status,409);assert.equal((await res.json()).error,blocked);
  }
  assert.deepEqual(h.counts,empty);
});
test("system redeem refuses even stored approved unreviewed STOP8 without signing",async()=>{
  const h=harness(fixture("APPROVED",{approvedAt:Date.now()}));
  const {POST}=load("app/api/system/deploy-approval/route.ts",h.modules);
  const res=await POST(json({action:"redeem",operation:op,approval_id:id,target_sha:sha,plan_sha256:plan,run_id:"123"}));
  assert.equal(res.status,409);assert.equal((await res.json()).error,blocked);
  assert.equal(h.state().status,"APPROVED");assert.deepEqual(h.counts,{...empty,mutation:1});
});
for(const status of ["PENDING","OTP_SENT","APPROVED","REDEEMED","EXPIRED"]){
  test("HP actual page renders unreviewed "+status+" as blocked, no approval action",async()=>{
    const h=harness(fixture(status));const page=load("app/production-approval/page.tsx",h.modules);
    const html=renderToStaticMarkup(await page.default({}));
    assert.match(html,/BLOCKED_UNREVIEWED/);assert.match(html,/CERTIFICATE ONLY/);
    assert.doesNotMatch(html,/name="intent"|本人認証済みです|GitHub Actionが承認証明を取得済み/);
  });
}
test("HP history does not display unreviewed APPROVED as valid",async()=>{
  const h=harness(fixture("APPROVED"),{history:true});const page=load("app/production-approval/page.tsx",h.modules);
  const html=renderToStaticMarkup(await page.default({searchParams:Promise.resolve({view:"history"})}));
  assert.match(html,/BLOCKED_UNREVIEWED/);assert.doesNotMatch(html,/Status: APPROVED/);
});
