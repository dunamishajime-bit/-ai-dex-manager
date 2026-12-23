/**
 * V12 V4 tick engine. Supports deterministic dry-run or explicitly authorized
 * entry/exit transport through the durable per-account lease. Never fabricates
 * missing signed positions or assumes an ACK means an executed fill.
 */
import {collectNativeFreshQ102Held,V4Q102HourWait,mayV4WaitForQ102HourNoOrder,waitLocallyForNativeQ102HeldHour} from "./v12-v4-q102-held-peer-proof";
import {AsterApiError,type AsterV3Client,type AsterBalanceRow,type AsterPositionRiskRow,type AsterOrderResponse} from "./aster-v3-client";
import type {AccountLockHandle,FileAccountOrderLock} from "./disdex-account-order-lock";
import {lstat,readFile} from "node:fs/promises";
import {normalizePendingExposureRegistry,readPendingExposureRegistry,type PendingExposureRegistry} from "./disdex-pending-exposure-registry";
import {V4ExecutionStore,advanceV4Protection,advanceV4Intent,type V4ExecutionDocument,type V4ExecutionVersion,type V4OrderIntent,type V4ProtectionPhase} from "./v12-v4-execution-store";
import {V4SharedReservations,bindV4SharedDispatchGuards,hasFreshV4SharedAccountLedger,v4PeerPendingRegistry,v4SharedReservationHeld} from "./v12-v4-shared-reservations";
import {V4_SIGNED_ACCOUNT_MAX_AGE_MS} from "./v12-v4-account-freshness";
import {V4DurableOrderDispatcher,createV4AsterOrderGateway,type V4DurableOrderCommand} from "./v12-v4-durable-orders";
import type {V12AsterLiveAdapter} from "./v12-aster-live-adapter";
import {V4OrderCycle} from "./v12-v4-order-cycle";
import {V4EntryTradeHistoryPending} from "./v12-v4-venue-fills";
import {isV4LocalSlippageRejection,isV4LocalEntryRejection} from "./v12-v4-local-entry-rejection";
import {verifyV4ResidentStops} from "./v12-v4-resident-stop-owners";
import {planV4RetiredStops,attestV4CompletedExitMissingStop} from "./v12-v4-stop-retirement";
import {appendV4ClosedExitBars,type V4ExitFeed} from "./v12-v4-live-exit-feed";
import {createV4FourRuleState,desiredV4FourRuleStop} from "./v12-v4-four-rule-policy";
import {applyProductionEvent,planProductionEntry,productionExitSpec,nativeEvidenceForProductionRoute,type EntryPlanInput,type ExitDecision} from "./v12-v4-production-lifecycle";
import {buildV4AccountMark,readV4SettledQ102Stop,type V4SignedMark} from "./v12-v4-peer-account-mark";
import {v4PeerOwners,V4PeerReconciliationPending,V4StalePeerOwnerSnapshot,type V4PeerSource,type V4PeerLineageMode} from "./v12-v4-peer-state-owners";
import {verifyV4NativeHypePeerStop,V4NativeHypeTickUnavailable} from "./v12-v4-hype-native-peer";
import type {V4LiveDecisionSnapshot} from "./v12-v4-live-candidate-builder";
import {classifyAsterRateBudgetFailure} from "./disdex-aster-rate-budget-policy";
import {SharedKillSwitchActiveError} from "./disdex-shared-kill-switch";
import {V4EntrySafetyBlock} from "./v12-v4-entry-safety";
export type V4PreparedDecision =
 | {kind:"READY";preparedAtMs:number;decision:V4LiveDecisionSnapshot;version?:V4ExecutionVersion}
 | {kind:"FAILED";preparedAtMs:number;reason:string};

export type V4TickResult={status:"locked"|"observing"|"blocked"|"submitted"|"exited";reason:string;
 eventTs:number;candidateCount:number;orderEnabled:boolean;retryAfterMs?:number};
type ReconciledAccount={version:V4ExecutionVersion;orders:AsterOrderResponse[]};
type V4LeaseResult=V4TickResult|{prepareMarketFor:V4ExecutionVersion};
const sameVersion=(a:V4ExecutionVersion|undefined,b:V4ExecutionVersion)=>
 a?.revision===b.revision&&a.sha256===b.sha256;
const h2Boundary=(ms:number)=>Math.floor(ms/7_200_000);
const signedReconciliationGets=new Set([
 "/fapi/v3/positionRisk","/fapi/v3/openOrders","/fapi/v3/userTrades","/fapi/v3/income",
]);
const entryIsFresh=(entry:number,now:number)=>Number.isFinite(entry)&&entry<=now&&now-entry<=15*60_000;
function decisionIsFresh(decision:V4LiveDecisionSnapshot,now:number){
 return Number.isSafeInteger(decision.capturedAtMs)&&decision.capturedAtMs>0&&decision.capturedAtMs<=now&&now-decision.capturedAtMs<=135*60_000;
}
function idleResult(now:number):V4TickResult{
 return {status:"observing",reason:"NO_NATIVE_ENTRY_CANDIDATES",eventTs:now,candidateCount:0,orderEnabled:false};
}
function entryBlocked(now:number,reason:string,candidateCount=0):V4TickResult{
 return {status:"blocked",reason,eventTs:now,candidateCount,orderEnabled:false};
}
async function readStrictFlatRegistry(path:string,now:number){
 const before=await lstat(path);
 if(!before.isFile()||before.isSymbolicLink())return;
 const bytes=await readFile(path,"utf8"),after=await lstat(path);
 if(before.dev!==after.dev||before.ino!==after.ino||before.size!==after.size||
    before.mtimeMs!==after.mtimeMs||before.ctimeMs!==after.ctimeMs)return;
 const registry=normalizePendingExposureRegistry(JSON.parse(bytes));
 if(registry.accountScope!=="ASTER_FUTURES"||registry.updatedAt>now||registry.entries.some(row=>row.status!=="RELEASED"))return;
 return {registry,bytes,identity:[after.dev,after.ino,after.mtimeMs,after.ctimeMs].join(":")};
}
export type V4OperatorExitAuthorizationInput={
 legId:string;symbol:string;positionSide:"LONG"|"SHORT";quantity:number;plannedExit?:ExitDecision;
};
export type V4OperatorExitAuthorization=(input:V4OperatorExitAuthorizationInput)=>Promise<void>;
type V4EntryLifecycle=Pick<V4ExecutionDocument,"state">&Partial<Pick<V4ExecutionDocument,"protections">>;
export function isReconciliableV4EntryIntent(
 intent:Pick<V4OrderIntent,"action"|"stage">&Partial<Pick<V4OrderIntent,"legId">>,doc?:V4EntryLifecycle,
):boolean{
 if(intent.action!=="ENTRY")return false;
 if(intent.stage!=="TERMINAL")return true;
 if(!intent.legId||!doc)return false;
 const leg=doc.state.legs[intent.legId];
 if(!leg||(leg.status!=="PENDING_ENTRY"&&leg.status!=="OPEN"))return false;
 const phase=doc.protections?.[intent.legId]?.phase;
 // The exchange ACK can be committed before the signed fills and STOP.
 // An uncertain STOP submission is left to the existing same-ID recovery.
 return phase==="ENTRY_PREPARED"||phase==="ENTRY_SENT"||phase==="ENTRY_PARTIALLY_FILLED"||
  phase==="ENTRY_FILLED_STOP_PENDING"||(leg.status==="PENDING_ENTRY"&&(!phase||phase==="STOP_CONFIRMED"));
}
export function hasUnresolvedV4EntryLifecycle(doc: Pick<V4ExecutionDocument,"intents">&V4EntryLifecycle): boolean {
 return Object.values(doc.intents).some(intent=>isReconciliableV4EntryIntent(intent,doc))||
  Object.values(doc.state.legs).some(leg=>leg.status==="PENDING_ENTRY"||leg.reservationUsd>1e-12);
}
function safeDecisionFailureReason(error:unknown){
 const raw=error instanceof Error?error.message:"NON_ERROR_DECISION_FAILURE";
 return raw.replace(/\b(0x[a-fA-F0-9]{40,64})\b/g,"[REDACTED]")
  .replace(/(secret|private.?key|signature|token|api.?key)=?[^\s,;]+/ig,"$1=[REDACTED]")
  .replace(/[\r\n\t]+/g," ").replace(/\s{2,}/g," ").slice(0,180)||"DECISION_SOURCE_UNAVAILABLE";
}
function hasV4DurableRecoveryState(doc?:V4ExecutionDocument){
 if(!doc)return false;
 return Object.values(doc.intents).some(intent=>intent.stage!=="TERMINAL")||
  Object.values(doc.state.legs).some(leg=>leg.qty>0||leg.status==="PENDING_ENTRY"||leg.status==="OPEN")||
  Object.values(doc.protections).some(protection=>protection.phase!=="CLOSED");
}
/** Read-only peer wait paths may recognize this historical CLOSED-leg representation.
 * Never round a position/reservation, edit history, or offer an entry on this proof. */
export function provedClosedV4ExitRounding(doc:V4ExecutionDocument,leg:V4ExecutionDocument["state"]["legs"][string]){
 if(leg.status!=="CLOSED"||leg.qty!==0||leg.entryNotional!==0||leg.reservationUsd!==0||
    !Number.isFinite(leg.exitRemainingQty)||leg.exitRemainingQty===0||Math.abs(leg.exitRemainingQty)>1e-12)return false;
 const protect=doc.protections[leg.id],intents=Object.values(doc.intents).filter(x=>x.legId===leg.id);
 if(!protect||protect.legId!==leg.id||protect.phase!=="CLOSED"||protect.protectedQty!==0||
    intents.some(x=>x.stage!=="TERMINAL")||
    !["ENTRY","EXIT"].every(action=>intents.some(x=>x.action===action&&/^[1-9][0-9]*$/.test(x.venueOrderId??""))))return false;
 const symbol=leg.candidate.symbol;
 if(!/^[A-Z0-9]+$/.test(symbol))return false;
 const ids=new Set<string>();
 let entered=0n,exited=0n,floatEntry=0,remaining:number|undefined;
 for(const e of doc.state.journal){
  if(!("id" in e)||e.id!==leg.id)continue;
  if(e.type==="EXIT_REQUEST"){
   if(remaining!==undefined||floatEntry<=0||e.qty!==floatEntry)return false;
   remaining=e.qty;continue;
  }
  if(e.type!=="ENTRY_FILL"&&e.type!=="EXIT_FILL")continue;
  const isEntry=e.type==="ENTRY_FILL",prefix=(isEntry?"venue-trade:":"venue-exit:")+symbol+":";
  if(typeof e.eventId!=="string"||!e.eventId.startsWith(prefix))return false;
  const tradeId=e.eventId.slice(prefix.length);
  if(!/^[1-9][0-9]*$/.test(tradeId)||ids.has(tradeId))return false;
  ids.add(tradeId);
  // Exact decimal lot arithmetic. Reject noncanonical, excessive-precision, and
  // out-of-range numbers rather than inferring a fill from an epsilon.
  const qty=String(e.qty),parts=/^(0|[1-9]\d*)(?:\.(\d{1,8}))?$/.exec(qty);
  if(!parts||typeof e.qty!=="number"||!(e.qty>0)||qty.replace(".","").length>15)return false;
  const units=BigInt(parts[1])*100000000n+BigInt((parts[2]??"").padEnd(8,"0"));
  if(isEntry){if(remaining!==undefined)return false;entered+=units;floatEntry+=e.qty;}
  else{if(remaining===undefined)return false;exited+=units;remaining-=e.qty;}
 }
 return entered>0n&&entered===exited&&remaining===leg.exitRemainingQty;
}
function canProveFlatV4(doc:V4ExecutionDocument,recognizeVerifiedSettlementRounding=false){
 return !hasV4DurableRecoveryState(doc)&&!doc.state.executionReview&&
  Object.values(doc.state.legs).every(leg=>leg.qty===0&&leg.reservationUsd===0&&
   (leg.exitRemainingQty===0||(recognizeVerifiedSettlementRounding&&provedClosedV4ExitRounding(doc,leg)))&&
   (leg.status==="CLOSED"||leg.status==="CANCELLED"));
}
// A read-only wait can never produce an account mark or authorize a send.
// Require a complete one-way inventory and the exact resident STOPs. Foreign
// exposure cannot be attributed without the missing peer.
export function verifyV4ProtectedPeerWait(doc:V4ExecutionDocument,positions:AsterPositionRiskRow[],orders:AsterOrderResponse[]){
 if(doc.state.executionReview||doc.state.foreign.length||hasUnresolvedV4EntryLifecycle(doc))return false;
 const net=new Map<string,number>();
 const ids=new Set<string>();
 for(const leg of Object.values(doc.state.legs)){
  if(leg.status==="CLOSED"||leg.status==="CANCELLED"){
   if(leg.qty!==0||leg.reservationUsd!==0||leg.exitRemainingQty!==0)return false;
   continue;
  }
  const p=doc.protections[leg.id],cid=p?.stopClientOrderId;
  if(leg.status!=="OPEN"||!(leg.qty>0)||!Number.isFinite(leg.qty)||leg.plannedExit||leg.reservationUsd!==0||
     leg.exitRemainingQty!==0||!["LONG","SHORT"].includes(leg.candidate.effectiveSide)||
     p?.phase!=="STOP_CONFIRMED"||p.protectedQty!==leg.qty||!cid||ids.has(cid))return false;
  const intent=doc.intents[cid],order=orders.find(o=>o.clientOrderId===cid);
  if(!intent||intent.action!=="STOP"||intent.legId!==leg.id||intent.clientOrderId!==cid||
     !order||order.status!=="NEW"||!/^0(?:[.]0+)?$/.test(String(order.executedQty))||
     !intent.venueOrderId||String(order.orderId)!==intent.venueOrderId)return false;
  const sym=leg.candidate.symbol,qty=leg.qty*(leg.candidate.effectiveSide==="LONG"?1:-1);
  if(net.has(sym)&&Math.sign(net.get(sym)!)!==Math.sign(qty))return false;
  net.set(sym,(net.get(sym)??0)+qty);
  ids.add(cid);
 }
 if(!ids.size||orders.length!==ids.size||
    Object.values(doc.intents).some(i=>i.stage!=="TERMINAL"&&!(i.stage==="ACKNOWLEDGED"&&i.action==="STOP"&&ids.has(i.clientOrderId)))||
    Object.values(doc.protections).some(p=>p.phase!=="CLOSED"&&(p.phase!=="STOP_CONFIRMED"||!ids.has(p.stopClientOrderId??""))))return false;
 for(const row of positions){
  if(typeof row.positionAmt!=="string"||!row.positionAmt.trim()||!Number.isFinite(Number(row.positionAmt)))return false;
  const qty=Number(row.positionAmt);
  if(!qty)continue;
  if(row.positionSide!=="BOTH"||qty!==net.get(row.symbol))return false;
  net.delete(row.symbol);
 }
 if(net.size)return false;
 verifyV4ResidentStops(doc.state,doc.intents,orders);
 return true;
}

class MissingV4Peer extends Error {
 constructor(readonly kind:string,message:string){super(message);}
}
// Only a verified no-order Q102 wait may use the decimal settlement proof.
export function canV4WaitForProtectedQ102(
 doc:V4ExecutionDocument, witness:Omit<Parameters<typeof mayV4WaitForQ102HourNoOrder>[0],"verifiedNoV4Work">,
){
 return mayV4WaitForQ102HourNoOrder({...witness,verifiedNoV4Work:canProveFlatV4(doc,true)});
}
export function classifyV4AccountLeaseRenewalFailure(error:unknown,eventTs=Date.now()):V4TickResult|undefined{
 const reason=safeDecisionFailureReason(error);
 if(reason!=="V4_ACCOUNT_LEASE_RENEWAL_FAILED")return;
 return {status:"blocked",reason:"V4_ACCOUNT_LEASE_RENEWAL_FAILED_RETRY:"+reason,eventTs,
  candidateCount:0,orderEnabled:false,retryAfterMs:15000};
}
export function classifyV4MarketDataReadFailure(error:unknown,eventTs=Date.now(),doc?:V4ExecutionDocument):V4TickResult|undefined{
 const reason=safeDecisionFailureReason(error);
 const rate=classifyAsterRateBudgetFailure(error);
 if(rate){
  if(hasV4DurableRecoveryState(doc))return {status:"blocked",reason:"V4_RATE_BUDGET_RECONCILIATION_BLOCKED:"+rate.reason,eventTs,
   candidateCount:0,orderEnabled:false,retryAfterMs:15000};
  return {status:"observing",reason:"V4_RATE_BUDGET_DEFERRED:"+rate.reason,eventTs,
   candidateCount:0,orderEnabled:false,retryAfterMs:Math.max(1000,Math.min(15000,rate.waitMs??1000))};
 }
 if(/^V4_H\d+_WARMUP_INSUFFICIENT:/.test(reason)||reason==="MARKET_NETWORK_FAILURE")
  return {status:"observing",reason:"V4_MARKET_DATA_UNAVAILABLE:"+reason,eventTs,candidateCount:0,orderEnabled:false};
 if(/(?:^|[\s:/])(?:ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|ECONNREFUSED)(?:$|[\s:/])/.test(reason)||
    /\bHTTP\s+(?:429|5\d\d)\b/i.test(reason)||/\b(?:status|code)[=: ](?:429|5\d\d)\b/i.test(reason))
  return {status:"blocked",reason:"V4_MARKET_DATA_UNAVAILABLE:"+reason,eventTs,candidateCount:0,orderEnabled:false,retryAfterMs:15000};
 return;
}
export function classifyV4RecoverableExitFeedFailure(error:unknown,eventTs=Date.now()):V4TickResult|undefined{
 const reason=safeDecisionFailureReason(error);
 if(/^V4_EXIT_FEED_(?:M5_)?GAP:/.test(reason))
  return {status:"blocked",reason:"V4_EXIT_FEED_GAP_RETRY:"+reason,eventTs,
   candidateCount:0,orderEnabled:false};
 if(reason==="EXIT_NEXT_OPEN_MISSING"||reason==="NATIVE_NEXT_OPEN_REQUIRED")
  return {status:"blocked",reason:"V4_EXIT_FEED_NEXT_OPEN_RETRY:"+reason,eventTs,
   candidateCount:0,orderEnabled:false,retryAfterMs:15000};
 return;
}
/**
 * A planned exit that is older than the bounded execution window requires an
 * operator decision. Keep the daemon alive so monitoring and protective-stop
 * reconciliation continue, but never turn this review state into an exit or
 * a fresh entry implicitly.
 */
export function classifyV4StaleExitDecisionFailure(error:unknown,eventTs=Date.now()):V4TickResult|undefined{
 const reason=safeDecisionFailureReason(error);
 if(!/^V4_STALE_EXIT_DECISION_REQUIRES_REVIEW:/.test(reason))return;
 return {status:"blocked",reason:"V4_STALE_EXIT_REVIEW_REQUIRED:"+reason,eventTs,
  candidateCount:0,orderEnabled:false};
}
export function v4ExitFeedWindow(entryTs:number,durationHours:number,now:number){
 if(!Number.isFinite(entryTs)||!Number.isFinite(durationHours)||durationHours<=0||
   !Number.isFinite(now)||now<entryTs)throw Error("V4_EXIT_FEED_WINDOW_INVALID");
 return {fromTs:entryTs,untilTs:Math.min(now,entryTs+durationHours*3600000)};
}
import {isAdoptedR21Route} from "./v12-v4-adopted-r21";
import {observeR21,type R21ObservationInput} from "./stable4-research-decision-observation";
export interface V4RunnerDependencies{
 /** Offline observation dependency, never a source of executable candidates. */
 researchR21Input?:(asof:number)=>Promise<R21ObservationInput|undefined>;
 store:V4ExecutionStore;accountLock:FileAccountOrderLock;
 adapter:V12AsterLiveAdapter;
 client:Pick<AsterV3Client,"getBalances"|"getPositions"|"getOpenOrders"|"getUserTrades"|"getIncomeHistory"|"getOrder">;
 pendingRegistryPath:string;
 fetchDecision:()=>Promise<V4LiveDecisionSnapshot>;
 fetchExitFeed:(symbol:string,fromTs?:number,untilTs?:number)=>Promise<V4ExitFeed>;
 fetchPeers:()=>Promise<V4PeerSource[]>;
 assertAuthority:(cmd:V4DurableOrderCommand)=>Promise<void>;
 assertSourceParity:(decision:V4LiveDecisionSnapshot)=>Promise<void>;
 assertEntrySafety:()=>Promise<void>;
 requiredResidentStop:(input:{route:string;symbol:string;side:"LONG"|"SHORT";entryPrice:number;atr14:number})=>Promise<number>;
 quantityNormalizer:EntryPlanInput["quantityNormalizer"];
 referencePrice:(symbol:string)=>Promise<number>;
 minimumVenueOrderNotional:(symbol:string,price:number)=>Promise<number>;
 canaryEntry?:{maxNotionalUsd:number};
 peerLineageMode?:V4PeerLineageMode;
 /** One-shot operator exits are opt-in and must be supplied by a bounded recovery command. */
 operatorExitLegIds?:ReadonlySet<string>;
 authorizeOperatorExit?:V4OperatorExitAuthorization;
 now?:()=>number;
}
class V4ConfirmedPeerSettlementPending extends Error {}
class V4UnownedVenueExposure extends Error {}
export class V4RunnerEngine{
 readonly now:()=>number;
 private q102HourlyWait?:{error:V4Q102HourWait;version:V4ExecutionVersion};
 constructor(readonly deps:V4RunnerDependencies){this.now=deps.now??Date.now;}
 private commitEvent(event:Parameters<typeof applyProductionEvent>[1]){
  const d=this.deps.store.read(),next=applyProductionEvent(d.state,event);
  if(next===d.state)return d;
  return this.deps.store.commit(d.revision,{...d,state:next});
 }
 private commitProtection(legId:string,phase:V4ProtectionPhase,protectedQty=0,stopClientOrderId?:string){
  const d=this.deps.store.read();
  const next=advanceV4Protection(d,legId,phase,this.now(),protectedQty,stopClientOrderId);
  return this.deps.store.commit(d.revision,next);
 }

 /**
  * Cold market-data work is moved outside the shared account mutex only if this
  * V4 store is completely flat and has no durable order intents. Any open,
  * unknown, or recovery-required intent retains the original priority:
  * acquire the lock first, reconcile fills, and check resident protection.
  *
  * This fetch reads completed venue candles only; no signed account state or
  * order mutation may be hoisted out of the protected section.
  */
 private async fetchDecisionWithObservation():Promise<V4LiveDecisionSnapshot>{
   const base=await this.deps.fetchDecision();
   if(!this.deps.researchR21Input)return base;
   const asof=this.now();
   try{return {...base,researchR21:observeR21(await this.deps.researchR21Input(asof),asof)};}
   catch{return {...base,researchR21:observeR21(undefined,asof)};}
 }
 async prepareFlatMarketDecision():Promise<V4PreparedDecision|undefined>{
  if(this.q102HourlyWait)return;
  const {document,version}=this.deps.store.readVersioned();
  if(!canProveFlatV4(document))return;
  return this.prepareMarketDecision(version);
 }
 private async prepareMarketDecision(version:V4ExecutionVersion):Promise<V4PreparedDecision>{
  const preparedAtMs=this.now();
  try{
   return {kind:"READY",preparedAtMs,version,decision:await this.fetchDecisionWithObservation()};
  }catch(error){
   return {kind:"FAILED",preparedAtMs,
    reason:safeDecisionFailureReason(error)};
  }
 }
 private async verifyNoWorkWithoutLease(prepared:V4PreparedDecision|undefined):Promise<boolean|V4NativeHypeTickUnavailable>{
  if(prepared?.kind!=="READY")return false;
  const {decision}=prepared, d=this.deps,started=this.now();
  if(decision.candidateCount!==0||decision.candidates.length||decision.errors.length||
     decision.orderEnabled!==false||decision.realOrderEnabledV4!==0||decision.tradingMutation!==0||
     !/^[a-f0-9]{64}$/.test(decision.sourceFingerprint)||!decisionIsFresh(decision,started)||
     prepared.preparedAtMs>started||h2Boundary(started)!==h2Boundary(prepared.preparedAtMs))return false;
  const {document,version}=d.store.readVersioned();
  if(!sameVersion(prepared.version,version)||!canProveFlatV4(document)||document.state.foreign.length||
     Object.keys(document.state.prices).length||!document.state.journal.some(event=>event.type==="ACCOUNT_MARK"))return false;
  // This branch does not write an account mark or authorize an order. A
  // changed wallet balance goes through the regular mark/DD update under lease.
  try{
   const before=await readStrictFlatRegistry(d.pendingRegistryPath,started);
   if(!before)return false;
   // The all-symbol orders GET has the largest weight. Let it dispatch before
   // reserving the two lighter reads so the flat proof does not fill its own
   // queue. Nonempty orders or an incomplete proof still go through the lease.
   const orders=await d.client.getOpenOrders();
   if(!Array.isArray(orders)||orders.length!==0)return false;
   const [positions,balances]=await Promise.all([
    d.client.getPositions(),d.client.getBalances(),
   ]);
   const usdt=balances.filter(row=>row.asset==="USDT");
   if(positions.some(row=>typeof row.positionAmt!=="string"||!row.positionAmt.trim()||
      !Number.isFinite(Number(row.positionAmt))||Number(row.positionAmt)!==0)||
      usdt.length!==1||Number(usdt[0].balance)!==document.state.equityUsd||
      !Number.isFinite(Number(usdt[0].availableBalance)))return false;
   const peers=await d.fetchPeers().catch(error=>{
    if(error instanceof V4NativeHypeTickUnavailable)return error;
    throw error;
   });
   const now=this.now(),after=await readStrictFlatRegistry(d.pendingRegistryPath,now);
   if(!after||before.bytes!==after.bytes||before.identity!==after.identity||now<started||now-started>30_000||
      h2Boundary(now)!==h2Boundary(prepared.preparedAtMs)||!decisionIsFresh(decision,now))return false;
   // Signed flat inventory and an unchanged empty registry establish that
   // there is no order work. Keep the peer failure fail-closed and let the
   // daemon retry later. Taking a lease now would repeat the same GETs and
   // the same peer check while occupying the lock HYPE needs to recover.
   if(peers instanceof V4NativeHypeTickUnavailable)
    return sameVersion(version,d.store.readVersioned().version)?peers:false;
   verifyV4NativeHypePeerStop(peers,orders);
   const mark=buildV4AccountMark({sources:peers,venue:{capturedAt:started,equityUsd:document.state.equityUsd,positions:[]},
    registry:after.registry,state:document.state,expectedPeerSha:document.releaseSha,now,eventId:"flat-read-only",
    peerLineageMode:d.peerLineageMode});
   return mark.event.type==="ACCOUNT_MARK"&&mark.event.foreign?.length===0&&
    sameVersion(version,d.store.readVersioned().version);
  }catch{
   return false;
  }
 }
 async tick(prepared?:V4PreparedDecision):Promise<V4TickResult>{
  const waiting=this.q102HourlyWait;
  if(waiting){
   const then=this.now(),store=this.deps.store;
   if(waiting.error.retryAt(then)!==undefined&&sameVersion(waiting.version,store.readVersioned().version)&&
      await waitLocallyForNativeQ102HeldHour(waiting.error.proof,then)&&sameVersion(waiting.version,store.readVersioned().version)){
    const eventTs=this.now(),retryAfterMs=waiting.error.retryAt(eventTs);
    if(retryAfterMs!==undefined)return{status:"blocked",reason:waiting.error.message,eventTs,candidateCount:0,orderEnabled:false,retryAfterMs};
   }
   // Any local attestation or clock transition requires a newly signed normal
   // account cycle under the lease. Do not reuse this read-only wait receipt.
   this.q102HourlyWait=undefined;
  }
  prepared??=await this.prepareFlatMarketDecision();
  const noWork=await this.verifyNoWorkWithoutLease(prepared);
  if(noWork instanceof V4NativeHypeTickUnavailable)throw noWork;
  if(noWork)return idleResult(this.now());
  const result=await this.runWithAccountLease(prepared);
  if(!("prepareMarketFor" in result))return result;
  // Existing exposure is protected first. Fetch signals after releasing the
  // lease, then re-acquire and reconcile only if there is a possible entry.
  const deferred=await this.prepareMarketDecision(result.prepareMarketFor);
  const unavailable=this.unavailableDecision(deferred);
  if(unavailable)return unavailable;
  if(deferred.kind!=="READY")throw Error("V4_DECISION_PREPARATION_INVALID");
  const {document,version}=this.deps.store.readVersioned();
  const now=this.now(),count=deferred.decision.candidateCount;
  if(!sameVersion(deferred.version,version))return entryBlocked(now,"V4_ENTRY_STATE_CHANGED_REPREPARE",count);
  if(!deferred.decision.candidates.length)return idleResult(now);
  if(!deferred.decision.candidates.some(candidate=>entryIsFresh(candidate.eligibleEntryTs,now)&&
     !document.state.legs[[candidate.symbol,candidate.route,candidate.effectiveSide,candidate.eligibleEntryTs].join(":")]))
   return {status:"observing",reason:"NO_FRESH_NON_DUPLICATE_CANDIDATE",eventTs:now,candidateCount:count,orderEnabled:false};
  const retried=await this.runWithAccountLease(deferred);
  if("prepareMarketFor" in retried)throw Error("V4_DECISION_PREPARATION_INVALID");
  return retried;
 }
 private unavailableDecision(prepared:V4PreparedDecision):V4TickResult|undefined{
  const now=this.now();
  if(prepared.kind==="FAILED"){
   const failure=classifyV4MarketDataReadFailure(new Error(prepared.reason),now,this.deps.store.read());
   return failure??{status:"observing",reason:"V4_MARKET_DATA_UNAVAILABLE:"+prepared.reason,
    eventTs:now,candidateCount:0,orderEnabled:false};
  }
  const {decision}=prepared;
  if(decision.orderEnabled!==false||decision.tradingMutation!==0||decision.realOrderEnabledV4!==0)
   throw Error("V4_CANDIDATE_SOURCE_UNTRUSTED");
  const reason=decision.errors.length?safeDecisionFailureReason(new Error(decision.errors.slice(0,3).join(";"))):
   !decisionIsFresh(decision,now)?"V4_DECISION_SNAPSHOT_STALE":undefined;
  if(reason)return {status:"observing",reason:"V4_MARKET_DATA_UNAVAILABLE:"+reason,
   eventTs:now,candidateCount:0,orderEnabled:false};
 }
 private async runWithAccountLease(prepared?:V4PreparedDecision):Promise<V4LeaseResult>{
  const at=this.now();
  // Cold replay and corruption recovery may be expensive. Finish before
  // acquiring the shared lease, then compare the verified version inside it.
  this.deps.store.read();
  const lease=await this.deps.accountLock.acquire("V12_V4_RUNNER");
  if(!lease)return {status:"locked",reason:"SHARED_ACCOUNT_LOCK_BUSY",eventTs:at,candidateCount:0,orderEnabled:false};
   let renewalError=false;
   const renewalTimer=setInterval(()=>{
    void lease.renew().catch(()=>{renewalError=true;});
   },lease.renewalIntervalMs);
   try{
    // Renew immediately so a lease acquired after a short-lived contention
    // window has a fresh deadline before signed reconciliation begins.
    await lease.renew();
    try{
     const result=await this.underLease(lease,prepared);
     if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
     return result;
    }catch(error){
     if(error instanceof AsterApiError&&!error.executionUnknown&&error.path!==undefined
        &&signedReconciliationGets.has(error.path)&&error.message.trim().toLowerCase()==="no agent found"){
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      // The outer runner treats an unproved signed snapshot as blocked, so it
      // keeps the previous completed tick and retries reconciliation, not a send.
      throw new Error("V4_SIGNED_ACCOUNT_READ_WINDOW_STALE",{cause:error});
     }
     if(error instanceof V4EntryTradeHistoryPending){
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      const doc=this.deps.store.read(),intent=doc.intents[error.clientOrderId];
      if(!intent||!["ACKNOWLEDGED","TERMINAL"].includes(intent.stage)||!isReconciliableV4EntryIntent(intent,doc))throw error;
      await lease.document();
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      const eventTs=this.now();
      if(!Number.isSafeInteger(intent.createdAt)||intent.createdAt<=0||intent.createdAt>eventTs)throw error;
      // The lookup confirmed execution before userTrades caught up. Keep the
      // reservation and protections intact and query the same ID next tick.
      const review=eventTs-intent.createdAt>=90_000;
      return {...entryBlocked(eventTs,review?"V4_ENTRY_TRADE_HISTORY_REVIEW_REQUIRED":"V4_ENTRY_TRADE_HISTORY_RETRY"),
       retryAfterMs:review?60_000:15_000};
     }
     if(error instanceof V4Q102HourWait){
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      await lease.document();
      const eventTs=this.now(),retryAfterMs=error.retryAt(eventTs);
      if(retryAfterMs===undefined)throw error;
    this.q102HourlyWait={error,version:this.deps.store.readVersioned().version};
      return {status:"blocked",reason:error.message,eventTs,candidateCount:0,orderEnabled:false,retryAfterMs};
     }
     // Retry only typed peer inventory failures. Never classify an order
     // submission, a duplicate process or a release mismatch by loose text.
     const missingPeer=error instanceof MissingV4Peer?error.kind:undefined;
     const stalePeer=error instanceof V4StalePeerOwnerSnapshot&&error.peer!=="V12"?error.peer:undefined;
     if(stalePeer||missingPeer){
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      const store=this.deps.store,{document,version}=store.readVersioned();
      const flat=canProveFlatV4(document,true);
      const started=this.now();
      if(!flat){
       if(!Object.values(document.state.legs).some(l=>l.status==="OPEN"&&l.qty>0))throw error;
       await lease.document();
       const positions=await this.deps.client.getPositions();
       const orders=await this.deps.client.getOpenOrders();
       if(!verifyV4ProtectedPeerWait(document,positions,orders))throw error;
      }
      const registry=await readStrictFlatRegistry(this.deps.pendingRegistryPath,this.now()).catch(()=>undefined);
      await lease.document();
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      const eventTs=this.now();
      if(eventTs<started||eventTs-started>V4_SIGNED_ACCOUNT_MAX_AGE_MS||
         !registry||eventTs<registry.registry.updatedAt||eventTs-registry.registry.updatedAt>V4_SIGNED_ACCOUNT_MAX_AGE_MS||
         !sameVersion(version,store.readVersioned().version))throw error;
      // The stale snapshot never reaches accounting or order admission. A flat V4
      // can discard it, release the shared lease, and retry from fresh signed GETs.
      const reason=missingPeer?"V4_PEER_OFFLINE_RETRY:"+missingPeer:"V4_STALE_PEER_SNAPSHOT_RETRY:"+stalePeer;
      return {...entryBlocked(eventTs,flat?reason:"V4_PROTECTED_WAIT:"+reason),retryAfterMs:flat?30000:15000};
     }
     if(error instanceof V4PeerReconciliationPending||error instanceof V4UnownedVenueExposure){
      if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
      await lease.document();
      // The peer must reconcile its own state. The next tick reads a new signed
      // account snapshot, and no incomplete mark reaches entry admission.
      return entryBlocked(this.now(),error.message);
     }
     if(!(error instanceof V4ConfirmedPeerSettlementPending))throw error;
     if(renewalError)throw Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED");
     return {status:"blocked",reason:"V4_Q102_CONFIRMED_STOP_WAITING_FOR_LEDGER",eventTs:this.now(),
      candidateCount:0,orderEnabled:false};
    }
   }finally{
    clearInterval(renewalTimer);
    await lease.release();
   }
 }
 private abandonPreparedEntry(cid:string){
  const at=this.now(),doc=this.deps.store.read(),intent=doc.intents[cid];
  if(!intent||intent.action!=="ENTRY"||intent.stage!=="PREPARED")return;
  const leg=doc.state.legs[intent.legId];
  if(!leg||leg.qty>0)throw Error("V4_PREPARED_ENTRY_STATE_CONFLICT:"+cid);
  let next=doc;
  if(leg.status==="PENDING_ENTRY")next={...next,state:applyProductionEvent(next.state,{type:"ENTRY_TERMINAL",eventId:"recovery-unsent-entry:"+cid,ts:at,id:leg.id})};
  next=advanceV4Intent(next,cid,"TERMINAL",at);
  this.deps.store.commit(doc.revision,next);
  this.commitProtection(intent.legId,"CLOSED",0);
 }
 private async ensureResidentProtection(legId:string,dispatcher:V4DurableOrderDispatcher,cycle:V4OrderCycle):Promise<boolean>{
  const d=this.deps;let doc=d.store.read(),leg=doc.state.legs[legId];
  if(!leg||leg.qty<=0||leg.status==="CLOSED"||leg.status==="CANCELLED")return true;
  if(!(leg.entryNotional>0)||!(leg.entryAtr&&leg.entryAtr>0))throw Error("V4_PROTECTION_RECOVERY_ENTRY_EVIDENCE_MISSING:"+legId);
  const average=leg.entryNotional/leg.qty;
  const approvedRaw=await d.requiredResidentStop({route:leg.candidate.route,symbol:leg.candidate.symbol,side:leg.candidate.effectiveSide,entryPrice:average,atr14:leg.entryAtr});
  const policyRaw=desiredV4FourRuleStop({route:leg.candidate.route,side:leg.candidate.effectiveSide,
   fill:average,state:leg.fourRuleState??createV4FourRuleState()});
  if(policyRaw!==undefined&&leg.candidate.effectiveSide==="LONG"&&policyRaw<approvedRaw)
   throw Error("V4_FOUR_RULE_STOP_LOOSENS_APPROVED_PROTECTION:"+legId);
  const raw=policyRaw===undefined?approvedRaw:policyRaw;
  if(!(raw>0)||!Number.isFinite(raw)||(leg.candidate.effectiveSide==="LONG"?raw>=average:raw<=average))throw Error("V4_PROTECTION_RECOVERY_STOP_INVALID:"+legId);
  const normalized=await d.adapter.normalizeStopPrice(leg.candidate.symbol,raw),desired=normalized.price;
  if(!(desired>0)||!Number.isFinite(desired))throw Error("V4_PROTECTION_RECOVERY_STOP_NORMALIZATION_INVALID:"+legId);
  const stopIntents=Object.values(doc.intents).filter(i=>i.legId===legId&&i.action==="STOP");
  let open=await d.client.getOpenOrders(leg.candidate.symbol);
  for(const intent of stopIntents.filter(i=>open.some(o=>o.clientOrderId===i.clientOrderId))){
   await dispatcher.reconcile(intent.clientOrderId,this.now());
  }
  doc=d.store.read();leg=doc.state.legs[legId];
  const same=Object.values(doc.state.legs).filter(l=>l.qty>0&&l.candidate.symbol===leg.candidate.symbol);
  const sides=new Set(same.map(l=>l.candidate.effectiveSide));
  if(sides.size!==1)throw Error("V4_PROTECTION_RECOVERY_OPPOSING_VIRTUAL_LEGS:"+leg.candidate.symbol);
  const expected=same.reduce((n,l)=>n+l.qty*(l.candidate.effectiveSide==="LONG"?1:-1),0);
  const positions=await d.client.getPositions(leg.candidate.symbol);
  const actual=positions.filter(p=>String(p.symbol).toUpperCase()===leg.candidate.symbol).reduce((n,p)=>n+Number(p.positionAmt),0);
  if(!Number.isFinite(actual)||Math.abs(actual-expected)>Math.max(1e-8,Math.abs(expected)*1e-7)){
   for(const intent of Object.values(doc.intents).filter(i=>i.legId===legId&&["STOP","TAKE_PROFIT","EXIT"].includes(i.action)&&i.stage!=="PREPARED")){
    const proof=await dispatcher.reconcile(intent.clientOrderId,this.now());
    if(proof&&["FILLED","PARTIALLY_FILLED"].includes(String(proof.status).toUpperCase()))return false;
   }
   throw Error("V4_PROTECTION_RECOVERY_VENUE_QTY_DRIFT:"+leg.candidate.symbol);
  }
  open=await d.client.getOpenOrders(leg.candidate.symbol);
  const active=Object.values(doc.intents).filter(i=>i.legId===legId&&i.action==="STOP"&&open.some(o=>o.clientOrderId===i.clientOrderId));
  const matches=active.filter(i=>{
   const o=open.find(x=>x.clientOrderId===i.clientOrderId)!;const c=i.command as V4DurableOrderCommand|undefined;
   const remaining=Number(o.origQty)-Number(o.executedQty);
   return c&&o.type==="STOP_MARKET"&&o.reduceOnly===true&&String(o.status).toUpperCase()==="NEW"&&
    Math.abs(Number(o.stopPrice)-desired)<=Math.max(1e-12,desired*1e-10)&&
    Math.abs(remaining-leg.qty)<=Math.max(1e-8,leg.qty*1e-7)&&
    Math.abs(c.price-desired)<=Math.max(1e-12,desired*1e-10)&&
    Math.abs(c.quantity-leg.qty)<=Math.max(1e-8,leg.qty*1e-7);
  });
  let targetCid:string;
  if(matches.length){
   if(matches.length!==1)throw Error("V4_PROTECTION_RECOVERY_DUPLICATE_MATCHING_STOPS:"+legId);
   targetCid=matches[0].clientOrderId;
  }else{
   const sequence=Object.values(doc.intents).filter(i=>i.legId===legId&&i.action==="STOP").reduce((n,i)=>Math.max(n,i.sequence+1),0);
   const command:V4DurableOrderCommand={legId,action:"STOP",sequence,symbol:leg.candidate.symbol,positionSide:leg.candidate.effectiveSide,quantity:leg.qty,price:desired,signalTs:leg.entryTs};
   await d.assertAuthority(command);
   targetCid=dispatcher.prepare(command,this.now());
   this.commitProtection(legId,"STOP_SENT_UNKNOWN",0,targetCid);
   const intent=d.store.read().intents[targetCid];
   let proof;
   if(intent.stage==="PREPARED"){await dispatcher.submit(targetCid,this.now());proof=await dispatcher.reconcile(targetCid,this.now());}
   else proof=await dispatcher.recoverReductionSameId(targetCid,this.now());
   if(!proof)proof=await dispatcher.recoverReductionSameId(targetCid,this.now());
   if(!proof)throw Error("V4_PROTECTION_RECOVERY_READBACK_MISSING:"+targetCid);
   if(["FILLED","PARTIALLY_FILLED"].includes(String(proof.status).toUpperCase()))return false;
   const remaining=Number(proof.quantity)-Number(proof.executedQuantity);
   if(proof.type!=="STOP_MARKET"||proof.reduceOnly!==true||String(proof.status).toUpperCase()!=="NEW"||
    Math.abs(remaining-leg.qty)>Math.max(1e-8,leg.qty*1e-7)||
    Math.abs(Number(proof.stopPrice)-desired)>Math.max(1e-12,desired*1e-10))throw Error("V4_PROTECTION_RECOVERY_CONFIRMATION_INVALID:"+targetCid);
  }
  const protection=doc.protections[legId];
  if(protection?.phase!=="STOP_CONFIRMED"||protection.protectedQty!==leg.qty||protection.stopClientOrderId!==targetCid){
   this.commitProtection(legId,"STOP_CONFIRMED",leg.qty,targetCid);
  }
  const confirmed=await d.client.getOpenOrders(leg.candidate.symbol);
  if(!confirmed.some(o=>o.clientOrderId===targetCid))throw Error("V4_PROTECTION_RECOVERY_CONFIRMED_STOP_NOT_OPEN:"+targetCid);
  const old=Object.values(d.store.read().intents).filter(i=>i.legId===legId&&i.action==="STOP"&&i.clientOrderId!==targetCid&&confirmed.some(o=>o.clientOrderId===i.clientOrderId));
  for(const intent of old)await d.adapter.cancel(intent.clientOrderId);
  if(old.length){
   const readback=await d.client.getOpenOrders(leg.candidate.symbol);
   if(old.some(i=>readback.some(o=>o.clientOrderId===i.clientOrderId))||!readback.some(o=>o.clientOrderId===targetCid))throw Error("V4_PROTECTION_RECOVERY_SUPERSEDE_NOT_CONFIRMED:"+legId);
  }
  return true;
 }
 private async reconcileEntriesAndProtection(dispatcher:V4DurableOrderDispatcher,cycle:V4OrderCycle){
  const d=this.deps;
  // Resume a crash between the atomic local rejection and shared release.
  const rejectionDocument=d.store.read();
  const rejected=Object.keys(rejectionDocument.intents).filter(cid=>isV4LocalEntryRejection(rejectionDocument,cid));
  if(rejected.length){
   const registry=await readPendingExposureRegistry(d.pendingRegistryPath);
   for(const cid of rejected)if(registry.entries.some(row=>row.reservationId===cid&&row.status!=="RELEASED"))
    await cycle.reservations.synchronize(cid);
  }
  const snapshotDocument=d.store.read();
  for(const snapshot of Object.values(snapshotDocument.intents).filter(i=>isReconciliableV4EntryIntent(i,snapshotDocument))){
   let intent=d.store.read().intents[snapshot.clientOrderId];
   if(intent.stage==="PREPARED"){this.abandonPreparedEntry(intent.clientOrderId);continue;}
   const currentProtection=d.store.read().protections[intent.legId];
   if(!currentProtection||currentProtection.phase==="ENTRY_PREPARED")this.commitProtection(intent.legId,"ENTRY_SENT",0);
   const proof=await dispatcher.reconcile(intent.clientOrderId,this.now());
   if(!proof)throw Error("V4_ENTRY_ORDER_ID_UNRESOLVED:"+intent.clientOrderId);
   await cycle.reconcileEntry(intent.clientOrderId,this.now());
   const leg=d.store.read().state.legs[intent.legId];
   if(!leg)throw Error("V4_ENTRY_RECOVERY_LEG_MISSING:"+intent.legId);
   if(leg.status==="CANCELLED"){this.commitProtection(leg.id,"CLOSED",0);continue;}
   if(leg.qty<=0)continue;
   const terminal=["FILLED","CANCELED","EXPIRED","REJECTED"].includes(String(proof.status).toUpperCase());
   this.commitProtection(leg.id,terminal?"ENTRY_FILLED_STOP_PENDING":"ENTRY_PARTIALLY_FILLED",0);
   await this.ensureResidentProtection(leg.id,dispatcher,cycle);
  }
 }
 private async reconcileReductions(dispatcher:V4DurableOrderDispatcher,cycle:V4OrderCycle){
  const d=this.deps;
  for(const snapshot of Object.values(d.store.read().intents).filter(i=>i.action!=="ENTRY"&&i.stage!=="TERMINAL")){
   let intent=d.store.read().intents[snapshot.clientOrderId];
   let proof;
   if(intent.stage==="PREPARED"){await dispatcher.submit(intent.clientOrderId,this.now());proof=await dispatcher.reconcile(intent.clientOrderId,this.now());}
   else proof=await dispatcher.reconcile(intent.clientOrderId,this.now());
   if(!proof&&intent.stage!=="TERMINAL")proof=await dispatcher.recoverReductionSameId(intent.clientOrderId,this.now());
   if(!proof)continue;
   if(["FILLED","PARTIALLY_FILLED"].includes(String(proof.status).toUpperCase())){
    const before=d.store.read().state.legs[intent.legId];
    if(before&&before.qty>0&&before.status==="OPEN")this.commitProtection(intent.legId,"EXIT_PENDING",before.qty,d.store.read().protections[intent.legId]?.stopClientOrderId);
    await cycle.reconcileExit(intent.clientOrderId,this.now(),this.now());
    const after=d.store.read().state.legs[intent.legId];
    if(after?.status==="CLOSED"||after?.qty===0)this.commitProtection(intent.legId,"CLOSED",0);
   }
  }
 }
 private async readPeerInventory(){
  try{return await this.deps.fetchPeers();}
  catch(error){
   const match=error instanceof Error&&/^V4_PEER_CURRENT_SERVICE_NOT_UNIQUE:(Q102|IDLE|FET|RESIDUAL|HYPE_LONG|PENGU|V52):0$/.exec(error.message);
   if(match)throw new MissingV4Peer(match[1],match[0]);
   throw error;
  }
 }
 private async refreshSignedAccountLedger(retireCompletedStops=true):Promise<ReconciledAccount|null>{
  const d=this.deps;
  const baseline=d.store.readVersioned();
  let captured:number[]=[];
  const signed=async<T>(read:()=>Promise<T>):Promise<T>=>{
   const value=await read();captured.push(this.now());return value;
  };
  const readAccount=async()=>{
   captured=[];
   // Let the signed reads and registry finish even if peer discovery fails
   // first. A simultaneous venue/registry error must not turn into a peer wait.
   const result=await Promise.all([
    signed(()=>d.client.getPositions()),signed(()=>d.client.getOpenOrders()),signed(()=>d.client.getBalances()),
    this.readPeerInventory().then(value=>({ok:true as const,value}),error=>({ok:false as const,error})),
    readPendingExposureRegistry(d.pendingRegistryPath),
   ]);
   const [positions,orders,balances,peers,registry]=result;
   if(!peers.ok)throw peers.error;
   return [positions,orders,balances,peers.value,registry] as const;
  };
  let [positions,openOrders,balances,peers,registry]=await readAccount();
  // After a crash between signed EXIT fill and STOP cancellation, retire only
  // the proven CLOSED leg's reduce-only STOP while preserving all surviving
  // same-symbol virtual legs and their independently verified STOPs.
  if(!sameVersion(baseline.version,d.store.readVersioned().version))throw Error("V4_SIGNED_ACCOUNT_STATE_CHANGED");
  const toRetire=planV4RetiredStops({state:baseline.document.state,
   intents:baseline.document.intents,openOrders,positions});
  if(toRetire.length){
   if(!retireCompletedStops)return null;
   for(const cid of toRetire)await d.adapter.cancel(cid);
   const refreshed=await readAccount();
   [positions,openOrders,balances,peers,registry]=refreshed;
   if(toRetire.some(cid=>openOrders.some(o=>o.clientOrderId===cid)))
    throw Error("V4_RETIRED_STOP_CANCEL_NOT_CONFIRMED");
  }
  // Account reads can be delayed by the shared Aster rate budget. Refresh the
  // peer systemd/state attestation immediately before the signed account mark
  // so a valid peer is not rejected only because the earlier concurrent read
  // completed more than the 15-second observation window ago. This does not
  // relax the freshness gate: the refreshed attestation must still be active,
  // exact-SHA, and fresh when v4PeerOwners validates it.
  peers=await this.readPeerInventory();
  const usdt=balances.find(b=>b.asset==="USDT");
  const walletUsd=Number(usdt?.balance);
  let unrealizedUsd=0;
  if(positions.some(p=>typeof p.positionAmt!=="string"||!p.positionAmt.trim()||!Number.isFinite(Number(p.positionAmt)))||
     openOrders.some(o=>!o.symbol||!o.clientOrderId))throw Error("V4_SIGNED_ACCOUNT_INVENTORY_INVALID");
  for(const p of positions)if(Math.abs(Number(p.positionAmt))>1e-12){
   const pnl=p.unRealizedProfit??p.unrealizedProfit;
   if(pnl===undefined||!Number.isFinite(Number(pnl)))throw Error("V4_SIGNED_UNREALIZED_PNL_REQUIRED");
   unrealizedUsd+=Number(pnl);
  }
  const equityUsd=walletUsd+unrealizedUsd;
  if(!(equityUsd>0)||!Number.isFinite(Number(usdt?.availableBalance)))
   throw Error("V4_SIGNED_USDT_ACCOUNT_UNAVAILABLE");
  const signedCapturedAt=Math.min(...captured);
  const q102HeldProof=captured.length===3?await collectNativeFreshQ102Held({source:peers.find(p=>p.kind==="Q102"),
   mode:d.peerLineageMode,positions,orders:openOrders,capturedAt:signedCapturedAt,clock:()=>this.now()}):undefined;
  const observedAt=this.now();
  if(captured.length!==3||signedCapturedAt>observedAt||observedAt-signedCapturedAt>V4_SIGNED_ACCOUNT_MAX_AGE_MS)
   throw Error("V4_SIGNED_ACCOUNT_READ_WINDOW_STALE");
  const mark:V4SignedMark={capturedAt:signedCapturedAt,equityUsd,
   positions:positions.map(p=>({symbol:String(p.symbol).toUpperCase(),
    quantity:Number(p.positionAmt),markPrice:Number(p.markPrice)}))};
  verifyV4NativeHypePeerStop(peers,openOrders);
  if(!sameVersion(baseline.version,d.store.readVersioned().version))throw Error("V4_SIGNED_ACCOUNT_STATE_CHANGED");
  if(q102HeldProof&&q102HeldProof.kind!=="Q102_HELD_STOP_VERIFIED"){
   const doc=baseline.document;
   const held=v4PeerOwners(peers,doc.releaseSha,observedAt,d.peerLineageMode,q102HeldProof,signedCapturedAt,true);
   if(!canV4WaitForProtectedQ102(doc,{owners:held,venueOpenOrderCount:openOrders.length,
      venuePositionCount:positions.filter(p=>Number(p.positionAmt)!==0).length,registry,observedAt}))throw Error("STALE_PEER_OWNER_SNAPSHOT");
   // A wait result cannot mark the account, admit an entry, or alter peer protection.
   throw new V4Q102HourWait(q102HeldProof.waitUntil,q102HeldProof);
  }
  const base=baseline.document;
  let accountMark:ReturnType<typeof buildV4AccountMark>;
  try{
   accountMark=buildV4AccountMark({sources:peers,venue:mark,
    registry:v4PeerPendingRegistry(registry,base,openOrders),state:base.state,expectedPeerSha:base.releaseSha,now:observedAt,
    eventId:"signed-account:"+observedAt,peerLineageMode:d.peerLineageMode,q102HeldProof});
  }catch(error){
   // Reconciliation waits are safe only with a flat V4 journal, no open orders,
   // and a stable reservation registry. No incomplete mark reaches entry.
   if(!(error instanceof Error)||error.message!=="VENUE_POSITION_OWNER_COUNT_MISMATCH"||
      d.peerLineageMode!=="ATTEST_EACH_PEER"||openOrders.length||
      registry.entries.some(e=>e.status!=="RELEASED")||!canProveFlatV4(base,true))throw error;
   const before=await readStrictFlatRegistry(d.pendingRegistryPath,observedAt).catch(()=>undefined);
   if(!before)throw error;
   const owners=v4PeerOwners(peers,base.releaseSha,observedAt,d.peerLineageMode);
   const q=peers.find(p=>p.kind==="Q102");
   const unowned=positions.some(p=>Number(p.positionAmt)!==0);
   if(unowned){
    if(owners.length!==0)throw error;
   }else if(owners.length!==1||owners[0].owner!=="Q102"||!q||
      !(await readV4SettledQ102Stop({now:observedAt,soleOwner:owners[0],peer:q,
       readOrder:(symbol,cid)=>d.client.getOrder(symbol,cid)})))throw error;
   const finished=this.now();
   const after=await readStrictFlatRegistry(d.pendingRegistryPath,finished).catch(()=>undefined);
   if(!after||before.identity!==after.identity||before.bytes!==after.bytes||finished<observedAt||
      finished-signedCapturedAt>V4_SIGNED_ACCOUNT_MAX_AGE_MS||
      (!unowned&&(!q?.service||finished-q.service.observedAt>15000))||
      !sameVersion(baseline.version,d.store.readVersioned().version))throw error;
   if(unowned)throw new V4UnownedVenueExposure("V4_UNOWNED_VENUE_EXPOSURE_WAIT");
   throw new V4ConfirmedPeerSettlementPending();
  }
  const state=applyProductionEvent(base.state,Object.assign(accountMark.event,{signedCapturedAt}));
  if(state!==base.state)d.store.commit(base.revision,{...base,state});
  const current=d.store.readVersioned();
  // Each virtual leg must own exactly one signed Aster resident STOP. Merely
  // finding one symbol-level aggregate STOP misses unprotected sub-legs.
  verifyV4ResidentStops(current.document.state,current.document.intents,openOrders);
  return {version:current.version,orders:openOrders};
 }
 private async underLease(lease:AccountLockHandle,prepared?:V4PreparedDecision):Promise<V4LeaseResult>{
  const at=this.now(), d=this.deps;
  const startingVersion=d.store.readVersioned().version;
  const reserv=new V4SharedReservations(d.store,lease,d.pendingRegistryPath,this.now);
  const dispatcher=new V4DurableOrderDispatcher(d.store,createV4AsterOrderGateway(d.adapter),{
   ...bindV4SharedDispatchGuards(reserv,d.assertAuthority),
   staleEntryAt:command=>{
    const now=this.now();
    return entryIsFresh(command.signalTs,now)?undefined:now;
   },
  });
  const cycle=new V4OrderCycle(d.store,dispatcher,reserv,d.client);
  // Protection recovery runs before ordinary account/market reads. A newly
  // reconciled ENTRY fill is never allowed to reach signal processing without
  // first attempting to establish its resident STOP.
  await this.reconcileEntriesAndProtection(dispatcher,cycle);
  // Funding for an in-flight or stop-closed position must be signed and
  // journalled before applying a venue close to the virtual owner.
  const beforeFunding=d.store.readVersioned().version;
  try {
   await cycle.reconcileFundingUpTo(this.now());
  } catch(error) {
   if(error instanceof Error&&error.message==="V4_FUNDING_LEDGER_CHANGED")
    return entryBlocked(this.now(),"V4_FUNDING_LEDGER_RETRY");
   throw error;
  }
  const afterFunding=d.store.readVersioned().version;
  await this.reconcileReductions(dispatcher,cycle);
  // A partial ENTRY may have accumulated additional fills while reduction
  // reconciliation was running. Re-evaluate exact STOP quantity/trigger.
  await this.reconcileEntriesAndProtection(dispatcher,cycle);
  const beforeSignedRead=d.store.readVersioned().version;
  const account=await this.refreshSignedAccountLedger();
  if(!account)throw Error("V4_SIGNED_ACCOUNT_RECONCILIATION_REQUIRED");
  const exit=await this.processExitBars(dispatcher,cycle);
  if(exit)return exit;
  const {document:afterExit,version:afterExitVersion}=d.store.readVersioned();
  if(hasUnresolvedV4EntryLifecycle(afterExit))
   return {status:"blocked",reason:"V4_ENTRY_RECONCILIATION_REQUIRED",eventTs:this.now(),candidateCount:0,orderEnabled:false};
  if(!prepared)return {prepareMarketFor:afterExitVersion};
  const unavailable=this.unavailableDecision(prepared);
  if(unavailable)return unavailable;
  if(prepared.kind!=="READY")throw Error("V4_DECISION_PREPARATION_INVALID");
  const decision=prepared.decision;
  const now=this.now();
  if(prepared.preparedAtMs>now||h2Boundary(prepared.preparedAtMs)!==h2Boundary(now))
   return {status:"observing",reason:"V4_MARKET_DATA_UNAVAILABLE:V4_PREPARED_DECISION_BOUNDARY_CHANGED",
    eventTs:now,candidateCount:decision.candidateCount,orderEnabled:false};
  if(!decision.candidates.length)
   return idleResult(now);
  // Funding can advance the journal on every held-position cycle. The signed
  // mark above already includes that interval. A change by any other
  // reconciliation step still requires preparing against the new book.
  if(!sameVersion(prepared.version,startingVersion)||!sameVersion(startingVersion,beforeFunding)||
     !sameVersion(afterFunding,beforeSignedRead)||
     !sameVersion(account.version,afterExitVersion))
   return entryBlocked(now,"V4_ENTRY_STATE_CHANGED_REPREPARE",decision.candidateCount);
  return await this.tryCandidate(decision,account,dispatcher,cycle);
 }
 private async processExitBars(dispatcher:V4DurableOrderDispatcher,cycle:V4OrderCycle):Promise<V4TickResult|null>{
  const d=this.deps;
  const opens=Object.values(d.store.read().state.legs)
   .filter(l=>l.status==="OPEN"&&l.qty>0);
  for(const old of opens){
   const operatorExit=d.operatorExitLegIds?.has(old.id)===true;
   if(!operatorExit&&!old.plannedExit){
   const spec=productionExitSpec(old.candidate.route);
   const window=v4ExitFeedWindow(old.entryTs,spec.hours,this.now());
   const feed=await d.fetchExitFeed(old.candidate.symbol,window.fromTs,window.untilTs);
    const current=d.store.read(),updated=appendV4ClosedExitBars(current.state,old.id,feed,this.now());
    if(updated!==current.state)d.store.commit(current.revision,{...current,state:updated});
    const afterPolicy=d.store.read().state.legs[old.id];
    if(afterPolicy&&afterPolicy.status==="OPEN"&&!afterPolicy.plannedExit)
     await this.ensureResidentProtection(old.id,dispatcher,cycle);
   }
   const leg=d.store.read().state.legs[old.id];
   if(!leg.plannedExit&&!operatorExit)continue;
   const at=this.now();
   if(!operatorExit&&leg.plannedExit&&at-leg.plannedExit.exitTs>15*60000)
    throw Error("V4_STALE_EXIT_DECISION_REQUIRES_REVIEW:"+old.id);
   if(operatorExit){
    if(!d.authorizeOperatorExit)throw Error("V4_OPERATOR_EXIT_AUTHORIZATION_MISSING");
    await d.authorizeOperatorExit({legId:leg.id,symbol:leg.candidate.symbol,
     positionSide:leg.candidate.effectiveSide,quantity:leg.qty,plannedExit:leg.plannedExit});
   }
   const same=Object.values(d.store.read().state.legs)
    .filter(l=>l.candidate.symbol===leg.candidate.symbol&&l.qty>0);
   if(same.some(x=>x.candidate.effectiveSide!==leg.candidate.effectiveSide))
    throw Error("V4_SHARED_SYMBOL_OPPOSING_EXIT_NOT_CERTIFIED");
   // Other legs keep independent exact stop order ownership throughout.
   // Broker one-way-mode signed quantity is verified again after the
   // current leg has fully filled and its own stop is removed.
   const price=await d.referencePrice(leg.candidate.symbol);
   const cmd:V4DurableOrderCommand={legId:leg.id,action:"EXIT",sequence:0,
    symbol:leg.candidate.symbol,positionSide:leg.candidate.effectiveSide,
    quantity:leg.qty,price,signalTs:leg.entryTs};
   await d.assertAuthority(cmd);
   this.commitEvent({type:"EXIT_REQUEST",eventId:"route-exit:"+leg.id,ts:at,id:leg.id,qty:leg.qty});
   this.commitProtection(leg.id,"EXIT_PENDING",leg.qty,d.store.read().protections[leg.id]?.stopClientOrderId);
   const cid=dispatcher.prepare(cmd,this.now());
   await dispatcher.submit(cid,this.now());
   await cycle.reconcileExit(cid,this.now(),this.now());
   if(d.store.read().state.legs[leg.id].qty>1e-10)
    throw Error("V4_EXIT_RESIDUAL_POSITION_REQUIRES_REVIEW");
   const after=d.store.read();
   // Never cancel protection based only on an EXIT ACK or a local fill ledger.
   // Reconcile the actual net position and all surviving same-symbol STOPs
   // *before* retiring this leg's STOP, under the account lease.
   const otherRemaining=Object.values(after.state.legs).filter(l=>l.qty>0&&
    l.candidate.symbol===leg.candidate.symbol);
   const expected=otherRemaining.reduce((sum,l)=>sum+l.qty*
    (l.candidate.effectiveSide==="LONG"?1:-1),0);
   const assertNet=(positions:Awaited<ReturnType<typeof d.client.getPositions>>)=>{
    const actual=positions.filter(p=>p.symbol===leg.candidate.symbol)
     .reduce((sum,p)=>sum+Number(p.positionAmt),0);
    if(!Number.isFinite(actual)||Math.abs(expected-actual)>Math.max(1e-8,Math.abs(expected)*1e-7))
     throw Error("V4_SHARED_SYMBOL_EXIT_VENUE_QTY_DRIFT");
   };
   const [beforePositions,beforeOrders]=await Promise.all([
    d.client.getPositions(),d.client.getOpenOrders()]);
   assertNet(beforePositions);
   const activeStops=Object.values(after.intents).filter(i=>i.legId===leg.id&&i.action==="STOP"&&
    beforeOrders.some(o=>o.clientOrderId===i.clientOrderId));
   if(activeStops.length>1)throw Error("V4_COMPLETED_EXIT_STOP_IDENTITY_UNCERTAIN");
   const stopCid=activeStops[0]?.clientOrderId??after.protections[leg.id]?.stopClientOrderId;
   if(!stopCid)throw Error("V4_COMPLETED_EXIT_STOP_IDENTITY_UNCERTAIN");
   if(activeStops.length===0){
    const proof=await d.client.getOrder(leg.candidate.symbol,stopCid);
    attestV4CompletedExitMissingStop({state:after.state,intents:after.intents,legId:leg.id,stopClientOrderId:stopCid,proof});
   }
   const pendingRetire=planV4RetiredStops({state:after.state,intents:after.intents,
    openOrders:beforeOrders,positions:beforePositions});
   if(beforeOrders.some(o=>o.clientOrderId===stopCid)){
    if(!pendingRetire.includes(stopCid))throw Error("V4_EXIT_STOP_RETIREMENT_NOT_ATTESTED");
    await d.adapter.cancel(stopCid);
   }
   // A missing retired STOP is safe only after verifying that all surviving
   // legs are still protected and the exchange net position is unchanged.
   const [venuePositions,readbackOrders]=await Promise.all([
    d.client.getPositions(),d.client.getOpenOrders()]);
   if(readbackOrders.some(o=>o.clientOrderId===stopCid))
    throw Error("V4_RESIDENT_STOP_CANCEL_NOT_CONFIRMED");
   assertNet(venuePositions);
   verifyV4ResidentStops(after.state,after.intents,readbackOrders);
   this.commitProtection(leg.id,"CLOSED",0);
   return {status:"exited",reason:"ROUTE_EXIT_SIGNED_FILL_AND_STOP_REMOVED",
    eventTs:this.now(),candidateCount:0,orderEnabled:true};
  }
  return null;
 }
 private async tryCandidate(decision:V4LiveDecisionSnapshot,account:ReconciledAccount,dispatcher:V4DurableOrderDispatcher,
  cycle:V4OrderCycle):Promise<V4TickResult>{
  const d=this.deps,now=this.now();
  // Existing positions are reconciled and exited before this point. These
  // global controls gate new ENTRY only and therefore never strand protection.
  const blocked=(reason:string):V4TickResult=>({status:"blocked",reason,eventTs:this.now(),
   candidateCount:decision.candidateCount,orderEnabled:false});
  const checkEntrySafety=async()=>{
   try{await d.assertEntrySafety();}
   catch(error){
    if(!(error instanceof SharedKillSwitchActiveError)&&!(error instanceof V4EntrySafetyBlock))throw error;
    return blocked(error.message);
   }
  };
  const safetyBlock=await checkEntrySafety();
  if(safetyBlock)return safetyBlock;
  // The selected R21 source can enter the normal decision pipeline for
  // qualification, but the old 41-route certificate or canary cannot
  // grant it order authority. Keep both new and legacy entries closed
  // for this selected release until exact new-route certification exists.
  if(decision.adoptedR21||decision.candidates.some(c=>isAdoptedR21Route(c.route)))return {status:"blocked",reason:"R21_EXACT_NEW_ROUTE_CERT_REQUIRED",eventTs:now,candidateCount:decision.candidateCount,orderEnabled:false};
  // This is a source-level *independent* proof, not the shadow boolean.
  await d.assertSourceParity(decision);
  const executionReview=d.store.read().state.executionReview;
  if(executionReview)return {status:"blocked",reason:"V4_EXECUTION_REVIEW_REQUIRED:"+executionReview,
   eventTs:this.now(),candidateCount:decision.candidateCount,orderEnabled:false};
  // A Production canary is deliberately one-entry-only. Historical durable
  // ENTRY intents remain the consumption marker even after the canary closes.
  if(d.canaryEntry&&Object.values(d.store.read().intents).some(i=>i.action==="ENTRY"))
   return {status:"blocked",reason:"PRODUCTION_CANARY_ALREADY_CONSUMED",
    eventTs:this.now(),candidateCount:decision.candidateCount,orderEnabled:false};
  const ranked=[...decision.candidates].sort((a,b)=>a.rank-b.rank||
   a.eligibleEntryTs-b.eligibleEntryTs||a.symbol.localeCompare(b.symbol));
  for(const candidate of ranked){
   if(!entryIsFresh(candidate.eligibleEntryTs,now))continue;
   const legId=[candidate.symbol,candidate.route,candidate.effectiveSide,candidate.eligibleEntryTs].join(":");
   const observed=d.store.readVersioned();
   if(!sameVersion(account.version,observed.version))return blocked("V4_ENTRY_STATE_CHANGED_REPREPARE");
   if(observed.document.state.legs[legId])continue;
   const key=[candidate.symbol,candidate.route,candidate.effectiveSide,candidate.eligibleEntryTs].join("|");
   const atr14=decision.entryAtrByCandidate[key];
   if(!(atr14>0)||!Number.isFinite(atr14))throw Error("V4_ENTRY_ATR_SOURCE_MISSING:"+key);
   const price=await d.referencePrice(candidate.symbol);
   const min=await d.minimumVenueOrderNotional(candidate.symbol,price);
   if(!(price>0)||!(min>0))throw Error("V4_LIVE_QUOTE_OR_MINIMUM_INVALID");
   const stop=await d.requiredResidentStop({route:candidate.route,symbol:candidate.symbol,
    side:candidate.effectiveSide,entryPrice:price,atr14});
   if(!Number.isFinite(stop)||!(stop>0)||
    (candidate.effectiveSide==="LONG"?stop>=price:stop<=price))
    throw Error("V4_RESIDENT_STOP_BLUEPRINT_INVALID");
   // Preparing prices/protection can outlive the signed mark. Renew the
   // existing lease and read the venue once before using equity for sizing.
   // STOP retirement belongs to the normal reconciliation path.
   const beforeSizing=d.store.readVersioned();
   if(!sameVersion(account.version,beforeSizing.version))return blocked("V4_ENTRY_STATE_CHANGED_REPREPARE");
   if(!hasFreshV4SharedAccountLedger(beforeSizing.document,this.now())){
    await cycle.reservations.assertAccountLease();
    if(!sameVersion(account.version,d.store.readVersioned().version))return blocked("V4_ENTRY_STATE_CHANGED_REPREPARE");
    const refreshed=await this.refreshSignedAccountLedger(false);
    if(!refreshed)return blocked("V4_ENTRY_RECONCILIATION_REQUIRED");
    account=refreshed;
    const refreshedSafetyBlock=await checkEntrySafety();
    if(refreshedSafetyBlock)return refreshedSafetyBlock;
    if(!hasFreshV4SharedAccountLedger(d.store.read(),this.now()))
     return blocked("V4_ENTRY_ACCOUNT_LEDGER_REFRESH_REQUIRED");
   }
   const observedAtMs=this.now();
   if(!entryIsFresh(candidate.eligibleEntryTs,observedAtMs))continue;
   const sizing=d.store.readVersioned();
   if(!sameVersion(account.version,sizing.version))return blocked("V4_ENTRY_STATE_CHANGED_REPREPARE");
   const doc=sizing.document,state=doc.state;
   // Existing V4 resident STOPs have already been verified by ID, side and
   // quantity. An extra order on the entry symbol or an orphan V4 order is
   // an unresolved ownership conflict, regardless of local position count.
   if(account.orders.some(order=>{
    const cid=order.clientOrderId;
    if(!cid)return true;
    if(order.symbol!==candidate.symbol&&!cid.startsWith("v12-v4-"))return false;
    const intent=doc.intents[cid],leg=intent&&state.legs[intent.legId];
    return !(intent?.action==="STOP"&&leg?.qty>0&&leg.candidate.symbol===order.symbol);
   }))return blocked("V4_ENTRY_SIGNED_ORDER_OWNERSHIP_UNRESOLVED");
   if(v4SharedReservationHeld(state))return blocked("V4_ENTRY_ADMISSION_HOLD:V4_SHARED_RESERVATION_HOLD");
   const baseInput={ts:candidate.eligibleEntryTs,
    observedAtMs,eventId:"reserve-live:"+legId,referencePrice:price,
    minimumOrderNotionalUsd:min,entryAtr:atr14,
    nativeExitEvidence:nativeEvidenceForProductionRoute(candidate.route),
    quantityNormalizer:d.quantityNormalizer};
   // The natural candidate must be admissible under ordinary strategy/risk rules.
   // Canary mode changes only size, never route eligibility or ownership rules.
   let ordinaryPlan:Awaited<ReturnType<typeof planProductionEntry>>;
   try{ordinaryPlan=await planProductionEntry(state,{candidate,...baseInput});}
   catch(error){
    const reason=error instanceof Error?error.message:String(error);
    if(!["ENTRY_LIVE_OBSERVATION_EXPIRED","COOLDOWN","OPPOSITE_SYMBOL_ACTIVE","PREEMPT_CLOSE_FILL_REQUIRED","RECOVERY_ROUTE_SLOT_OCCUPIED",
     "R21_SINGLE_SLOT_OCCUPIED","MIN_LIFT_BLOCKED","RECOVERY_FAMILY_GROSS_CAP","V12_GROSS_CAP","CRYPTO_GROSS_CAP","TOTAL_GROSS_CAP"].includes(reason))throw error;
    // This boundary precedes durable intent preparation and every order send.
    // A normal admission hold must not stop reconciliation of existing legs.
    return {status:"blocked",reason:"V4_ENTRY_ADMISSION_HOLD:"+reason,eventTs:this.now(),candidateCount:decision.candidateCount,orderEnabled:false};
   }
   let plan=ordinaryPlan;
   if(d.canaryEntry){
    if(min>d.canaryEntry.maxNotionalUsd+1e-8)
     throw Error("V4_CANARY_VENUE_MINIMUM_EXCEEDS_CAP");
    const minimumGross=min/state.equityUsd;
    if(!(minimumGross>0)||minimumGross>1)
     throw Error("V4_CANARY_MINIMUM_GROSS_INVALID");
    const canaryCandidate={...candidate,requestedGross:minimumGross};
    plan=await planProductionEntry(state,{candidate:canaryCandidate,...baseInput});
    if(plan.leg.reservationUsd>d.canaryEntry.maxNotionalUsd+1e-8)
     throw Error("V4_CANARY_RESERVATION_EXCEEDS_CAP");
   }
   const command:V4DurableOrderCommand={legId:plan.leg.id,action:"ENTRY",sequence:0,
    symbol:candidate.symbol,positionSide:candidate.effectiveSide,
    quantity:plan.leg.requestedQty,price,signalTs:candidate.eligibleEntryTs};
   await d.assertAuthority(command);
   const final=d.store.readVersioned(),sendAt=this.now();
   if(!entryIsFresh(candidate.eligibleEntryTs,sendAt)||!decisionIsFresh(decision,sendAt))
    return blocked("V4_ENTRY_CANDIDATE_EXPIRED");
   if(!sameVersion(sizing.version,final.version))return blocked("V4_ENTRY_STATE_CHANGED_REPREPARE");
   if(!hasFreshV4SharedAccountLedger(final.document,sendAt))
    return blocked("V4_ENTRY_ACCOUNT_LEDGER_REFRESH_REQUIRED");
   d.store.commit(final.document.revision,{...final.document,state:applyProductionEvent(final.document.state,plan)});
   this.commitProtection(plan.leg.id,"ENTRY_PREPARED",0);
   const cid=dispatcher.prepare(command,this.now());
   const submission=await dispatcher.submit(cid,this.now());
   if(isV4LocalEntryRejection(d.store.read(),cid)){
    await cycle.reservations.synchronize(cid);
    const slippage=isV4LocalSlippageRejection(d.store.read(),cid);
    return {status:slippage?"observing":"blocked",reason:slippage?"V4_ENTRY_SLIPPAGE_REJECTED":"V4_ENTRY_PRE_SUBMIT_REJECTED"+(submission&&"reason" in submission?":"+submission.reason:""),eventTs:this.now(),
     candidateCount:decision.candidateCount,orderEnabled:false};
   }
   this.commitProtection(plan.leg.id,"ENTRY_SENT",0);
   await cycle.reconcileEntry(cid,this.now());
   const proof=await dispatcher.reconcile(cid,this.now());
   if(!proof)throw Error("V4_ENTRY_ORDER_ID_UNRESOLVED:"+cid);
   const latest=d.store.read().state.legs[legId];
   if(latest.qty>0){
    const terminal=["FILLED","CANCELED","EXPIRED","REJECTED"].includes(String(proof.status).toUpperCase());
    this.commitProtection(legId,terminal?"ENTRY_FILLED_STOP_PENDING":"ENTRY_PARTIALLY_FILLED",0);
    const protectedNow=await this.ensureResidentProtection(legId,dispatcher,cycle);
    if(!protectedNow)throw Error("V4_ENTRY_FILLED_BEFORE_STOP_RECOVERY_REQUIRED:"+legId);
   }else if(latest.status==="CANCELLED")this.commitProtection(legId,"CLOSED",0);
   return {status:"submitted",reason:d.canaryEntry?
    "DURABLE_PRODUCTION_CANARY_WITH_RESIDENT_STOP":"DURABLE_ENTRY_WITH_RESIDENT_STOP",
    eventTs:this.now(),candidateCount:decision.candidateCount,orderEnabled:true};
  }
  return {status:"observing",reason:"NO_FRESH_NON_DUPLICATE_CANDIDATE",
   eventTs:this.now(),candidateCount:decision.candidateCount,orderEnabled:false};
 }
}
