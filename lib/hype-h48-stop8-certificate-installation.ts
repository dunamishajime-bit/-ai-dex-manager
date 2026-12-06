/**
 * Certificate-only publication kernel. No venue API, service, permit, or HOLD changes.
 * Caller must separately authenticate the HP record and root release. Tests use
 * isolated temporary paths only. Never expose this function as a general API.
 */
import {constants} from "node:fs";
import {open,lstat,link,unlink,mkdir,rmdir} from "node:fs/promises";
import {dirname,resolve} from "node:path";
import {randomUUID} from "node:crypto";
import {prepareH48Stop8Certificate} from "./hype-h48-stop8-certificate-preparation";
import {assertH48CertificateMatchesPlan} from "./hype-h48-stop8-certificate-plan";
import {attestH48Stop8RootBundle,attestH48Stop8IssuanceReceipt} from "./hype-h48-stop8-root-authority";
type Inputs=Parameters<typeof prepareH48Stop8Certificate>[0];
type Paths={plan:string;certificate:string;receipt:string;permit:string;lock:string};
type PublishedFile={path:string;dev:number;ino:number;bytes:Uint8Array};
const fail=(why:string):never=>{throw Error("H48_CERT_INSTALL:"+why)};
async function exists(path:string){
 try{await lstat(path);return true}catch(e){if((e as NodeJS.ErrnoException).code==="ENOENT")return false;throw e}
}
async function readExact(path:string,expected:Uint8Array){
 const s=await lstat(path);
 if(!s.isFile()||s.isSymbolicLink()||s.nlink!==1||(s.mode&0o222)!==0&&process.platform!=="win32")fail("IMMUTABLE_READBACK");
 const f=await open(path,constants.O_RDONLY|(constants.O_NOFOLLOW??0));
 try{const a=await f.stat();const b=await f.readFile();const c=await f.stat();
   if(a.dev!==s.dev||a.ino!==s.ino||a.size!==c.size||a.mtimeMs!==c.mtimeMs||!b.equals(Buffer.from(expected)))fail("EXACT_READBACK");
   return b;
 }finally{await f.close()}
}
async function syncDir(path:string){
 if(process.platform==="win32")return; // test-only platform; production is Linux
 const f=await open(path,constants.O_RDONLY|constants.O_DIRECTORY);
 try{await f.sync()}finally{await f.close()}
}
/** Never overwrites. Hard link commits an already fsynced immutable file;
 * receipt is the final commit marker. Partial installation remains blocked. */
async function publish(path:string,bytes:Uint8Array,published:PublishedFile[]){
 const tmp=path+".candidate-"+randomUUID();let created=false;
 try{
   const f=await open(tmp,constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL,0o600);created=true;
   const identity=await (async()=>{
     try{await f.writeFile(bytes);await f.chmod(0o444);await f.sync();return await f.stat()}
     finally{await f.close()}
   })();
   await link(tmp,path);
   published.push({path,dev:identity.dev,ino:identity.ino,bytes});
   await unlink(tmp);created=false;await syncDir(dirname(path));
   return await readExact(path,bytes);
 }finally{if(created)await unlink(tmp)}
}

async function rollbackPublication(published:PublishedFile[]){
 for(const file of published.reverse()){
   const info=await lstat(file.path);
   if(!info.isFile()||info.dev!==file.dev||info.ino!==file.ino)fail("ROLLBACK_ARTIFACT_IDENTITY_CHANGED");
   await readExact(file.path,file.bytes);
   await unlink(file.path);
   await syncDir(dirname(file.path));
 }
}
export async function installH48CertificateOnly(input:Inputs,paths:Paths){
 if(new Set(Object.values(paths).map(p=>resolve(p))).size!==5)fail("PATH_COLLISION");
 // Validate before touching disk. Recheck inside exclusive issuance lock.
 const out=prepareH48Stop8Certificate(input);
 await mkdir(paths.lock,{mode:0o700});
 const published:PublishedFile[]=[];
 try{
   for(const path of [paths.plan,paths.certificate,paths.receipt,paths.permit]){
     if(await exists(path))fail("EXISTING_ARTIFACT_REQUIRES_MANUAL_READBACK");
   }
   const plan=await publish(paths.plan,input.planBytes,published);
   const cert=await publish(paths.certificate,out.certificateBytes,published);
   const attested=attestH48Stop8RootBundle({bundle:JSON.parse(cert.toString("utf8")),rootCertificateBytes:cert,
     trustedOwnerEd25519PublicPem:input.trustedOwnerPublicPem,sourceSha:input.sourceSha,planSha256:out.planSha256,now:input.now});
   assertH48CertificateMatchesPlan({planBytes:plan,sourceSha:input.sourceSha,planSha256:out.planSha256,certificate:attested.bundle});
   if(await exists(paths.permit))fail("UNEXPECTED_PERMIT_BEFORE_RECEIPT");
   const receipt=await publish(paths.receipt,out.receiptBytes,published);
   attestH48Stop8IssuanceReceipt({receipt:JSON.parse(receipt.toString("utf8")),rawBytes:receipt,certificateSha256:attested.certificateSha256,
     approvedSha:input.sourceSha,planSha256:out.planSha256,approvalId:input.approval.id,issuedAt:attested.bundle.issuedAt});
   if(await exists(paths.permit))fail("UNEXPECTED_PERMIT_AFTER_RECEIPT");
   return {status:"CERTIFICATE_FILES_READBACK_VALID_NO_ORDER_GRANT" as const,sourceSha:input.sourceSha,planSha256:out.planSha256,
     certificateSha256:attested.certificateSha256,orderAuthority:false as const,ordersEnabled:false as const,orderPermitIssued:false as const,
     ordersSent:0,cancelsSent:0,positionChangesSent:0};
 }catch(error){
   if(published.some(file=>file.path===paths.receipt)&&await exists(paths.permit))
     fail("PUBLISHED_CERTIFICATE_AND_PERMIT_REQUIRE_AUDIT");
   await rollbackPublication(published);
   throw error;
 }finally{await rmdir(paths.lock)}
}
