import {constants} from "node:fs";
import {open,lstat,realpath,mkdir,link,unlink} from "node:fs/promises";
import {createHash,generateKeyPairSync,createPublicKey,randomUUID} from "node:crypto";
import {pathToFileURL} from "node:url";

const RUNTIME_SHA="faa64802b343fb8815f99293f9b4084c12cc9233";
const MANIFEST_SHA256="31196a0809a9f67a1261dae4d2dc8a0809ab7078e672a75a7c364de02ec46f65";
const ASTER_CAPACITY_RUNTIME_SHA="6d3fbf99077bddbf7b427c148140cde431217889";
const ASTER_CAPACITY_MANIFEST_SHA256="52e09eb9cae395bc93ade3ecae24ddd6c5b55fdcd5c25fd179a3881304e1584d";
const GUARD_RUNTIME_SHA="b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba";
const GUARD_MANIFEST_SHA256="c45ea5a870e0cefdf925f4c549d72ba96520bc500e079e5963e2638da649eb55";
const RENDER_GAP_RUNTIME_SHA="4a5718805a0935c9d86d36cddf7010e4a760ca5d";
const RENDER_GAP_MANIFEST_SHA256="2bfc0d3ee33cf253e5f9bc1be7e0293e2fc9935a2e38f90b19f239f6722845f5";
const RENDER_OWNER_RUNTIME_SHA="71ad3dfd14a2746b40bac01113ece132a98e5874";
const RENDER_OWNER_MANIFEST_SHA256="b2d9a7cbffc22a33cf14d14c37c57e3540196c04905e24ab0502e022d6006d2b";
const HOLD_RECOVERY_RUNTIME_SHA="3ecb65175ea8546636e251532989ddb3be402a26";
const HOLD_RECOVERY_MANIFEST_SHA256="7fef9919a6c256d77c5d7b1c134ba23bde22bdbc8c92b99449482a2f5ae64251";
const MANIFESTS=new Map([[RUNTIME_SHA,MANIFEST_SHA256],[ASTER_CAPACITY_RUNTIME_SHA,ASTER_CAPACITY_MANIFEST_SHA256],
 [GUARD_RUNTIME_SHA,GUARD_MANIFEST_SHA256],
 ["8496943e5a50c091c98b01f41e61b2517ecb8fd0","95b942bca6086b589fce2132cdb1017488eb64632b3bbd328e0d7567a91490d9"],
 ["ff2922f0fbd7857d861817bf24796e3a594e18cc","5d50c52ca2cf1490990dbf642fb2a1c964209599ada28153adb732f4c6e0825c"],
 ["4fa769754519646b147582cd3b9e35b30f4d6dfe","00e8804e689371465bc02b134683dc332e877c9908b69d267bed60f9a2ca2170"],
 [RENDER_GAP_RUNTIME_SHA,RENDER_GAP_MANIFEST_SHA256],
 [RENDER_OWNER_RUNTIME_SHA,RENDER_OWNER_MANIFEST_SHA256],
 [HOLD_RECOVERY_RUNTIME_SHA,HOLD_RECOVERY_MANIFEST_SHA256]]);
const READINESS_SHA256="27b7f882cfeed40fa5b5c23a2987099a7641b7b470d63fcd70fa0110b9ce09cc";
const SUPPLEMENT=Object.freeze({
  "config/idlePriorityShortPolicy.ts": "6e08ee22503bc44da771cad89320f9d53ac75682881a5efd6eeaf6286e7d7aa8",
  "lib/idle-priority-short-signal.ts": "dbd1dd40aaed0620dc071b39d9535280950ee71624769c5493d4bf35eab4aae7",
  "lib/stable4-idle-research-policy.ts": "9ced88b6e3f29a2f56d1534380c1633ba7adc7ae052706857f1e3149b67d2604"
});
const REQUIRED=Object.freeze([
 "config/idlePriorityShortPolicy.ts","config/idlePriorityShortRuntime.ts",
 "lib/idle-priority-short-runner.ts","lib/idle-priority-short-signal.ts",
 "lib/idle-r26-entry-certificate.ts","lib/stable4-idle-research-policy.ts",
 "lib/aster-v3-client.ts","lib/disdex-runner-cumulative-dd.ts",
 "lib/idle-r26-operational-certificate.ts","lib/idle-r26-operational-issuer.ts",
 "lib/stable4-live-preorder-dd.ts","scripts/disdex-idle-r26-operational-issue.ts",
]);
const digest=(raw)=>createHash("sha256").update(raw).digest("hex");

export async function verifyIdleSourceManifest(manifestBytes, readSource, runtimeSha=RUNTIME_SHA){
 if(digest(manifestBytes)!==MANIFESTS.get(runtimeSha))throw Error("ROOT_ISSUER_SOURCE_MANIFEST_UNTRUSTED");
 const manifest=JSON.parse(manifestBytes.toString("utf8")).sourceSha256;
 const additional=[];
 if(["4fa769754519646b147582cd3b9e35b30f4d6dfe",RENDER_OWNER_RUNTIME_SHA,HOLD_RECOVERY_RUNTIME_SHA].includes(runtimeSha))
  additional.push("lib/idle-q102-peer-ownership.ts","scripts/disdex-idle-q102-peer-readonly-audit.ts");
 if([RENDER_GAP_RUNTIME_SHA,RENDER_OWNER_RUNTIME_SHA,HOLD_RECOVERY_RUNTIME_SHA].includes(runtimeSha))additional.push("lib/render-independent-six-hour-journal.ts");
 const digests={};
 for(const path of [...REQUIRED,...additional]){
  const expected=manifest[path]??SUPPLEMENT[path];
  const raw=await readSource(path);
  const installedDigest=digest(raw);
  // The audited release manifest records LF-normalized source digests.
  // The runtime certificate itself must bind the exact installed bytes.
  const lf=Buffer.from(raw.toString("latin1").replace(/\r\n/g,"\n"),"latin1");
  if(typeof expected!=="string"||(installedDigest!==expected&&digest(lf)!==expected))
   throw Error("ROOT_ISSUER_SOURCE_MANIFEST_MISMATCH:"+path);
  digests[path]=installedDigest;
 }
 return digests;
}
const CERT_ROOT="/etc/disdex/runner-order-enable/IDLE_PRIORITY_SHORT";
const SECRET="/etc/disdex/attestation/idle-r26-operational-issuer-ed25519.private.pem";
async function exists(path){try{await lstat(path);return true;}catch(e){if(e?.code==="ENOENT")return false;throw e;}}
async function rootBytes(path,source=false){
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
async function rootDirectory(path){
 if(!await exists(path))await mkdir(path,{mode:0o755});
 const s=await lstat(path);
 if(!s.isDirectory()||s.isSymbolicLink()||s.uid!==0||s.gid!==0||(s.mode&0o022)!==0)throw Error("ROOT_ISSUER_DIRECTORY_UNSAFE");
}
async function install(path,raw,mode){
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
 if(!MANIFESTS.has(input.runtimeSha)||!/^[a-f0-9]{64}$/.test(input.planSha256))throw Error("ROOT_ISSUER_INPUT_INVALID");
 const release="/home/deploy/disdex-trading/releases/"+input.runtimeSha;
 if(await realpath(process.cwd())!==release)throw Error("ROOT_ISSUER_CWD_MISMATCH");
 const rows=await approvalStore(),matches=rows.filter(r=>r?.id===input.goalId);
 if(matches.length!==1)throw Error("ROOT_ISSUER_GOAL_NOT_UNIQUE");
 const goal=matches[0],claim=goal?.goalActiveClaim;
 if(!goal||goal.status!=="DISPATCHED"||goal.operation!=="STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
  ||goal.scope!=="STABLE4_SCOPED_RUNNERS"||goal.ordersEnabled!==true||goal.goal?.ordersEnabled!==true
  ||!claim||claim.runId!==input.rootRunId||claim.ordersEnabled!==true||!/^[a-f0-9]{40}$/.test(claim.candidateSha)
  ||!/^[0-9]{1,20}$/.test(claim.ciRunId))throw Error("ROOT_ISSUER_APPROVED_ACTIVE_GOAL_REQUIRED");
 const readSource=(relative)=>rootBytes(release+"/"+relative,true);
 const digests=await verifyIdleSourceManifest(await readSource("docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"),readSource,input.runtimeSha);
 const readinessRaw=await readSource("docs/production/current-implementation-readiness.json");
 if(digest(readinessRaw)!==READINESS_SHA256)throw Error("ROOT_ISSUER_IMPLEMENTATION_PROOF_UNTRUSTED");
 const readiness=JSON.parse(readinessRaw.toString("utf8"));
 if(readiness.schema!=="disdex-current-implementation-readiness/v1"||readiness.implementationStatus!=="READY"
  ||readiness.target!=="DD1296_FINAL_ALLIN_10BPS"||!Array.isArray(readiness.blockers)
  ||readiness.blockers.some(b=>b!=="OPERATOR_LIVE_ACTIVATION_REQUIRED"))throw Error("ROOT_ISSUER_IMPLEMENTATION_NOT_READY");
 // Import the same immutable certificate and signer used by this runtime,
 // only after their content and all required sources have been verified.
 const certModule=await import(pathToFileURL(release+"/lib/idle-r26-operational-certificate.ts").href);
 const {IDLE_R26_OPERATIONAL_SOURCE_FILES,IDLE_R26_OPERATIONAL_PUBLIC_KEY,verifyIdleR26OperationalSignature}=certModule.default??certModule;
 const issuerModule=await import(pathToFileURL(release+"/lib/idle-r26-operational-issuer.ts").href);
 const {issueIdleR26OperationalCertificate}=issuerModule.default??issuerModule;
 if(!Array.isArray(IDLE_R26_OPERATIONAL_SOURCE_FILES)||IDLE_R26_OPERATIONAL_SOURCE_FILES.length!==8
  ||new Set(IDLE_R26_OPERATIONAL_SOURCE_FILES).size!==8||IDLE_R26_OPERATIONAL_SOURCE_FILES.some(path=>!REQUIRED.slice(0,8).includes(path))
  ||typeof verifyIdleR26OperationalSignature!=="function"||typeof issueIdleR26OperationalCertificate!=="function")
   throw Error("ROOT_ISSUER_IMPORTED_CONTRACT_MISMATCH");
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
 const issueInput={...input,controlPlaneSha:claim.candidateSha,candidateCiRunId:claim.ciRunId,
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
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)main().catch(error=>{
 const reason=error instanceof Error?error.message:"";
 // Only fixed machine codes may leave Root; no raw error, home path or payload.
 const code=/^(?:ROOT_ISSUER_[A-Z_0-9]+|IDLE_OPERATIONAL_[A-Z_0-9]+|IDLE_R26_OPERATIONAL_[A-Z_0-9]+)$/.test(reason)?reason:"IDLE_R26_OPERATIONAL_ISSUANCE_FAILED_CLOSED";
 console.error(code);
 process.exitCode=1;
});
