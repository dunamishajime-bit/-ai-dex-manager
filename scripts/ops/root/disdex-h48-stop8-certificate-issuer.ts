/**
 * Source candidate for protected certificate-only issuance.
 * Intentionally blocked until a reviewed native-runtime/issuer pin exists.
 * No workflow dispatch, service restart, GLOBAL HOLD or permit changes.
 * Protected workflow must independently stage official HP redemption response.
 */
import {immutable} from "../../../lib/hype-h48-stop8-protected-input";
import {createHash} from "node:crypto";
import {isExactH48Stop8ApprovalIdentity} from "../../../lib/deploy-approval-token";
import {validateH48CertificatePlan,prepareH48Stop8Certificate,type RedeemedH48Approval} from "../../../lib/hype-h48-stop8-certificate-preparation";
import {checkH48Stop8RootLayout,h48Stop8IssuerInputPaths} from "../../../lib/hype-h48-stop8-root-layout";
import {readH48Stop8OwnerPublicKey} from "../../../lib/hype-h48-stop8-owner-key";
import {installH48CertificateOnly} from "../../../lib/hype-h48-stop8-certificate-installation";
type Review={sourceSha:string;planSha256:string;releaseFiles:Readonly<Record<string,string>>;nativeEntrypoint:string};
const REVIEWS:readonly Review[]=Object.freeze([]); // never populated from caller arguments
const fail=(why:string):never=>{throw Error("H48_ROOT_CERT_ISSUER:"+why)};
async function main(){
 if(process.platform!=="linux"||process.getuid?.()!==0)fail("ROOT_LINUX_REQUIRED");
 const [mode,sourceSha,runId]=process.argv.slice(2);
 if(process.argv.length!==5||!["--preflight-readonly","--issue-certificate-only"].includes(mode)||
   !/^[a-f0-9]{40}$/.test(sourceSha)||!/^\d{1,20}$/.test(runId))fail("EXACT_ARGUMENTS_REQUIRED");
 const review=REVIEWS.find(x=>x.sourceSha===sourceSha);
 if(!review)throw Error("H48_ROOT_CERT_ISSUER:NATIVE_RUNTIME_AND_ISSUER_NOT_REVIEWED");
 // Reviewed pins MUST be set only by a reviewed source commit after live
 // entrypoint, release provenance, active service and workflow are attested.
 await checkH48Stop8RootLayout();
 const paths=h48Stop8IssuerInputPaths(sourceSha,runId);
 const planBytes=await immutable(paths.plan,16384);
 const {planSha256}=validateH48CertificatePlan(planBytes,sourceSha);
 if(review.planSha256!==planSha256||!isExactH48Stop8ApprovalIdentity({targetSha:sourceSha,planSha256,actor:"dunamishajime-bit"}))fail("UNREGISTERED_PLAN");
 if(!Object.hasOwn(review.releaseFiles,review.nativeEntrypoint))fail("NATIVE_SOURCE_PIN_MISSING");
 for(const [name,digest] of Object.entries(review.releaseFiles)){
   if(!/^[a-zA-Z0-9_./-]+$/.test(name)||name.startsWith("/")||name.split("/").includes("..")||!/^[a-f0-9]{64}$/.test(digest))fail("RELEASE_PIN_INVALID");
   const bytes=await immutable(paths.reviewedRelease+"/"+name,8*1024*1024);
   if(createHash("sha256").update(bytes).digest("hex")!==digest)fail("RELEASE_FILE_DIGEST_MISMATCH");
 }
 const input={sourceSha,planBytes,runId,
  approval:JSON.parse((await immutable(paths.approval,65536)).toString("utf8")) as RedeemedH48Approval,
  ownerSignedToken:(await immutable(paths.ownerToken,16384)).toString("ascii").trim(),
  trustedOwnerPublicPem:await readH48Stop8OwnerPublicKey(),now:Date.now()};
 const out=prepareH48Stop8Certificate(input);
 if(mode==="--preflight-readonly"){
  console.log(JSON.stringify({status:"CERTIFICATE_BYTES_VALID_NOT_ISSUED",sourceSha,planSha256,certificateSha256:out.certificateSha256,ordersEnabled:false,orderAuthority:false}));return;
 }
 // The protected workflow + runtime attestation connection is NOT installed.
 // Refuse real issuance even if a future source edit populates review pins.
 fail("PROTECTED_WORKFLOW_AND_ACTIVE_RUNTIME_ATTESTATION_NOT_CONNECTED");
 // Intended final integration uses installH48CertificateOnly(input, h48Stop8ArtifactPaths(sourceSha))
 // only after active HYPE source/runtime and fresh HP response are independently attested.
}
void installH48CertificateOnly; // implementation is tested separately, not activated
main().catch(e=>{console.error(JSON.stringify({status:"FAIL_CLOSED",reason:e instanceof Error?e.message:String(e),ordersEnabled:false,orderAuthority:false}));process.exitCode=2});
