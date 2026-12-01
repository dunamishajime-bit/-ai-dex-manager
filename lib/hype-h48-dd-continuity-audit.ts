/**
 * Offline, non-authorizing audit of a HYPE DD sizing receipt against an
 * independently supplied historical checkpoint and subsequent MTM observations.
 * This never creates an initial ledger, rotates release, authenticates venue
 * provenance, grants permission, or touches persistent state.
 */
import {createHash} from "node:crypto";
import {isDeepStrictEqual} from "node:util";
import {advanceRunnerCumulativeDd,evaluateRunnerDdEntry,RUNNER_DD_IDS,
 type RunnerDdState,type RunnerDdObservation} from "./disdex-runner-cumulative-dd";
import type {H48SizingDdReceipt,H48SizingContext} from "./hype-h48-entry-sizing-dd-candidate";
const SHA=/^[a-f0-9]{40}$/, DIGEST=/^[a-f0-9]{64}$/;
const block=(reason:string)=>({status:"BLOCKED" as const,reason,orderAuthority:false as const});
export function auditH48DdReceiptContinuity(input:{
 checkpointBytes:Uint8Array; expectedCheckpointSha256:string;
 observations:readonly RunnerDdObservation[];
 receipt:H48SizingDdReceipt; context:H48SizingContext;
}){
 try{
  const {context:c,receipt:r}=input;
  if(!SHA.test(c.sourceSha)||!DIGEST.test(c.planSha256)||
   !DIGEST.test(input.expectedCheckpointSha256)||input.checkpointBytes.length===0||
   input.checkpointBytes.length>65536||createHash("sha256").update(input.checkpointBytes).digest("hex")!==input.expectedCheckpointSha256)
   return block("DD_CHECKPOINT_DIGEST_OR_PIN_MISMATCH");
  const parsed=JSON.parse(Buffer.from(input.checkpointBytes).toString("utf8"));
  if(!parsed||parsed.schema!=="stable4-cumulative-dd-ledger/v1"||
   Object.keys(parsed).length!==2)return block("DD_CHECKPOINT_FORMAT_INVALID");
  let state:RunnerDdState=parsed.state;
  if(state?.releaseSha!==c.sourceSha||r.sourceSha!==c.sourceSha||r.planSha256!==c.planSha256||r.entryTs!==c.entry.openTs)
   return block("DD_RELEASE_OR_RECEIPT_PIN_MISMATCH");
  if(!state.netMtmPnlUsd||Object.keys(state.netMtmPnlUsd).length!==RUNNER_DD_IDS.length||
   Object.keys(state.runners??{}).length!==RUNNER_DD_IDS.length||
   RUNNER_DD_IDS.some(k=>!Object.hasOwn(state.netMtmPnlUsd,k)||!Number.isFinite(state.netMtmPnlUsd[k])||
   evaluateRunnerDdEntry(state,k,state.updatedAt,c.sourceSha,1).status!=="ENTRY_ALLOWED_BY_THIS_DD_ONLY"))
   return block("DD_CHECKPOINT_STATE_INVALID");
  if(!Array.isArray(input.observations)||input.observations.length>100000)return block("DD_OBSERVATION_LIST_INVALID");
  const usedProofs=new Set([state.proofId]);
  for(const observation of input.observations){
   if(observation.atMs>c.now||usedProofs.has(observation.proofId))return block("DD_OBSERVATION_REPLAY_OR_FUTURE");
   usedProofs.add(observation.proofId);
   state=advanceRunnerCumulativeDd(state,observation);
  }
  if(!isDeepStrictEqual(state,r.dd)||state.proofId!==r.proofId||state.accountEquityUsd!==r.equityUsd)
   return block("DD_RECEIPT_DOES_NOT_MATCH_REPLAY");
  const dd=evaluateRunnerDdEntry(state,"HYPE",c.now,c.sourceSha);
  if(dd.status!=="ENTRY_ALLOWED_BY_THIS_DD_ONLY")return block(dd.reason);
  return Object.freeze({status:"CONTINUITY_REPLAY_MATCHED_NOT_AUTHORIZED" as const,
   sourceSha:c.sourceSha,planSha256:c.planSha256,checkpointSha256:input.expectedCheckpointSha256,
   observationsReviewed:input.observations.length,hypeMaximumDd:dd.runnerMaxDd!,
   provenanceAuthenticated:false as const,orderAuthority:false as const});
 }catch{return block("DD_REPLAY_INVALID_OR_UNRECONCILED")}
}
