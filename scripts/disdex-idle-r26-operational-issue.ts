import {constants} from "node:fs";
import {open,lstat,realpath,mkdir,link,unlink} from "node:fs/promises";
import {createHash,generateKeyPairSync,createPublicKey,randomUUID} from "node:crypto";
import {IDLE_R26_OPERATIONAL_SOURCE_FILES,IDLE_R26_OPERATIONAL_PUBLIC_KEY,verifyIdleR26OperationalSignature} from "../lib/idle-r26-operational-certificate";
import {issueIdleR26OperationalCertificate,type IdleOperationalIssueInput} from "../lib/idle-r26-operational-issuer";
const CERT_ROOT="/etc/disdex/runner-order-enable/IDLE_PRIORITY_SHORT";
const SECRET="/etc/disdex/attestation/idle-r26-operational-issuer-ed25519.private.pem";
async function exists(path:string){try{await lstat(path);return true;}catch(e){if((e as any)?.code==="ENOENT")return false;throw e;}}
async function rootBytes(path:string,source=false){
 const f=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW);
 try{const s=await f.stat();if(!s.isFile()||s.uid!==0||(!source&&s.gid!==0)||(s.mode&(source?0o222:0o022))!==0||s.size>4000000)throw Error("ROOT_ISSUER_FILE_UNSAFE");
  return await f.readFile();
 }finally{await f.close();}
}
async function approvalStore(){
 const file=await open("/home/deploy/disdex-ui/shared/data/deploy-approvals.json",constants.O_RDONLY|constants.O_NOFOLLOW);
 try{
  const st=await file.stat();
  if(!st.isFile()||![0,1000].includes(st.uid)||(st.mode&0o022)!==0||st.size>4000000)throw Error("ROOT_ISSUER_APPROVAL_STORE_UNTRUSTED");
  const rows=JSON.parse(await file.readFile("utf8"));
  if(!Array.isArray(rows)||rows.length>10000)throw Error("ROOT_ISSUER_APPROVAL_STORE_INVALID");
  return rows;
 }finally{await file.close();}
}
async function rootDirectory(path:string){
 if(!await exists(path))await mkdir(path,{mode:0o755});
 const s=await lstat(path);
 if(!s.isDirectory()||s.isSymbolicLink()||s.uid!==0||s.gid!==0||(s.mode&0o022)!==0)throw Error("ROOT_ISSUER_DIRECTORY_UNSAFE");
}
async function install(path:string,raw:Buffer,mode:number){
 const temporary=path+"."+randomUUID()+".tmp";
 const f=await open(temporary,constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL|constants.O_NOFOLLOW,mode);
 try{await f.chown(0,0);await f.chmod(mode);await f.writeFile(raw);await f.sync();}
 finally{await f.close();}
 try{await link(temporary,path);}
 finally{await unlink(temporary);}
 const dir=await open(path.slice(0,path.lastIndexOf("/")),"r");try{await dir.sync();}finally{await dir.close();}
}
async function main(){
 if(process.platform!=="linux"||process.getuid?.()!==0)throw Error("ROOT_ISSUER_REQUIRED");
 let text="";for await(const chunk of process.stdin){text+=chunk;if(text.length>100000)throw Error("ROOT_ISSUER_INPUT_TOO_LARGE");}
 const input=JSON.parse(text);
 if(!/^[a-f0-9]{40}$/.test(input.runtimeSha)||!/^[a-f0-9]{64}$/.test(input.planSha256))throw Error("ROOT_ISSUER_INPUT_INVALID");
 const release="/home/deploy/disdex-trading/releases/"+input.runtimeSha;
 if(await realpath(process.cwd())!==release)throw Error("ROOT_ISSUER_CWD_MISMATCH");
 const rows=await approvalStore(),matches=rows.filter(r=>r?.id===input.goalId);
 if(matches.length!==1)throw Error("ROOT_ISSUER_GOAL_NOT_UNIQUE");
 const goal=matches[0],claim=goal?.goalActiveClaim;
 if(!goal||goal.status!=="DISPATCHED"||goal.operation!=="STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
  ||goal.scope!=="STABLE4_SCOPED_RUNNERS"||goal.ordersEnabled!==true||goal.goal?.ordersEnabled!==true
  ||!claim||claim.runId!==input.rootRunId||claim.ordersEnabled!==true||!/^[a-f0-9]{40}$/.test(claim.candidateSha)
  ||!/^[0-9]{1,20}$/.test(claim.ciRunId))throw Error("ROOT_ISSUER_APPROVED_ACTIVE_GOAL_REQUIRED");
 const manifest=JSON.parse((await rootBytes(release+"/docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json",true)).toString());
 const files=[...IDLE_R26_OPERATIONAL_SOURCE_FILES,"lib/idle-r26-operational-certificate.ts","lib/idle-r26-operational-issuer.ts","lib/stable4-live-preorder-dd.ts","scripts/disdex-idle-r26-operational-issue.ts"];
 const digests:Record<string,string>={};
 for(const path of files){
  const bytes=await rootBytes(release+"/"+path,true);
  digests[path]=createHash("sha256").update(bytes).digest("hex");
  if(digests[path]!==manifest.sourceSha256?.[path])throw Error("ROOT_ISSUER_SOURCE_MANIFEST_MISMATCH");
 }
 // No key/certificate write precedes the live goal and exact immutable source checks.
 await rootDirectory("/etc/disdex");await rootDirectory("/etc/disdex/attestation");
 if(!await exists(SECRET)){
  if(await exists(IDLE_R26_OPERATIONAL_PUBLIC_KEY))throw Error("ROOT_ISSUER_KEY_PAIR_INCOMPLETE");
  const keys=generateKeyPairSync("ed25519");
  await install(SECRET,Buffer.from(keys.privateKey.export({format:"pem",type:"pkcs8"})),0o600);
 }
 const privatePem=(await rootBytes(SECRET)).toString();
 const publicPem=createPublicKey(privatePem).export({format:"pem",type:"spki"}).toString();
 if(!await exists(IDLE_R26_OPERATIONAL_PUBLIC_KEY))await install(IDLE_R26_OPERATIONAL_PUBLIC_KEY,Buffer.from(publicPem),0o444);
 if((await rootBytes(IDLE_R26_OPERATIONAL_PUBLIC_KEY)).toString()!==publicPem)throw Error("ROOT_ISSUER_KEY_PAIR_MISMATCH");
 const issueInput:IdleOperationalIssueInput={...input,controlPlaneSha:claim.candidateSha,candidateCiRunId:claim.ciRunId,
  sourceFiles:Object.fromEntries(IDLE_R26_OPERATIONAL_SOURCE_FILES.map(p=>[p,digests[p]])),
  verifierSha256:digests["lib/idle-r26-operational-certificate.ts"],ddGuardSha256:digests["lib/stable4-live-preorder-dd.ts"],now:Date.now()};
 const certificate=issueIdleR26OperationalCertificate(issueInput,privatePem,publicPem);
 await rootDirectory("/etc/disdex/runner-order-enable");await rootDirectory(CERT_ROOT);
 const certPath=CERT_ROOT+"/"+input.runtimeSha+".r26-operational.json";
 const expected={runtimeSha:input.runtimeSha,planSha256:input.planSha256,goalId:input.goalId};
 if(await exists(certPath)){
  const old=JSON.parse((await rootBytes(certPath)).toString());
  verifyIdleR26OperationalSignature(old,publicPem,expected);
  if(old.verifierSha256!==certificate.verifierSha256||old.ddGuardSha256!==certificate.ddGuardSha256)throw Error("ROOT_ISSUER_EXISTING_SOURCE_MISMATCH");
 }else await install(certPath,Buffer.from(JSON.stringify(certificate)+"\n"),0o444);
 const operatorPath=CERT_ROOT+"/"+input.runtimeSha+".operator-activation.json";
 const readiness=JSON.parse((await rootBytes(release+"/docs/production/current-implementation-readiness.json",true)).toString());
 if(readiness.schema!=="disdex-current-implementation-readiness/v1"||readiness.implementationStatus!=="READY"
  ||readiness.target!=="DD1296_FINAL_ALLIN_10BPS"||!Array.isArray(readiness.blockers)
  ||readiness.blockers.some((b:unknown)=>b!=="OPERATOR_LIVE_ACTIVATION_REQUIRED"))throw Error("ROOT_ISSUER_IMPLEMENTATION_NOT_READY");
 const operator={schema:"disdex-live-operator-activation/v1",approvedSha:input.runtimeSha,target:readiness.target,ordersEnabled:true,
  operatorAcknowledgement:"I_ACK_REAL_MONEY_LIVE_ACTIVATION",approvedRunners:["IDLE_PRIORITY_SHORT"],
  approvedAt:new Date().toISOString(),activationClass:"FULL_LIVE",goalId:input.goalId,planSha256:input.planSha256,
  formalCertification:false,venueLifecycleCertified:false,basis:"ROOT_SIGNED_R26_OPERATIONAL_V3_NOT_HISTORICAL_BT"};
 if(await exists(operatorPath)){
  const old=JSON.parse((await rootBytes(operatorPath)).toString());
  if(old.approvedSha!==input.runtimeSha||old.goalId!==input.goalId||old.planSha256!==input.planSha256||old.basis!==operator.basis)
   throw Error("ROOT_ISSUER_EXISTING_OPERATOR_MISMATCH");
 }else await install(operatorPath,Buffer.from(JSON.stringify(operator)+"\n"),0o444);
 console.log(JSON.stringify({status:"IDLE_R26_OPERATIONAL_CERTIFICATE_AND_OPERATOR_INSTALLED_NOT_ENTRY_PERMISSION",runtimeSha:input.runtimeSha,goalId:input.goalId,orderAuthority:false,historicalBtCertification:"NOT_CERTIFIED"}));
}
if(require.main===module)main().catch(()=>{console.error("IDLE_R26_OPERATIONAL_ISSUANCE_FAILED_CLOSED");process.exitCode=1;});
