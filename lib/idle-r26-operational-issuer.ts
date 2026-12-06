import {createHash,createPrivateKey,sign} from "node:crypto";
import {assertIdleR26OperationalCertificate,operationalCertificatePayload,verifyIdleR26OperationalSignature,type IdleR26OperationalCertificate,IDLE_R26_OPERATIONAL_SCHEMA} from "./idle-r26-operational-certificate";
export type IdleOperationalIssueInput={
 runtimeSha:string;controlPlaneSha:string;goalId:string;planSha256:string;candidateCiRunId:string;rootRunId:string;
 sourceFiles:Record<string,string>;verifierSha256:string;ddGuardSha256:string;
 observations:{observedAt:number;positions:number;orders:number}[];now:number;
};
export function issueIdleR26OperationalCertificate(input:IdleOperationalIssueInput,privatePem:string,publicPem:string):IdleR26OperationalCertificate{
 const samples=input.observations;let prior=0;
 if(samples.length!==3)throw Error("IDLE_OPERATIONAL_THREE_SIGNED_READS_REQUIRED");
 for(const sample of samples){
  if(!Number.isSafeInteger(sample.observedAt)||sample.observedAt<=prior||sample.observedAt>input.now
   ||input.now-sample.observedAt>120000||sample.positions!==0||sample.orders!==0)
   throw Error("IDLE_OPERATIONAL_FRESH_FLAT_READS_REQUIRED");
  prior=sample.observedAt;
 }
 const certificate:IdleR26OperationalCertificate={
  schema:IDLE_R26_OPERATIONAL_SCHEMA,runner:"IDLE_PRIORITY_SHORT",policy:"IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL",
  approvedSha:input.runtimeSha,controlPlaneSha:input.controlPlaneSha,goalId:input.goalId,planSha256:input.planSha256,
  sourceFiles:{...input.sourceFiles},verifierSha256:input.verifierSha256,ddGuardSha256:input.ddGuardSha256,
  safeguardProfile:{cryptoGross:3,stockGross:4,totalGross:4.25,sharedDailyLossPct:7.5,runnerDdEntryHoldPct:30,
   ddScope:"PERSISTENT_NEW_ENTRY_HOLD",stopAndExitProtection:"EXISTING_POLICY_PRESERVED",marginGuard:"REQUIRED",
   pendingExposure:"REQUIRED",sharedRiskWriter:"SINGLE"},
  evidence:{candidateCiRunId:input.candidateCiRunId,rootRunId:input.rootRunId,signedVenueGets:3,
   venueObservedAt:prior,preflightSha256:createHash("sha256").update(JSON.stringify(samples)).digest("hex"),
   adoptedResearchSha:"2f18e00f540c49173ab9330e1c69a6e7b32fe1f1"},
  research:{historicalBtCertification:"NOT_CERTIFIED",historicalDataCoverage:"PARTIAL",nativeVenueHistoryCertification:"NOT_CERTIFIED",maxDrawdown30Guaranteed:false},
  issuedAt:input.now,expiresAt:input.now+30*86400000,issuerSignatureBase64:"",
 };
 const expected={runtimeSha:input.runtimeSha,planSha256:input.planSha256,goalId:input.goalId};
 assertIdleR26OperationalCertificate(certificate,expected,input.now);
 const key=createPrivateKey(privatePem);
 if(key.asymmetricKeyType!=="ed25519")throw Error("IDLE_OPERATIONAL_ISSUER_KEY_TYPE_INVALID");
 certificate.issuerSignatureBase64=sign(null,Buffer.from(operationalCertificatePayload(certificate)),key).toString("base64");
 verifyIdleR26OperationalSignature(certificate,publicPem,expected,input.now);
 return certificate;
}
