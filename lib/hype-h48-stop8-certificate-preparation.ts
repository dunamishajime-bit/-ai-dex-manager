/** Offline-only preparation of the H48 STOP8 certificate and receipt.
 * No file writes, signing, HP redemption, deployment, order permit or venue API.
 * A protected Root issuer must independently load the immutable release plan,
 * trusted Owner public key, and exact HP-redeemed record before installation.
 */
import {attestH48Stop8RootBundle,attestH48Stop8IssuanceReceipt,
  type H48Stop8RootBundle} from "./hype-h48-stop8-root-authority";

const OP="HYPE_STABLE4_H48_STOP8_LIVE";
const POLICY="H48_R4_RESIDENT_STOP8";
const SCOPE="HYPE_TREND_LONG";
const TARGET="professional-dismanager.net";
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const fail=(s:string):never=>{throw Error("H48_CERT_PREPARE:"+s)};
const time=(n:unknown):n is number=>typeof n==="number"&&Number.isSafeInteger(n)&&n>0;
function sorted(v:unknown):unknown {
 return Array.isArray(v)?v.map(sorted):v&&typeof v==="object"?
 Object.fromEntries(Object.entries(v as Record<string,unknown>).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>[k,sorted(x)])):v;
}
const canonical=(v:unknown)=>JSON.stringify(sorted(v));
export {validateH48CertificatePlan,type H48CertificatePlan} from "./hype-h48-stop8-certificate-plan";
import {validateH48CertificatePlan,assertH48CertificateMatchesPlan} from "./hype-h48-stop8-certificate-plan";
export type RedeemedH48Approval={id:string;operation:string;scope:string;targetSha:string;planSha256:string;
 requestActor:string;ordersEnabled:boolean;status:string;redeemedByRunId:string;createdAt:number;approvedAt:number;
 redeemedAt:number;requestExpiresAt:number};
export function prepareH48Stop8Certificate(input:{
 sourceSha:string;planBytes:Uint8Array;approval:RedeemedH48Approval;runId:string;
 ownerSignedToken:string;trustedOwnerPublicPem:Uint8Array;now:number;
}){
 const {sourceSha,approval:a,runId,now}=input;
 const {plan,planSha256}=validateH48CertificatePlan(input.planBytes,sourceSha);
 if(!time(now)||!a||!UUID.test(a.id)||!/^\d{1,20}$/.test(runId)
   ||a.operation!==OP||a.scope!==SCOPE||a.targetSha!==sourceSha||a.planSha256!==planSha256
   ||a.requestActor!=="dunamishajime-bit"||a.ordersEnabled!==true||a.status!=="REDEEMED"||a.redeemedByRunId!==runId
   ||![a.createdAt,a.approvedAt,a.redeemedAt,a.requestExpiresAt].every(time)
   ||a.createdAt>a.approvedAt||a.approvedAt>a.redeemedAt||a.approvedAt>a.requestExpiresAt
   ||a.redeemedAt>now||now-a.redeemedAt>300000)fail("EXACT_REDEEMED_OWNER_APPROVAL_REQUIRED");
 // Owner signature is checked by the existing runtime verifier below.
 // Reject expired tokens at issuance, even though later certificate readback
 // intentionally checks the token against its historical issuance instant.
 if(typeof input.ownerSignedToken!=="string"||input.ownerSignedToken.length>16384)fail("TOKEN_INVALID");
 let payload:Record<string,unknown>;
 try{payload=JSON.parse(Buffer.from(input.ownerSignedToken,"base64").toString("utf8")).payload}catch{fail("TOKEN_INVALID")}
 if(!payload!||!time(payload.issuedAt)||!time(payload.expiresAt)||payload.expiresAt<=payload.issuedAt
   ||payload.issuedAt*1000>now||payload.expiresAt*1000<=now)fail("TOKEN_NOT_FRESH");
 const bundle:H48Stop8RootBundle={schema:"disdex-h48-stop8-root-owner-bundle/v1",approvedSha:sourceSha,planSha256,
 deploymentTarget:TARGET,scope:SCOPE,operation:OP,policy:POLICY,residentStopRequired:true,residentTakeProfitRequired:false,
 stopTriggerPct:8,stopOrderType:"STOP_MARKET",stopReduceOnly:true,gross:plan.gross,approvalId:a.id,
 ownerSignedToken:input.ownerSignedToken,issuedAt:now,expiresAt:now+plan.certificateTtlMs,
 maxEntryNotionalUsd:plan.maxEntryNotionalUsd,maxSlippageBps:plan.maxSlippageBps};
 assertH48CertificateMatchesPlan({planBytes:input.planBytes,sourceSha,planSha256,certificate:bundle});
 const certificateBytes=Buffer.from(canonical(bundle)+"\n");
 const attested=attestH48Stop8RootBundle({bundle,rootCertificateBytes:certificateBytes,
 trustedOwnerEd25519PublicPem:input.trustedOwnerPublicPem,sourceSha,planSha256,now});
 const receipt={schema:"disdex-h48-stop8-issuance-receipt/v1",approvedSha:sourceSha,planSha256,
 certificateSha256:attested.certificateSha256,approvalId:a.id,runId,policy:POLICY,issuedAt:now,
 ordersEnabled:false,orderPermitIssued:false};
 const receiptBytes=Buffer.from(canonical(receipt)+"\n");
 attestH48Stop8IssuanceReceipt({receipt,rawBytes:receiptBytes,certificateSha256:attested.certificateSha256,
 approvedSha:sourceSha,planSha256,approvalId:a.id,issuedAt:now});
 return {status:"OFFLINE_CERTIFICATE_BYTES_VALIDATED_NOT_INSTALLED" as const,certificateBytes,receiptBytes,
 certificateSha256:attested.certificateSha256,planSha256,orderAuthority:false as const,ordersEnabled:false as const,
 orderPermitIssued:false as const,productionChanged:false as const};
}
