import {createHash,createPublicKey,verify} from "node:crypto";
import {open} from "node:fs/promises";
import {constants} from "node:fs";
export const IDLE_R26_OPERATIONAL_SCHEMA="disdex-idle-r26-operational-entry-certificate/v3" as const;
export const IDLE_R26_OPERATIONAL_PUBLIC_KEY="/etc/disdex/attestation/idle-r26-operational-issuer-ed25519.pem";
export const IDLE_R26_OPERATIONAL_SOURCE_FILES=[
 "config/idlePriorityShortPolicy.ts","config/idlePriorityShortRuntime.ts",
 "lib/idle-priority-short-runner.ts","lib/idle-priority-short-signal.ts",
 "lib/idle-r26-entry-certificate.ts","lib/stable4-idle-research-policy.ts",
 "lib/aster-v3-client.ts","lib/disdex-runner-cumulative-dd.ts",
] as const;
export type IdleR26OperationalCertificate={
 schema:typeof IDLE_R26_OPERATIONAL_SCHEMA;runner:"IDLE_PRIORITY_SHORT";
 policy:"IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL";approvedSha:string;controlPlaneSha:string;
 goalId:string;planSha256:string;sourceFiles:Record<string,string>;verifierSha256:string;ddGuardSha256:string;
 safeguardProfile:{cryptoGross:3;stockGross:4;totalGross:4.25;sharedDailyLossPct:7.5;runnerDdEntryHoldPct:30;
  ddScope:"PERSISTENT_NEW_ENTRY_HOLD";stopAndExitProtection:"EXISTING_POLICY_PRESERVED";marginGuard:"REQUIRED";pendingExposure:"REQUIRED";sharedRiskWriter:"SINGLE"};
 evidence:{candidateCiRunId:string;rootRunId:string;signedVenueGets:3;venueObservedAt:number;preflightSha256:string;
  adoptedResearchSha:"2f18e00f540c49173ab9330e1c69a6e7b32fe1f1"};
 research:{historicalBtCertification:"NOT_CERTIFIED";historicalDataCoverage:"PARTIAL";nativeVenueHistoryCertification:"NOT_CERTIFIED";maxDrawdown30Guaranteed:false};
 issuedAt:number;expiresAt:number;issuerSignatureBase64:string;
};
export type IdleOperationalExpected={runtimeSha:string;planSha256:string;goalId:string};
const hash=/^[a-f0-9]{64}$/,sha=/^[a-f0-9]{40}$/,uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function fail(reason:string):never{throw Error("IDLE_R26_OPERATIONAL_"+reason);}
function canonical(value:unknown):string{
 if(Array.isArray(value))return "["+value.map(canonical).join(",")+"]";
 if(value&&typeof value==="object")return "{"+Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([k,v])=>JSON.stringify(k)+":"+canonical(v)).join(",")+"}";
 const encoded=JSON.stringify(value);if(encoded===undefined)fail("CANONICAL_VALUE_INVALID");return encoded;
}
export function assertIdleR26OperationalCertificate(raw:unknown,expected:IdleOperationalExpected,now=Date.now()):IdleR26OperationalCertificate{
 if(!raw||typeof raw!=="object")fail("INVALID");
 const c=raw as IdleR26OperationalCertificate;
 const fields=["schema","runner","policy","approvedSha","controlPlaneSha","goalId","planSha256","sourceFiles","verifierSha256","ddGuardSha256","safeguardProfile","evidence","research","issuedAt","expiresAt","issuerSignatureBase64"];
 if(Object.keys(c).sort().join()!==fields.sort().join())fail("FIELDS_INVALID");
 if(c.schema!==IDLE_R26_OPERATIONAL_SCHEMA||c.runner!=="IDLE_PRIORITY_SHORT"||c.policy!=="IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL"
  ||!sha.test(expected.runtimeSha)||c.approvedSha!==expected.runtimeSha||!sha.test(c.controlPlaneSha)
  ||!hash.test(expected.planSha256)||c.planSha256!==expected.planSha256||!uuid.test(expected.goalId)||c.goalId!==expected.goalId)fail("IDENTITY_MISMATCH");
 const required={cryptoGross:3,stockGross:4,totalGross:4.25,sharedDailyLossPct:7.5,runnerDdEntryHoldPct:30,
  ddScope:"PERSISTENT_NEW_ENTRY_HOLD",stopAndExitProtection:"EXISTING_POLICY_PRESERVED",marginGuard:"REQUIRED",pendingExposure:"REQUIRED",sharedRiskWriter:"SINGLE"};
 if(canonical(c.safeguardProfile)!==canonical(required))fail("SAFEGUARD_MISMATCH");
 if(canonical(c.research)!==canonical({historicalBtCertification:"NOT_CERTIFIED",historicalDataCoverage:"PARTIAL",
  nativeVenueHistoryCertification:"NOT_CERTIFIED",maxDrawdown30Guaranteed:false}))fail("RESEARCH_CLAIM_INVALID");
 if(!c.sourceFiles||Object.keys(c.sourceFiles).sort().join()!==[...IDLE_R26_OPERATIONAL_SOURCE_FILES].sort().join()
   ||Object.values(c.sourceFiles).some(v=>!hash.test(v))||!hash.test(c.verifierSha256)||!hash.test(c.ddGuardSha256))fail("SOURCE_MANIFEST_INVALID");
 const e=c.evidence;
 if(!e||!/^[0-9]{1,20}$/.test(e.candidateCiRunId)||!/^[0-9]{1,20}$/.test(e.rootRunId)||e.signedVenueGets!==3
  ||e.adoptedResearchSha!=="2f18e00f540c49173ab9330e1c69a6e7b32fe1f1"||!hash.test(e.preflightSha256)
  ||!Number.isSafeInteger(e.venueObservedAt)||!Number.isSafeInteger(c.issuedAt)
  ||e.venueObservedAt>c.issuedAt||c.issuedAt-e.venueObservedAt>300000)fail("EVIDENCE_INVALID");
 if(!Number.isSafeInteger(now)||c.issuedAt<=0||c.issuedAt>now||!Number.isSafeInteger(c.expiresAt)
  ||c.expiresAt<=now||c.expiresAt<=c.issuedAt||c.expiresAt-c.issuedAt>30*86400000)fail("TIME_INVALID");
 if(typeof c.issuerSignatureBase64!=="string")fail("SIGNATURE_INVALID");
 return c;
}
export function operationalCertificatePayload(c:IdleR26OperationalCertificate):string{
 const {issuerSignatureBase64:_signature,...body}=c;return "DISDEX_IDLE_R26_OPERATIONAL_V3\n"+canonical(body);
}
export function verifyIdleR26OperationalSignature(c:IdleR26OperationalCertificate,pem:string,expected:IdleOperationalExpected,now=Date.now()):void{
 assertIdleR26OperationalCertificate(c,expected,now);
 const key=createPublicKey(pem);if(key.asymmetricKeyType!=="ed25519")fail("ISSUER_NOT_ED25519");
 const signature=Buffer.from(c.issuerSignatureBase64,"base64");
 if(signature.length!==64||signature.toString("base64")!==c.issuerSignatureBase64
  ||!verify(null,Buffer.from(operationalCertificatePayload(c)),key,signature))fail("SIGNATURE_INVALID");
}
async function rootBytes(path:string,source=false):Promise<Buffer>{
 const handle=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW);
 try{const s=await handle.stat();if(!s.isFile()||s.uid!==0||(!source&&s.gid!==0)||(s.mode&(source?0o222:0o022))!==0||s.size<=0||s.size>2_000_000)fail("ROOT_FILE_INVALID");
  return await handle.readFile();
 }finally{await handle.close();}
}
export function assertIdleOperationalEnvironment(env:Record<string,string|undefined>=process.env):void{
 if(env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true"||env.DISDEX_STABLE4_DD_RUNNER!=="IDLE"
  ||env.DISDEX_STABLE4_DD_STATE_PATH!=="/var/lib/disdex/shared/stable4-live/dd-ledger.json")fail("DD_RUNTIME_CONNECTION_REQUIRED");
}
export async function assertRootOwnedIdleR26OperationalCertificate(path:string,expected:IdleOperationalExpected,releaseRoot:string):Promise<void>{
 if(process.platform!=="linux")fail("LINUX_ONLY");
 assertIdleOperationalEnvironment();
 if(!sha.test(expected.runtimeSha)||releaseRoot!=="/home/deploy/disdex-trading/releases/"+expected.runtimeSha)fail("RELEASE_ROOT_INVALID");
 const required="/etc/disdex/runner-order-enable/IDLE_PRIORITY_SHORT/"+expected.runtimeSha+".r26-operational.json";
 if(path!==required)fail("CERT_PATH_INVALID");
 const c=assertIdleR26OperationalCertificate(JSON.parse((await rootBytes(path)).toString()),expected);
 verifyIdleR26OperationalSignature(c,(await rootBytes(IDLE_R26_OPERATIONAL_PUBLIC_KEY)).toString(),expected);
 for(const file of IDLE_R26_OPERATIONAL_SOURCE_FILES){
  const actual=createHash("sha256").update(await rootBytes(releaseRoot+"/"+file,true)).digest("hex");
  if(actual!==c.sourceFiles[file])fail("SOURCE_BYTES_MISMATCH:"+file);
 }
 const module="/var/lib/disdex/runner-order-enable/IDLE_PRIORITY_SHORT/"+expected.runtimeSha+"/idle-r26-operational-certificate.ts";
 if(createHash("sha256").update(await rootBytes(module,true)).digest("hex")!==c.verifierSha256)fail("VERIFIER_BYTES_MISMATCH");
 const guard=module.replace("idle-r26-operational-certificate.ts","stable4-live-preorder-dd.ts");
 if(createHash("sha256").update(await rootBytes(guard,true)).digest("hex")!==c.ddGuardSha256)fail("DD_GUARD_BYTES_MISMATCH");
}
