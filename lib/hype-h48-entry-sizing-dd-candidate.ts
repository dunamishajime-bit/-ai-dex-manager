/** Offline candidate: bind H48 sizing and cumulative DD before ENTRY intent.
 * No default allocation, trust key, actual venue access, or order permission.
 * The future issuer must independently authenticate the entire receipt and
 * persistent DD continuity; a proofId or provenance string is not a signature.
 */
import {isDeepStrictEqual} from "node:util";
import {evaluateRunnerDdEntry,RUNNER_DD_IDS,type RunnerDdState} from "./disdex-runner-cumulative-dd";
import {inspectH48AllRunnerGrossAndRisk,inspectH48LiveAllRunnerGrossAndRisk,type H48AllRunnerRiskObservation} from "./hype-h48-allrunner-risk-precheck";
import {assertCurrentStable4PreOrderDd} from "./stable4-live-preorder-dd";
import {readStable4DdSourceBinding} from "./stable4-live-dd-source-binding";
import type {H48EntryBoundary} from "./hype-h48-research-entry";
import type {H48SignedVenueSnapshot} from "./hype-h48-execution-journal";
import type {NormalizedOrderQuantity as DirectNormalizedOrderQuantity} from "./direct-trade-executor";

/** Backward-compatible public policy constants used by the pre-native replay. */
export const H48_HARD_POLICY = Object.freeze({
 route: "HYPE_TREND_LONG", symbol: "HYPEUSDT", grossCap: 1.5, holdHours: 48,
 residentStopPct: 8, residentStopRequired: true, residentTpEnabled: false,
 orderAuthority: false as const,
});
export type NormalizedOrderQuantity = DirectNormalizedOrderQuantity;

export type H48SizingContext=Readonly<{sourceSha:string;planSha256:string;now:number;entry:H48EntryBoundary;venue?:H48SignedVenueSnapshot}>;
export type H48SizingDdReceipt=Readonly<{
 schema:"H48_SIZING_DD_CANDIDATE_V1";scope:"HYPE_TREND_LONG";accountScope:"ASTER_FUTURES";
 sourceSha:string;planSha256:string;entryTs:number;issuedAt:number;expiresAt:number;
 proofId:string;policyDigest:string;dd:RunnerDdState;
 /** Required when a signed receipt carries a shared ledger from an earlier release. */
 ddBaselineAt?:number;
 // Explicit allocation from independently approved policy. Never infer from cap.
 targetGross:number;equityUsd:number;walletBalanceUsd:number;referencePrice:number;
 accountObservedAt:number;normalized:NormalizedOrderQuantity;risk:H48AllRunnerRiskObservation;
 /** legacy offline replay evidence retained for compatibility only */
 evidenceStatus?:"OFFLINE_RECONCILED"|"SIGNED_ROOT_EVIDENCE";riskSnapshotDigest?:string;
}>;
export type H48SizingDdVerifier=Readonly<{
 // Must authenticate receipt bytes, issuer, approved allocation policy,
 // account/quote/filter provenance and persisted non-reset DD continuity.
 assertVerified(receipt:H48SizingDdReceipt,context:H48SizingContext):Promise<void>;
}>;
type Decision=Readonly<{status:"BLOCKED";reason:string;orderAuthority:false}|{
 status:"CANDIDATE_ENTRY_READY_NOT_AUTHORIZED";quantity:number;notionalUsd:number;targetGross:number;runnerMaxDd:number;orderAuthority:false;
}>;
// Fixed allocation for the Owner-approved native H48 + STOP8 strategy.
const H48_LIVE_TARGET_GROSS=1.5;
const pos=(n:unknown):n is number=>typeof n==="number"&&Number.isFinite(n)&&n>0;
const equal=(a:number,b:number)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=Math.max(1e-9,1e-10*Math.max(Math.abs(a),Math.abs(b)));
const block=(reason:string):Decision=>({status:"BLOCKED",reason,orderAuthority:false});
const fresh=(t:number,now:number,age:number)=>Number.isSafeInteger(t)&&t>0&&t<=now&&now-t<=age;
export async function evaluateH48SizingDdCandidate(
 context:H48SizingContext,receipt:H48SizingDdReceipt|undefined,verifier:H48SizingDdVerifier|undefined=undefined,
 mode:"OFFLINE_REPLAY"|"LIVE"="LIVE",
):Promise<Decision>{
 try{
  if(!receipt)return block("VERIFIED_SIZING_DD_RECEIPT_REQUIRED");
  const e=structuredClone(receipt),c=structuredClone(context),now=c.now;
  if(!Number.isSafeInteger(now)||now<=0||!(/^[a-f0-9]{40}$/).test(c.sourceSha)||!(/^[a-f0-9]{64}$/).test(c.planSha256)
   ||e.schema!=="H48_SIZING_DD_CANDIDATE_V1"||e.scope!=="HYPE_TREND_LONG"||e.accountScope!=="ASTER_FUTURES"
   ||e.sourceSha!==c.sourceSha||e.planSha256!==c.planSha256||e.entryTs!==c.entry.openTs
   ||!fresh(e.issuedAt,now,30_000)||!Number.isSafeInteger(e.expiresAt)||e.expiresAt<=now||e.expiresAt-e.issuedAt>30_000
   ||!fresh(e.accountObservedAt,now,30_000)||!fresh(c.entry.observedAt,now,30_000)
   ||!(/^[a-f0-9]{64}$/).test(e.policyDigest)||typeof e.proofId!=="string"||!e.proofId||e.proofId.length>160)
   return block("SIZING_RECEIPT_SCOPE_CLOCK_OR_PIN_INVALID");
  if(![e.targetGross,e.equityUsd,e.walletBalanceUsd,e.referencePrice].every(pos)||e.targetGross>1.5
   ||e.referencePrice!==c.entry.open)return block("SIZING_TARGET_OR_REFERENCE_INVALID");
  if(mode==="LIVE"&&!c.venue)return block("SIGNED_VENUE_SNAPSHOT_REQUIRED");
  if(c.venue){
   if(e.targetGross!==H48_LIVE_TARGET_GROSS)return block("H48_LIVE_TARGET_GROSS_MISMATCH");
   if(!verifier)return block("VERIFIED_SIZING_DD_RECEIPT_REQUIRED");
   try{await verifier.assertVerified(structuredClone(e),structuredClone(c));}catch{return block("SIZING_DD_AUTHENTICITY_OR_CONTINUITY_UNVERIFIED");}
  }
  if(mode==="LIVE"){
   const wallet=c.venue?.usdtWallet;
   if(wallet?.asset!=="USDT"||!pos(wallet.balance)||!fresh(wallet.observedAt,now,30_000)
    ||wallet.observedAt!==e.accountObservedAt||!equal(wallet.balance,e.walletBalanceUsd))
    return block("H48_SIGNED_USDT_WALLET_MISMATCH");
  }
  if(!e.dd||e.dd.proofId!==e.proofId||!equal(e.dd.accountEquityUsd,e.equityUsd)
   ||!e.dd.netMtmPnlUsd||Object.keys(e.dd.netMtmPnlUsd).length!==RUNNER_DD_IDS.length
   ||RUNNER_DD_IDS.some(k=>!Number.isFinite(e.dd.netMtmPnlUsd[k])))return block("DD_ACCOUNT_OR_LEDGER_BINDING_INVALID");
  let accountingSourceSha=c.sourceSha;
  if(c.venue&&e.dd.releaseSha!==c.sourceSha){
   // Pin the authenticated receipt to the same Root-owned baseline as the
   // canonical pre-order check. The live ledger must independently pass.
   try{
    await readStable4DdSourceBinding({runner:"HYPE",runtimeSha:c.sourceSha,
     accountingSourceSha:e.dd.releaseSha,baselineAt:e.ddBaselineAt??0,now});
    await assertCurrentStable4PreOrderDd({
     DISDEX_STABLE4_DD_PREORDER_REQUIRED:"true",
     DISDEX_STABLE4_DD_RUNNER:"HYPE",DISDEX_RELEASE_SHA:c.sourceSha,
    });
   }catch(error){
    if(error instanceof Error&&error.message==="RUNNER_CUMULATIVE_MAX_DD_EXCEEDED")return block(error.message);
    return block("H48_SHARED_DD_SOURCE_BINDING_UNVERIFIED");
   }
   accountingSourceSha=e.dd.releaseSha;
  }
  const dd=evaluateRunnerDdEntry(e.dd,"HYPE",now,accountingSourceSha);
  if(dd.status!=="ENTRY_ALLOWED_BY_THIS_DD_ONLY")return block(dd.reason);
  // Other runners' losses must not be mislabeled as HYPE DD. Validate all
  // attribution rows, without substituting their maximum for HYPE's.
  for(const k of RUNNER_DD_IDS){
   const d=evaluateRunnerDdEntry(e.dd,k,now,accountingSourceSha,1);
   if(d.status!=="ENTRY_ALLOWED_BY_THIS_DD_ONLY")return block("RUNNER_LEDGER_STATE_INVALID:"+k);
  }
  const n=e.normalized,raw=e.targetGross*e.equityUsd/e.referencePrice;
  if(!n||n.symbol!=="HYPEUSDT"||![n.quantity,n.stepSize,n.maxQuantity,n.notional,raw].every(pos)
   ||!Number.isFinite(n.minQuantity)||n.minQuantity<0||n.minQuantity>n.maxQuantity
   ||!Number.isFinite(n.minNotional)||n.minNotional<0||typeof n.quantityText!=="string"||!n.quantityText.trim()
   ||!equal(Number(n.quantityText),n.quantity))return block("NORMALIZED_FILTER_INVALID");
  // Mirror frozen Aster integer floor, without accepting a one-step undersize.
  const text=n.stepSize.toString().toLowerCase();
  const decimals=text.includes("e-")?Number(text.split("e-")[1]):(text.split(".")[1]?.length??0);
  const scale=10**Math.min(12,decimals),bound=Math.min(raw,n.maxQuantity);
  const integerValue=Math.floor(bound*scale+1e-9),integerStep=Math.max(1,Math.round(n.stepSize*scale));
  if(!Number.isSafeInteger(integerValue)||!Number.isSafeInteger(integerStep)||!equal(integerStep/scale,n.stepSize))
   return block("NORMALIZED_FILTER_INVALID");
  const expected=Math.floor(integerValue/integerStep)*integerStep/scale;
  if(n.quantity!==expected||n.quantity>bound+1e-9||n.quantity<n.minQuantity
   ||!equal(n.notional,n.quantity*e.referencePrice)||n.notional+1e-9<n.minNotional)
   return block("QUANTITY_NOTIONAL_OR_STEP_MISMATCH");
  if(n.notional/e.equityUsd>1.5+1e-12||n.notional/e.walletBalanceUsd>1.5+1e-12)
   return block("HYPE_EQUITY_OR_WALLET_CAP");
  if(c.venue){
   const r=e.risk;
   if(!r||!fresh(r.now,now,30_000)||!isDeepStrictEqual(r.venue,c.venue)||!equal(r.accountEquityUsd,e.equityUsd)
    ||!equal(r.requestedHypeNotionalUsd,n.notional))return block("RISK_SNAPSHOT_OR_NOTIONAL_MISMATCH");
   const risk=mode==="LIVE"?await inspectH48LiveAllRunnerGrossAndRisk({...r,now},c):inspectH48AllRunnerGrossAndRisk(r);
   if(risk.status!=="SOURCE_EVIDENCE_READY_NOT_AUTHORIZED")return block("PORTFOLIO_RISK_OR_GROSS_BLOCKED:"+risk.blockers.join(","));
  } else if(typeof e.riskSnapshotDigest!=="string" || !/^[a-f0-9]{64}$/.test(e.riskSnapshotDigest)) {
   return block("RISK_SNAPSHOT_OR_NOTIONAL_MISMATCH");
  }
  return Object.freeze({status:"CANDIDATE_ENTRY_READY_NOT_AUTHORIZED",quantity:n.quantity,notionalUsd:n.notional,targetGross:e.targetGross,runnerMaxDd:dd.runnerMaxDd!,orderAuthority:false});
 }catch{return block("SIZING_DD_EVIDENCE_INVALID");}
}
