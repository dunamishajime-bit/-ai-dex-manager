/** Research-only conjunction: never replaces the native H48 precheck or authorizes orders.
 * Fixture evidence is not signed proof. External sizing provenance is still required.
 */
import {inspectH48AllRunnerGrossAndRisk,type H48AllRunnerRiskObservation} from "../../lib/hype-h48-allrunner-risk-precheck";
import {evaluateRunnerDdEntry,type RunnerDdState} from "../../lib/disdex-runner-cumulative-dd";

export type H48ResearchEntryReviewInput=Readonly<{
  risk:H48AllRunnerRiskObservation;
  runnerDd:RunnerDdState|undefined;
  exactReleaseSha:string;
  atMs:number;
  requestedQuantity:number;
  referencePrice:number;
  referenceObservedAt:number;
}>;
const positive=(n:number)=>typeof n==="number"&&Number.isFinite(n)&&n>0;
const sameUsd=(a:number,b:number)=>Math.abs(a-b)<=Math.max(1e-8,1e-10*Math.max(Math.abs(a),Math.abs(b)));
export function reviewH48ResearchEntry(input:H48ResearchEntryReviewInput){
  const blockers:string[]=[];
  const {risk,runnerDd,atMs,exactReleaseSha}=input;
  const n=input.requestedQuantity*input.referencePrice;
  if(!Number.isSafeInteger(atMs)||atMs<=0||!Number.isSafeInteger(risk.now)||
    risk.now>atMs||atMs-risk.now>30000)blockers.push("REVIEW_RISK_CLOCK_MISMATCH");
  if(!positive(input.referencePrice)||!positive(input.requestedQuantity)||!positive(n)||
    !Number.isSafeInteger(input.referenceObservedAt)||input.referenceObservedAt<=0||
    input.referenceObservedAt>atMs||atMs-input.referenceObservedAt>30000)
    blockers.push("REVIEW_QUANTITY_OR_REFERENCE_INVALID");
  if(!positive(risk.requestedHypeNotionalUsd)||!positive(n)||!sameUsd(n,risk.requestedHypeNotionalUsd))
    blockers.push("REVIEW_QUANTITY_NOTIONAL_MISMATCH");
  const dd=evaluateRunnerDdEntry(runnerDd,"HYPE",atMs,exactReleaseSha);
  if(dd.status==="BLOCKED")blockers.push(dd.reason);
  if(!runnerDd||!positive(runnerDd.accountEquityUsd)||!positive(risk.accountEquityUsd)||
    !sameUsd(runnerDd.accountEquityUsd,risk.accountEquityUsd))
    blockers.push("REVIEW_RUNNER_DD_ACCOUNT_EQUITY_MISMATCH");
  // Re-evaluate the original precheck using the review clock, not a stale caller clock.
  // Never reduce or omit the originally declared request; a mismatch remains a blocker.
  let native:ReturnType<typeof inspectH48AllRunnerGrossAndRisk>|undefined;
  try{
    native=inspectH48AllRunnerGrossAndRisk({...risk,now:atMs});
    blockers.push(...native.blockers);
  }catch{blockers.push("NATIVE_PRECHECK_EXCEPTION");}
  return Object.freeze({
    status:blockers.length?"BLOCKED" as const:"CONSISTENT_RESEARCH_INPUT_NOT_AUTHORIZED" as const,
    blockers:Object.freeze([...new Set(blockers)]),
    nativeStatus:native?.status??"BLOCKED",
    runnerDdStatus:dd.status,
    requestedNotionalUsd:positive(n)?n:null,
    tradingAuthorization:false as const,
    orderAuthority:false as const,
    sizingCertified:false as const,
  });
}
