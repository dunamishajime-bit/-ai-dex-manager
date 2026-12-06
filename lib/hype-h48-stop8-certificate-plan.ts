/** Shared, pure exact plan validation used by issuer and runtime readback. */
import {createHash} from "node:crypto";
const OP="HYPE_STABLE4_H48_STOP8_LIVE", POLICY="H48_R4_RESIDENT_STOP8", SCOPE="HYPE_TREND_LONG", TARGET="professional-dismanager.net", SCHEMA="disdex-h48-stop8-certificate-plan/v1";
const SCOPED_SCHEMA="disdex-h48-stop8-certificate-plan/v2";
const SHA=/^[a-f0-9]{40}$/;
const fail=(s:string):never=>{throw Error("H48_CERT_PREPARE:"+s)};
const positive=(n:unknown):n is number=>typeof n==="number"&&Number.isFinite(n)&&n>0;
const time=(n:unknown):n is number=>typeof n==="number"&&Number.isSafeInteger(n)&&n>0;
const hash=(b:Uint8Array)=>createHash("sha256").update(b).digest("hex");
function sorted(v:unknown):unknown {
 return Array.isArray(v)?v.map(sorted):v&&typeof v==="object"?
 Object.fromEntries(Object.entries(v as Record<string,unknown>).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>[k,sorted(x)])):v;
}
const canonical=(v:unknown)=>JSON.stringify(sorted(v));
export type H48CertificatePlan={
 schema:typeof SCHEMA|typeof SCOPED_SCHEMA; repository:"dunamishajime-bit/-ai-dex-manager";
 deploymentTarget:typeof TARGET; sourceSha:string; operation:typeof OP; scope:typeof SCOPE; policy:typeof POLICY;
 certificateOnly:true; separateOrderPermitRequired:true; residentStopRequired:true; residentTakeProfitRequired:false;
 stopTriggerPct:8; stopOrderType:"STOP_MARKET"; stopReduceOnly:true; holdHours:48; entryGridHours:6;
 gross:{crypto:3;stock:4;total:4.25;hype:1.5}; runnerMaximumDdPct:30; sharedDailyLossPct:7.5;
 maxEntryNotionalUsd:number; maxSlippageBps:number; certificateTtlMs:number;
 killSwitchSha256?:string;
 targetHypeGross?:1.5; sizingAsset?:"USDT"; sizingAccount?:"ASTER_FUTURES";
};
export function validateH48CertificatePlan(raw:Uint8Array,sourceSha:string):Readonly<{plan:H48CertificatePlan;planSha256:string}>{
 if(!SHA.test(sourceSha)||raw.length===0||raw.length>16384)fail("PLAN_PIN_INVALID");
 const text=Buffer.from(raw).toString("utf8");
 const p=(()=>{try{return JSON.parse(text) as H48CertificatePlan}catch{return fail("PLAN_JSON_INVALID")}})();
 if(!p!||typeof p!=="object"||!positive(p.maxEntryNotionalUsd)||!positive(p.maxSlippageBps)
  ||p.maxSlippageBps>30||!time(p.certificateTtlMs)||p.certificateTtlMs>30*86400000)fail("APPROVED_LIMITS_REQUIRED");
 const scoped=p.schema===SCOPED_SCHEMA;
 if(scoped&&(typeof p.killSwitchSha256!=="string"||!/^[a-f0-9]{64}$/.test(p.killSwitchSha256)))fail("SCOPED_HOLD_DIGEST_REQUIRED");
 if(scoped&&p.certificateTtlMs<=48*3600000+120000)fail("SCOPED_CERTIFICATE_MUST_COVER_H48_EXIT");
 const expected:H48CertificatePlan={schema:scoped?SCOPED_SCHEMA:SCHEMA,repository:"dunamishajime-bit/-ai-dex-manager",deploymentTarget:TARGET,
 sourceSha,operation:OP,scope:SCOPE,policy:POLICY,certificateOnly:true,separateOrderPermitRequired:true,
 residentStopRequired:true,residentTakeProfitRequired:false,stopTriggerPct:8,stopOrderType:"STOP_MARKET",stopReduceOnly:true,
 holdHours:48,entryGridHours:6,gross:{crypto:3,stock:4,total:4.25,hype:1.5},runnerMaximumDdPct:30,sharedDailyLossPct:7.5,
 maxEntryNotionalUsd:p.maxEntryNotionalUsd,maxSlippageBps:p.maxSlippageBps,certificateTtlMs:p.certificateTtlMs,
 ...(scoped?{killSwitchSha256:p.killSwitchSha256,targetHypeGross:1.5,sizingAsset:"USDT",sizingAccount:"ASTER_FUTURES"}:{})};
 if(text!==canonical(expected)+"\n")fail("PLAN_CONTRACT_OR_CANONICAL_MISMATCH");
 return {plan:expected,planSha256:hash(raw)};
}

export function assertH48CertificateMatchesPlan(input:{
  planBytes:Uint8Array;sourceSha:string;planSha256:string;
  certificate:{maxEntryNotionalUsd:number;maxSlippageBps:number;issuedAt:number;expiresAt:number;controlPlaneSha?:string};
}):H48CertificatePlan {
  const {plan,planSha256}=validateH48CertificatePlan(input.planBytes,input.sourceSha);
  const c=input.certificate;
  if(planSha256!==input.planSha256||(plan.schema===SCOPED_SCHEMA)!==Boolean(c.controlPlaneSha)||
     c.maxEntryNotionalUsd!==plan.maxEntryNotionalUsd||
     c.maxSlippageBps!==plan.maxSlippageBps||c.expiresAt-c.issuedAt!==plan.certificateTtlMs)
    fail("CERTIFICATE_LIMITS_NOT_BOUND_TO_SIGNED_PLAN");
  return plan;
}

/** Protected SHADOW must consume the same canonical plan, independently pinned.
 * This is a read-only identity check, never a certificate or order grant. */
export function validateH48ProtectedShadowPlan(raw:Uint8Array,sourceSha:string,expectedPlanSha256:string){
 if(!/^[a-f0-9]{64}$/.test(expectedPlanSha256))fail("SHADOW_PLAN_PIN_REQUIRED");
 const result=validateH48CertificatePlan(raw,sourceSha);
 if(result.planSha256!==expectedPlanSha256)fail("SHADOW_PLAN_DIGEST_MISMATCH");
 return Object.freeze({planSha256:result.planSha256,orderAuthority:false as const});
}
