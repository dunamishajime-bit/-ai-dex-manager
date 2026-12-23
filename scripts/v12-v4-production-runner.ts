import {createV4R21PublicDecisionSource} from "../lib/v12-v4-r21-public-decision";
import {readR21Observation} from "../lib/stable4-observation-snapshot";
import "dotenv/config";
import {readFile,lstat,mkdir,rename,writeFile} from "node:fs/promises";
import {v4ExecutionPhase,v4MonitorIdentity,v4ReadOnlyRuntimeSha} from "../lib/v12-v4-execution-phase";
import {dirname} from "node:path";
import {setTimeout as delay} from "node:timers/promises";
import {AsterV3Client} from "../lib/aster-v3-client";
import {V12AsterLiveAdapter} from "../lib/v12-aster-live-adapter";
import {FileAccountOrderLock} from "../lib/disdex-account-order-lock";
import {executeV4WithContentionAudit} from "../lib/v12-v4-lock-contention-observer";
import {V4ExecutionStore} from "../lib/v12-v4-execution-store";
import {initializeV4SignedFlatState} from "../lib/v12-v4-signed-bootstrap";
import {V4RunnerEngine,classifyV4RecoverableExitFeedFailure,classifyV4StaleExitDecisionFailure,classifyV4AccountLeaseRenewalFailure,classifyV4MarketDataReadFailure,type V4OperatorExitAuthorization} from "../lib/v12-v4-runner-engine";
import {loadV4ClosedCandles,buildV4LiveDecisionBatch} from "../lib/v12-v4-live-candidate-builder";
import {productionExitSpec} from "../lib/v12-v4-production-lifecycle";
import {assertV4CertifiedSource,assertV4CertifiedOrder} from "../lib/v12-v4-certified-gates";
import {readV4CanaryPermit,assertV4CanarySourceSnapshot,assertV4CanaryOrderAuthority} from "../lib/v12-v4-canary-permit";
import {readV4TimeStopApproval,approvedV4TimeStopQuote} from "../lib/v12-v4-time-stop-approval";
import {attachV4NativeCoreCandidates} from "../lib/v12-v4-core-candidate";
import {liveV4PeerLineageMode,type V4PeerKind,type V4PeerSource,type V4PeerLineageMode} from "../lib/v12-v4-peer-state-owners";
import {observeV4PeerService,observeCurrentV4PeerService} from "../lib/v12-v4-peer-service-attestation";
import {attestV4NativeHypePeer,attestV4NativeHypePeerIfSelected,V4NativeHypeTickUnavailable} from "../lib/v12-v4-hype-native-peer";
import {attestV4HypeShadowHandoff,LEGACY_HYPE_HTTP_502_REVIEW,LEGACY_HYPE_LIVE_STATE} from "../lib/v12-v4-hype-shadow-peer";
import {assertV4EntrySafety} from "../lib/v12-v4-entry-safety";
import {classifyAsterRateBudgetFailure,nextAsterRateBudgetRetryMs} from "../lib/disdex-aster-rate-budget-policy";
import {writeRunnerTickHeartbeat} from "../lib/disdex-runner-tick-heartbeat";
import type {V4ExecutionDocument} from "../lib/v12-v4-execution-store";
import type {V4PreparedDecision,V4TickResult} from "../lib/v12-v4-runner-engine";
import {Stable4FormalRunnerBridge,formalCandidateFromSignal} from "../lib/stable4-formal-runner-bridge";
const H2=7200000;
const V4_HEALTH_SCHEMA="disdex-v12-v4-runner-heartbeat/v1";
const V4_REALTIME_DECISION_SCHEMA="v12-v4-live-decision/v1";
const V4_GATE_TELEMETRY_SCHEMA="disdex-v12-v4-gate-telemetry/v1";
export async function waitForV4Daemon(ms:number,signal:AbortSignal):Promise<void>{
 try{await delay(ms,undefined,{signal});}
 catch(error){
  if(!signal.aborted||!(error instanceof Error)||error.name!=="AbortError")throw error;
 }
}
export type V4RateBudgetDefer={reason:string;waitMs:number};
function hasV4ExecutionToReconcile(doc:V4ExecutionDocument):boolean{
 return Object.values(doc.intents).some(intent=>intent.stage!=="TERMINAL")
  ||Object.values(doc.state.legs).some(leg=>leg.qty>0||leg.status==="PENDING_ENTRY"||leg.status==="OPEN")
  ||Object.values(doc.protections).some(protection=>protection.phase!=="CLOSED");
}
function canRetryHypeObservation(doc: V4ExecutionDocument): boolean {
 const {state, intents, protections} = doc;
 if (state.executionReview) return false;
 const active = Object.values(state.legs).filter(leg => leg.qty !== 0 || !["CLOSED", "CANCELLED"].includes(leg.status));
 const unsettled = Object.values(intents).filter(intent => intent.stage !== "TERMINAL");
 const resident = Object.values(protections).filter(protection => protection.phase !== "CLOSED");
 const foreign = state.foreign ?? [];
 // During a transient HYPE deferral, a reconciled Q102 position can stay
 // with its owner. V4 remains blocked until the next fully attested tick.
 if (foreign.length) {
  const peer = foreign[0];
  return foreign.length === 1 && peer.owner === "Q102" && Number.isFinite(peer.qty) && peer.qty > 0
   && peer.pendingGross === 0 && active.length === 0 && unsettled.length === 0 && resident.length === 0;
 }
 // An acknowledged resident STOP is the only live intent that may wait for
 // the peer's next attested tick. A partially filled or uncertain order must
 // continue through the existing fail-closed handling.
 return active.length === unsettled.length && active.length === resident.length && active.every(leg => {
  if (leg.status !== "OPEN" || !(leg.qty > 0)) return false;
  const protection = protections[leg.id];
  if (protection?.phase !== "STOP_CONFIRMED" || protection.protectedQty !== leg.qty || !protection.stopClientOrderId) return false;
  const stop = intents[protection.stopClientOrderId];
  return stop?.legId === leg.id && stop.action === "STOP" && stop.stage === "ACKNOWLEDGED";
 });
}
export function classifyV4RateBudgetDefer(error:unknown,doc:V4ExecutionDocument):V4RateBudgetDefer|undefined{
 const rate=classifyAsterRateBudgetFailure(error);
 if(!rate)return;
 // A rate slot is reserved before HTTP transmission. It is safe to defer only
 // while the durable execution store proves there is nothing to reconcile.
 if(hasV4ExecutionToReconcile(doc))return;
 const waitMs=nextAsterRateBudgetRetryMs(0,1000,15000,rate.waitMs??0,()=>0.5);
 return {reason:"V4_RATE_BUDGET_DEFERRED:"+rate.reason,waitMs};
}
// A missing/foreign TIME37 approval is a flat-state configuration block, not a
// process crash. Never defer it when signed state may require STOP reconciliation.
export function classifyV4DaemonTimeStopApprovalBlock(error:unknown,doc:V4ExecutionDocument):
 {status:"blocked";reason:string;waitMs:number}|undefined{
 const message=error instanceof Error?error.message:String(error);
 const missing=error instanceof Error&&"code" in error&&error.code==="ENOENT";
 if(message!=="V4_TIME_STOP_OPERATOR_APPROVAL_REQUIRED"&&!missing)return;
 if(hasV4ExecutionToReconcile(doc))return;
 return {status:"blocked",reason:"V4_TIME37_APPROVAL_SHA_MISSING_OR_MISMATCH",waitMs:60000};
}
export async function retryV4FlatBootstrapRateBudget<T>(input:{
 operation:()=>Promise<T>;store:V4ExecutionStore;attempts?:number;wait?:(ms:number)=>Promise<void>;
}):Promise<T>{
 const attempts=Math.max(1,Math.min(12,Math.trunc(input.attempts??8)));
 const wait=input.wait??((ms:number)=>new Promise<void>(done=>setTimeout(done,ms)));
 for(let attempt=0;;attempt++){
  try{return await input.operation();}
  catch(error){
   const deferred=classifyV4RateBudgetDefer(error,input.store.read());
   if(!deferred||attempt+1>=attempts)throw error;
   const delay=nextAsterRateBudgetRetryMs(attempt,1000,15000,deferred.waitMs,()=>0.5);
   await wait(delay);
  }
 }
}
export async function retryV4StartupExchangeInfo<T>(input:{
 operation:()=>Promise<T>;store:V4ExecutionStore;attempts?:number;wait?:(ms:number)=>Promise<void>;
}):Promise<T>{
 const attempts=Math.max(1,Math.min(3,Math.trunc(input.attempts??3)));
 const wait=input.wait??((ms:number)=>new Promise<void>(done=>setTimeout(done,ms)));
 for(let attempt=0;;attempt++){
  try{return await input.operation();}
  catch(error){
   const failure=classifyV4MarketDataReadFailure(error,Date.now(),input.store.read());
   if(!failure||attempt+1>=attempts)throw error;
   await wait(Math.max(1000,Math.min(15000,failure.retryAfterMs??15000)));
  }
 }
}
export function classifyV4StartupExchangeInfoFailure(error:unknown,eventTs=Date.now()):V4TickResult|undefined{
 const message=error instanceof Error?error.message:String(error);
 const prefix="V4_STARTUP_EXCHANGE_INFO_UNAVAILABLE:";
 if(!message.startsWith(prefix))return;
 const inner=message.slice(prefix.length);
 if(inner.startsWith("V4_RATE_BUDGET_RECONCILIATION_BLOCKED:"))
  return {status:"blocked",reason:inner,eventTs,candidateCount:0,orderEnabled:false,retryAfterMs:15000};
 if(inner.startsWith("V4_RATE_BUDGET_DEFERRED:"))
  return {status:"observing",reason:inner,eventTs,candidateCount:0,orderEnabled:false,retryAfterMs:15000};
 const reason=inner.startsWith("V4_MARKET_DATA_UNAVAILABLE:")?inner.slice("V4_MARKET_DATA_UNAVAILABLE:".length):inner;
 const failure=classifyV4MarketDataReadFailure(new Error(reason),eventTs);
 if(!failure)return;
 return failure;
}
// Keep the daemon alive during precisely classified local rate-budget
// contention. With an unresolved intent, owned leg, or resident protection,
// this is not a benign defer: publish a BLOCKED fail-closed heartbeat, disable
// new orders for the tick, and retry signed reconciliation on the next cycle.
// Unknown and non-budget errors retain the fatal path.
export type V4DaemonRateBudgetOutcome={status:"observing"|"blocked";reason:string;waitMs:number};
export function classifyV4DaemonRateBudgetOutcome(
 error:unknown,doc:V4ExecutionDocument,
):V4DaemonRateBudgetOutcome|undefined{
 const rate=classifyAsterRateBudgetFailure(error);
 if(!rate)return;
 const flat=classifyV4RateBudgetDefer(error,doc);
 if(flat)return {...flat,status:"observing"};
 return {status:"blocked",reason:"V4_RATE_BUDGET_RECONCILIATION_BLOCKED:"+rate.reason,
  waitMs:Math.max(15000,nextAsterRateBudgetRetryMs(0,1000,15000,rate.waitMs??0,()=>0.5))};
}
export type V4HealthSafetyState="HEALTHY"|"BLOCKED"|"DEFERRED_FAIL_CLOSED";
export function classifyV4HealthSafetyState(result:{status:string;reason:string}):V4HealthSafetyState{
 if(["blocked","locked","failed"].includes(result.status.toLowerCase())||/^(?:V4_PREPARE_NOT_AVAILABLE|V4_MARKET_DATA_UNAVAILABLE|V4_STARTUP_EXCHANGE_INFO_UNAVAILABLE|V4_EXIT_FEED_GAP_RETRY|V4_EXIT_FEED_NEXT_OPEN_RETRY|V4_STALE_EXIT_REVIEW_REQUIRED|V4_ACCOUNT_LEASE_RENEWAL_FAILED_RETRY)(?::|$)/.test(result.reason))return "BLOCKED";
 if(result.reason.startsWith("V4_RATE_BUDGET_"))return "DEFERRED_FAIL_CLOSED";
 return "HEALTHY";
}
// Only explicitly classified read-only safety failures can retry in place.
// Generic transport errors may follow an order submission and must not be
// reclassified as safe without pending-order reconciliation.
export function classifyV4RecoverableSafetyFailure(
 error:unknown,eventTs=Date.now(),doc?:V4ExecutionDocument,
):V4TickResult|undefined{
 const reason=error instanceof Error?error.message:String(error);
 const stale=/^V4_EVIDENCE_STALE:(?:establishedAsterOrders|signedAsterAccount|sharedRiskAndPeers)$/.test(reason)
  ||reason==='V4_REFRESH_LEASE_EXPIRED'||reason==='V4_REFRESH_COMMIT_STALE';
 // An unavailable HYPE observation blocks entries until the real peer check
 // succeeds. Never defer owned exposure, live protection or uncertain sends.
 const hypeObservation=reason==="HYPE_SHADOW_PEER_INVALID"
  ||reason==="V4_HYPE_NATIVE_PEER_COMPLETED_TICK_NOT_ATTESTED";
 const peer=/^V4_PEER_UNIT_NOT_RUNNING_OR_WRONG_SHA:/.test(reason)
  ||(hypeObservation&&doc!==undefined&&!hasV4ExecutionToReconcile(doc))
  ||(error instanceof V4NativeHypeTickUnavailable&&doc!==undefined&&canRetryHypeObservation(doc));
 const ledger=reason==='FRESH_SHARED_ACCOUNT_LEDGER_REQUIRED'||reason==='V4_SIGNED_ACCOUNT_READ_WINDOW_STALE';
 if(!stale&&!peer&&!ledger)return;
 return {status:"blocked",reason:`${ledger?"V4_SHARED_ACCOUNT_REFRESH_REQUIRED":peer?"V4_PEER_ATTESTATION_RETRY_REQUIRED":"V4_EVIDENCE_REFRESH_REQUIRED"}:${reason}`,
  eventTs,candidateCount:0,orderEnabled:false};
}
function v4HealthPath(){
 return String(process.env.V12_V4_HEALTH_STATE_PATH??"/var/lib/disdex/v12-v4/heartbeat.json").trim();
}
const V4_IDLE_BASELINE_SCHEMA="v12-v4-idle-baseline/v1";
export type V4IdleBaselineSnapshot={
 schema:typeof V4_IDLE_BASELINE_SCHEMA;strategyId:"V12_V4";releaseSha:string;runtimeSha:string;
 updatedAt:number;sourceComplete:boolean;candidateCount:number;reason:string;decisionTs?:number;capturedAtMs?:number;
};
export function buildV4IdleBaselineSnapshot(releaseSha:string,prepared:V4PreparedDecision|undefined,updatedAt=Date.now()):V4IdleBaselineSnapshot{
 const base={schema:V4_IDLE_BASELINE_SCHEMA,strategyId:"V12_V4" as const,releaseSha,runtimeSha:releaseSha,updatedAt} as const;
 if(!prepared)return {...base,sourceComplete:false,candidateCount:0,reason:"V4_EXECUTION_STATE_NOT_FLAT_OR_PREPARE_SKIPPED"};
 if(prepared.kind==="FAILED")return {...base,sourceComplete:false,candidateCount:0,reason:"V4_MARKET_DATA_UNAVAILABLE:"+prepared.reason};
 const decision=prepared.decision;
 const sourceComplete=decision.errors.length===0;
 return {...base,sourceComplete,candidateCount:sourceComplete?decision.candidateCount:0,
  reason:sourceComplete?(decision.candidateCount>0?"SIGNAL_AVAILABLE":"NO_COMPLETED_BAR_SIGNAL"):"V4_DECISION_SOURCE_INCOMPLETE",
  decisionTs:decision.decisionTs,capturedAtMs:decision.capturedAtMs};
}
async function writeV4IdleBaselineSnapshot(releaseSha:string,prepared:V4PreparedDecision|undefined){
 const path=String(process.env.V12_V4_IDLE_BASELINE_SNAPSHOT_PATH??"/var/lib/disdex/v12-v4/idle-baseline-snapshot.json").trim();
 if(!path.startsWith("/var/lib/disdex/v12-v4/"))throw Error("V4_IDLE_BASELINE_PATH_INVALID");
 await mkdir(dirname(path),{recursive:true,mode:0o700});
 const now=Date.now(),tmp=path+"."+process.pid+"."+now+".tmp";
 await writeFile(tmp,JSON.stringify(buildV4IdleBaselineSnapshot(releaseSha,prepared,now))+"\n",{encoding:"utf8",mode:0o600});
 await rename(tmp,path);
}
function telemetryPath(name:string,fallback:string){
 const path=String(process.env[name]??fallback).trim();
 if(!path.startsWith("/var/lib/disdex/v12-v4/"))throw Error("V4_TELEMETRY_PATH_INVALID:"+name);
 return path;
}
async function writeAtomicJson(path:string,payload:Record<string,unknown>){
 await mkdir(dirname(path),{recursive:true,mode:0o700});
 const now=Date.now(),tmp=path+"."+process.pid+"."+now+".tmp";
 await writeFile(tmp,JSON.stringify(payload)+"\n",{encoding:"utf8",mode:0o600});
 await rename(tmp,path);
}
export function buildV4RealtimeDecisionTelemetry(releaseSha:string,operationMode:string,prepared:V4PreparedDecision|undefined,result:Pick<V4TickResult,"status"|"reason"|"eventTs"|"candidateCount"|"orderEnabled">,updatedAt=Date.now(),lastTickAt:number|null=result.eventTs):Record<string,unknown>{
 const base={releaseSha,runtimeSha:releaseSha,sourceRuntimeSha:releaseSha,source:"RUNNER_SAME_CLOSED_CANDLE_BATCH",operationMode,
  status:result.status,reason:result.reason,orderEnabled:result.orderEnabled,updatedAt,lastTickAt};
 if(!prepared||prepared.kind!=="READY")return {schema:V4_REALTIME_DECISION_SCHEMA,policyId:"V2_M150_D05_CORE_NATIVE",decisionTs:null,capturedAtMs:null,
  sourceFingerprint:null,candidateCount:0,filteredCount:0,sourceCount:0,nativeCoreEvents:[],entryAtrByCandidate:{},errors:[prepared&&prepared.kind==="FAILED"?prepared.reason:"V4_PREPARE_NOT_AVAILABLE"],
  candidates:[],filtered:[],realOrderEnabledV4:0,tradingMutation:0,stale:true,staleReason:prepared&&prepared.kind==="FAILED"?prepared.reason:"V4_PREPARE_NOT_AVAILABLE",...base};
 const decision=prepared.decision;
 return {...decision,...base,schema:V4_REALTIME_DECISION_SCHEMA,stale:false,staleReason:null};
}
export function buildV4GateTelemetry(releaseSha:string,operationMode:string,prepared:V4PreparedDecision|undefined,result:Pick<V4TickResult,"status"|"reason"|"eventTs"|"candidateCount"|"orderEnabled">,computedAtMs=Date.now(),lastTickAt:number|null=result.eventTs):Record<string,unknown>{
 const base={schema:V4_GATE_TELEMETRY_SCHEMA,strategyId:"V12_V4",releaseSha,runtimeSha:releaseSha,activeRunnerSha:releaseSha,operationMode,
  source:"RUNNER_SAME_CLOSED_CANDLE_BATCH",computedAtMs,updatedAt:computedAtMs,lastTickAt,status:result.status,reason:result.reason,
  stale:true,telemetryFresh:false};
 if(!prepared||prepared.kind!=="READY")return {...base,decisionTs:null,capturedAtMs:null,sourceFingerprint:null,sourceCount:0,candidateCount:0,filteredCount:0,btcRegime:"UNKNOWN",symbolCount:0,symbols:[]};
 const decision=prepared.decision;
 const sourceBySymbol=new Map((decision.nativeSources??[]).map(source=>[source.source.symbol.replace(/USDT$/,""),source] as const));
 const observedBySymbol=new Map((decision.observedCandidates??[]).map(candidate=>[candidate.symbol,candidate] as const));
 const symbols=Array.from(new Set([
  ...(decision.observedCandidates??[]).map(candidate=>candidate.symbol),
  ...(decision.nativeSources??[]).map(source=>source.source.symbol.replace(/USDT$/,"")),
  ...decision.candidates.map(candidate=>candidate.symbol?.replace(/USDT$/,"")),
  ...decision.filtered.map(candidate=>candidate.symbol?.replace(/USDT$/,"")),
 ])).sort().map(symbol=>{
  const source=sourceBySymbol.get(symbol);
  const observed=observedBySymbol.get(symbol);
  const candidate=decision.candidates.find(row=>row.symbol?.replace(/USDT$/,"")===symbol);
  const side=source?.source.side??observed?.side??(candidate as any)?.effectiveSide??(candidate as any)?.side??null;
  const eligible=Boolean(source);
  return {symbol:symbol+"USDT",nativeSide:side,sourceEligible:eligible,
   sourceReason:source?.entryGateReason??observed?.signalReason??(eligible?"NATIVE_SIGNAL_SOURCE":"NO_NATIVE_SIGNAL_SOURCE"),
   portfolioRank:source?.rank??observed?.portfolioRank??(candidate as any)?.rank??null,nativeScore:source?.score??observed?.score??(candidate as any)?.score??null,
   gates:[{key:"NATIVE_ENTRY_SOURCE",state:eligible?"PASS":"BLOCK",actual:eligible?1:0,required:"V12_NATIVE_ENTRY_SOURCE",
    reason:source?.entryGateReason??observed?.signalReason??(eligible?"NATIVE_SIGNAL_SOURCE":"NO_NATIVE_SIGNAL_SOURCE")}],
   routeGate:{state:eligible?"PASS":"NOT_EVALUATED",routes:[],reason:eligible?"PRODUCTION_CANDIDATE_ADAPTER":observed?.signalReason??"NO_NATIVE_SIGNAL_SOURCE"}};
 });
 return {...base,decisionTs:decision.decisionTs,capturedAtMs:decision.capturedAtMs,sourceFingerprint:decision.sourceFingerprint,
  sourceCount:decision.sourceCount,candidateCount:decision.candidateCount,filteredCount:decision.filteredCount,btcRegime:decision.btcRegime??"UNKNOWN",
  symbolCount:symbols.length,symbols,stale:false,telemetryFresh:true};
}
async function writeV4DecisionTelemetry(releaseSha:string,operationMode:string,prepared:V4PreparedDecision|undefined,result:Pick<V4TickResult,"status"|"reason"|"eventTs"|"candidateCount"|"orderEnabled">,lastTickAt:number|null){
 const now=Date.now();
 await writeAtomicJson(telemetryPath("V12_V4_REALTIME_DECISION_PATH","/var/lib/disdex/v12-v4/realtime-decision.json"),buildV4RealtimeDecisionTelemetry(releaseSha,operationMode,prepared,result,now,lastTickAt));
 await writeAtomicJson(telemetryPath("V12_V4_GATE_TELEMETRY_PATH","/var/lib/disdex/v12-v4/gate-telemetry.json"),buildV4GateTelemetry(releaseSha,operationMode,prepared,result,now,lastTickAt));
}
export function buildV4HealthPayload(releaseSha:string,operationMode:string,result:{
 status:string;reason:string;eventTs:number;candidateCount:number;orderEnabled:boolean;
},lastTickAt:number|null,now=Date.now()):Record<string,unknown>{
 const serviceUnit=String(process.env.V12_V4_SERVICE_UNIT??`disdex-v12-v4@${releaseSha}.service`).trim();
 const workingDirectory=String(process.env.DISDEX_RELEASE_ROOT??process.cwd()).trim();
 const failed=result.status==="blocked"||result.status.toLowerCase()==="failed";
 const deferred=result.reason.startsWith("V4_RATE_BUDGET_DEFERRED");
 const safetyState=failed?"BLOCKED":deferred?"DEFERRED_FAIL_CLOSED":classifyV4HealthSafetyState(result);
 const ordersAllowed=safetyState==="HEALTHY"&&result.orderEnabled===true;
 return {
  schema:V4_HEALTH_SCHEMA,runnerId:"V12_V4",serviceUnit,expectedSha:releaseSha,workingDirectory,
  liveEnabled:true,processAlive:true,processState:"RUNNING",limitedLive:operationMode==="CANARY",safetyState,
  heartbeatAt:now,mainPid:process.pid,strategyId:"V12_V4",releaseSha,runtimeSha:releaseSha,
  operationMode,mode:"LIVE",updatedAt:now,lastTickAt,
  status:result.status,reason:result.reason,candidateCount:result.candidateCount,
  orderEnabled:ordersAllowed,ordersAllowed,orderPermission:ordersAllowed?"ALLOWED":safetyState==="HEALTHY"?"NO_SIGNAL":"BLOCKED",
 };
}
async function writeV4Health(releaseSha:string,operationMode:string,result:{
 status:string;reason:string;eventTs:number;candidateCount:number;orderEnabled:boolean;
},lastTickAt:number|null){
 const path=v4HealthPath();
 if(!path.startsWith("/var/lib/disdex/v12-v4/"))throw Error("V4_HEALTH_PATH_INVALID");
 await mkdir(dirname(path),{recursive:true,mode:0o700});
 const now=Date.now(),tmp=path+"."+process.pid+"."+now+".tmp";
 const payload=buildV4HealthPayload(releaseSha,operationMode,result,lastTickAt,now);
 await writeFile(tmp,JSON.stringify(payload)+"\n",{encoding:"utf8",mode:0o600});
 await rename(tmp,path);
}

function env(name:string){
 const value=String(process.env[name]??"").trim();
 if(!value)throw Error("V4_MISSING_CONFIGURATION:"+name);
 return value;
}
async function safeJson(path:string){
 const st=await lstat(path);
 if(!st.isFile()||st.isSymbolicLink())throw Error("V4_UNSAFE_SOURCE_FILE");
 return JSON.parse(await readFile(path,"utf8")) as Record<string,any>;
}
async function loadPeers(releaseSha:string,lineageMode:V4PeerLineageMode="UNIFIED_RELEASE"):Promise<V4PeerSource[]>{
 const paths=JSON.parse(env("V12_V4_PEER_STATE_PATHS_JSON")) as Record<V4PeerKind,string>;
 const kinds:V4PeerKind[]=["V12","PENGU","Q102","V52","FET","HYPE_LONG","IDLE","RESIDUAL"];
 return Promise.all(kinds.map(async kind=>{
  const path=paths[kind];
  if(!path||!path.startsWith("/var/lib/disdex/"))throw Error("V4_PEER_STATE_PATH_INVALID:"+kind);
  if(kind==="HYPE_LONG"&&lineageMode==="ATTEST_EACH_PEER"&&path.startsWith("/var/lib/disdex/hype-h48/live/"))
   return attestV4NativeHypePeer(path);
  const raw=await safeJson(path);
  if(kind==="HYPE_LONG"&&lineageMode==="ATTEST_EACH_PEER"&&path===LEGACY_HYPE_LIVE_STATE&&
     raw.manualReview===LEGACY_HYPE_HTTP_502_REVIEW){
   const native=await attestV4NativeHypePeerIfSelected();
   return native??await attestV4HypeShadowHandoff(releaseSha);
  }
  let programSha=String(raw.runtimeCommitSha??raw.runtimeSha??"").toLowerCase();
  let programShaSource:"STATE"|"SYSTEMD"="STATE";
  let service;
  const explicitlyDisabledV52=kind==="V52"&&raw.mode==="DISABLED"&&raw.ordersAllowed===false&&raw.newOrdersAllowed===false&&
   raw.pending==null&&raw.pendingOrder==null&&raw.manualReview==null&&raw.manualReviewReason==null&&
   raw.position==null&&raw.positions&&typeof raw.positions==="object"&&Object.keys(raw.positions).length===0&&
   Number.isFinite(Number(raw.updatedAt));
  if(explicitlyDisabledV52){
   if(!/^[a-f0-9]{40}$/.test(programSha))throw Error("V4_DISABLED_PEER_RELEASE_NOT_ATTESTED:V52");
   service={unit:"disdex-v52-aster-only@"+programSha+".service",active:false,retiredV12:false,disabled:true,observedAt:Date.now(),mainPid:0};
  }else if(kind!=="V12"&&lineageMode==="ATTEST_EACH_PEER"&&!/^[a-f0-9]{40}$/.test(programSha)){
   const current=await observeCurrentV4PeerService(kind);
   programSha=current.sha;service=current.service;programShaSource="SYSTEMD";
  }else{
   if(!/^[a-f0-9]{40}$/.test(programSha))throw Error("V4_PEER_RELEASE_NOT_ATTESTED:"+kind);
   const serviceSha=kind==="V12"||lineageMode==="UNIFIED_RELEASE"?releaseSha:programSha;
   service=await observeV4PeerService(kind,serviceSha);
  }
  if(!service.retiredV12&&!service.active&&!service.disabled)throw Error("V4_PEER_SERVICE_NOT_ATTESTED:"+kind);
  return {kind,programSha,programShaSource,raw,service};
 }));
}
function requireReleaseSha(){
 const sha=env("DISDEX_RELEASE_SHA").toLowerCase();
 if(!/^[a-f0-9]{40}$/.test(sha))throw Error("V4_INVALID_RELEASE_SHA");
 if(env("V12_V4_LIVE_ACK").toLowerCase()!==sha)throw Error("V4_RELEASE_ACK_MISMATCH");
 return sha;
}
function requireV4OperationMode():"CERTIFIED"|"CANARY"{
 const operationModeRaw=String(process.env.V12_V4_OPERATION_MODE??"CERTIFIED").trim().toUpperCase();
 if(operationModeRaw!=="CERTIFIED"&&operationModeRaw!=="CANARY")throw Error("V4_OPERATION_MODE_INVALID");
 return operationModeRaw;
}
export type V4ProductionRuntimeOptions={
 operatorExitLegIds?:ReadonlySet<string>;
 authorizeOperatorExit?:V4OperatorExitAuthorization;
};
export async function buildV4ProductionRuntime(options:V4ProductionRuntimeOptions={}){
 const releaseSha=requireReleaseSha();
 const operationMode=requireV4OperationMode();
 const canaryPermit=operationMode==="CANARY"?await readV4CanaryPermit(releaseSha):undefined;
 // Existing PENGU, FET, Q102, V52, HYPE and Idle remain on independently observed exact SHA releases.
 const peerLineageMode=liveV4PeerLineageMode(operationMode);
 const client=new AsterV3Client({baseUrl:process.env.ASTER_FUTURES_BASE_URL,
  userAddress:process.env.ASTER_USER_ADDRESS,
  privateKey:process.env.ASTER_API_PRIVATE_KEY as `0x${string}`|undefined,
  requestTimeoutMs:10000,userAgent:"DisDex-V12-V4-Production/"+releaseSha.slice(0,12)});
 if(!client.hasTradingCredentials())throw Error("V4_SIGNED_VENUE_CREDENTIALS_REQUIRED");
 const adapter=new V12AsterLiveAdapter(client,{maxSlippageBps:20});
 const store=new V4ExecutionStore(env("V12_V4_EXECUTION_STORE_PATH"),releaseSha);
 if(process.argv.includes("--init-signed-flat")){
  await initializeV4SignedFlatState({store,client,peers:await loadPeers(releaseSha,peerLineageMode),
   pendingPath:env("DISDEX_PENDING_EXPOSURE_REGISTRY_PATH"),peerLineageMode});
 }
 store.read();
 const lock=new FileAccountOrderLock(env("DISDEX_ACCOUNT_LOCK_PATH"),120000);
 const pendingRegistryPath=env("DISDEX_PENDING_EXPOSURE_REGISTRY_PATH");
 let info:Awaited<ReturnType<AsterV3Client["getExchangeInfo"]>>;
 try{
  info=await retryV4StartupExchangeInfo({operation:()=>client.getExchangeInfo(),store});
 }catch(error){
  const failure=classifyV4MarketDataReadFailure(error,Date.now(),store.read());
  if(!failure)throw error;
  throw Error("V4_STARTUP_EXCHANGE_INFO_UNAVAILABLE:"+failure.reason);
 }
 const symbols=new Map(info.symbols.map(row=>[row.symbol,row]));
 let cache:{boundary:number;value:ReturnType<typeof buildV4LiveDecisionBatch>;bars:Awaited<ReturnType<typeof loadV4ClosedCandles>>}|undefined;
 const r21NativeSource=createV4R21PublicDecisionSource();
 const fetchDecision=async()=>{
  const now=Date.now(),r21Selected=process.env.DISDEX_STABLE4_V4_ENTRY_POLICY==="R21_ONE";
  const step=r21Selected?3600000:H2,boundary=now-now%step;
  const attachSelected=async(value:ReturnType<typeof buildV4LiveDecisionBatch>,bars:Awaited<ReturnType<typeof loadV4ClosedCandles>>)=>{
   if(!r21Selected)return value;
   return r21NativeSource.attach(value,bars,Date.now());
  };
  if(cache&&cache.boundary===boundary)return attachSelected(cache.value,cache.bars);
  const bars=await loadV4ClosedCandles(client,now);
  let value=buildV4LiveDecisionBatch(bars,now);
  if(value.nativeCoreEvents.length){
   const refs=new Map<string,number>();
   for(const event of value.nativeCoreEvents){
    const raw=await client.getKlines(event.symbol+"USDT","1h",3);
    const opened=raw.find(row=>Number(row[0])===event.entry_ts_ms);
    if(!opened||Number(opened[0])>now||!(Number(opened[1])>0))
     throw Error("V4_NATIVE_CORE_ENTRY_H1_OPEN_MISSING");
    refs.set(event.symbol+"|"+event.entry_ts_ms,Number(opened[1]));
   }
   value=attachV4NativeCoreCandidates(value,bars,refs);
  }
  cache={boundary,value,bars};
  return attachSelected(value,bars);
 };
 const engine=new V4RunnerEngine({
  store,accountLock:lock,adapter,client,pendingRegistryPath,
  researchR21Input:process.env.DISDEX_STABLE4_V4_ENTRY_POLICY==="R21_ONE"?(at)=>r21NativeSource.observe(at):process.env.DISDEX_STABLE4_RESEARCH_OBSERVATION_PATH?
   (at)=>readR21Observation(process.env.DISDEX_STABLE4_RESEARCH_OBSERVATION_PATH!,releaseSha,at):undefined,
  fetchDecision,fetchPeers:()=>loadPeers(releaseSha,peerLineageMode),peerLineageMode,
  fetchExitFeed:async (symbol,fromTs,untilTs)=>{
   const now=Date.now();
   const start=Number.isFinite(fromTs)?Number(fromTs):undefined;
   const end=Number.isFinite(untilTs)?Math.min(Number(untilTs),now):undefined;
   const [rows,m5rows]=await Promise.all([
    client.getKlines(symbol,"1h",500,{startTime:start,endTime:end}),
    client.getKlines(symbol,"5m",1000,{startTime:start,endTime:end}),
   ]);
   const nextOpens=rows.filter(x=>Number(x[0])<=now).map(x=>({ts:Number(x[0]),price:Number(x[1])}));
   // Some venue responses exclude the candle whose open time equals the
   // requested endTime. At a terminal TIME/native boundary, re-read only
   // that exact H1 open; never substitute a close or fabricate a price.
   const exactBoundary=Number(untilTs);
   if(Number.isFinite(exactBoundary)&&exactBoundary%3600000===0&&exactBoundary<=now&&
      !nextOpens.some(x=>x.ts===exactBoundary)){
    const targeted=await client.getKlines(symbol,"1h",3,{startTime:exactBoundary,endTime:exactBoundary+3600000-1});
    for(const row of targeted){
     const ts=Number(row[0]),price=Number(row[1]);
     if(ts===exactBoundary&&price>0&&Number(row[6])<now)nextOpens.push({ts,price});
    }
   }
   return {
    closed:rows.filter(x=>Number(x[0])+3600000<=now&&Number(x[6])<now)
     .map(x=>({openTs:Number(x[0]),open:Number(x[1]),high:Number(x[2]),low:Number(x[3]),close:Number(x[4])})),
    closedM5:m5rows.filter(x=>Number(x[0])+300000<=now&&Number(x[6])<now)
     .map(x=>({openTs:Number(x[0]),open:Number(x[1]),high:Number(x[2]),low:Number(x[3]),close:Number(x[4]),observedAt:now})),
    nextOpens,
   };
  },
  quantityNormalizer:adapter.executor,
  referencePrice:async symbol=>{
   const quote=await adapter.executor.getMarketQuote(symbol);
   const p=(Number(quote.askPrice)+Number(quote.bidPrice))/2;
   if(!(p>0))throw Error("V4_MARKET_QUOTE_NOT_VALID");
   return p;
  },
  minimumVenueOrderNotional:async(symbol,price)=>{
   const row=symbols.get(symbol);
   if(!row||row.status!=="TRADING")throw Error("V4_SYMBOL_NOT_TRADING");
   const notional=Number(row.filters?.find(f=>f.filterType==="MIN_NOTIONAL")?.notional);
   const qty=Number(row.filters?.find(f=>f.filterType==="LOT_SIZE")?.minQty);
   if(!(notional>0)||!(qty>0))throw Error("V4_VENUE_FILTER_NOT_ATTESTED");
   return Math.max(notional,qty*price);
  },
  requiredResidentStop:async({route,side,entryPrice,atr14})=>{
   const spec=productionExitSpec(route),sg=side==="LONG"?1:-1;
   if(spec.kind==="TIME"){
    // Never infer authorization from research scores or environment flags.
    // A root-owned exact-SHA policy artifact must be explicitly installed.
    const approval=await readV4TimeStopApproval(releaseSha);
    return approvedV4TimeStopQuote({route,side,signedAverageEntryFill:entryPrice,approval});
   }
   return spec.kind==="ATR"?entryPrice-sg*spec.sl*atr14:
    (await import("../lib/v12-x1-all")).protectiveLevels(entryPrice,atr14,side).initialStop;
  },
  canaryEntry:canaryPermit?{maxNotionalUsd:canaryPermit.absoluteNotionalCapUsd}:undefined,
  operatorExitLegIds:options.operatorExitLegIds,
  authorizeOperatorExit:options.authorizeOperatorExit,
  assertEntrySafety:async()=>{await assertV4EntrySafety();},
  assertSourceParity:async decision=>{
   if(canaryPermit)assertV4CanarySourceSnapshot(decision,canaryPermit,releaseSha);
   else await assertV4CertifiedSource(releaseSha,decision);
  },
  assertAuthority:async cmd=>{
   if(canaryPermit)assertV4CanaryOrderAuthority({sha:releaseSha,command:cmd,
    permit:canaryPermit,ownedDocument:store.read()});
   else await assertV4CertifiedOrder(releaseSha,cmd,store.read());
  },
 });
 return {engine,store,releaseSha,operationMode};
}
async function main(){
 // No store, adapter or trading engine is constructed in the read-only phase.
 if(v4ExecutionPhase(process.argv.slice(2),process.env)==="MONITOR_ONLY"){
  const identity=v4MonitorIdentity(v4ReadOnlyRuntimeSha(process.env),true,process.env);
  const {runV4ReadOnlyMonitor}=await import("./v12-v4-monitor-only-runner");
  await runV4ReadOnlyMonitor(identity);
  return;
 }
 const once=process.argv.includes("--once"),daemon=process.argv.includes("--daemon"),initialize=process.argv.includes("--init-signed-flat");
 if(process.argv.includes("--self-test")){
  const {PRODUCTION_EXIT_CATALOG}=await import("../lib/v12-v4-production-lifecycle");
  if(PRODUCTION_EXIT_CATALOG.length!==41)throw Error("V4_ROUTE_CATALOG_INCOMPLETE");
  console.log(JSON.stringify({status:"SELF_TEST_PASS",routes:41,realOrderEnabledV4:0}));
  return;
 }
 if(!once&&!daemon&&!initialize)throw Error("V4_RUNNER_REQUIRES_MODE");
 const shutdown=new AbortController();
 const stop=()=>shutdown.abort();
 process.once("SIGINT",stop);
 process.once("SIGTERM",stop);
 let runtime:Awaited<ReturnType<typeof buildV4ProductionRuntime>>|undefined;
 while(!shutdown.signal.aborted){
  try{
   runtime=await buildV4ProductionRuntime();
   break;
  }catch(error){
   const startup=classifyV4StartupExchangeInfoFailure(error,Date.now());
   if(!startup)throw error;
   const releaseSha=requireReleaseSha(),operationMode=requireV4OperationMode();
   try{await writeV4DecisionTelemetry(releaseSha,operationMode,undefined,startup,null);}catch(telemetryError){
    console.error(JSON.stringify({level:"error",status:"V4_TELEMETRY_WRITE_FAILED",error:telemetryError instanceof Error?telemetryError.message:String(telemetryError)}));
   }
   await writeV4Health(releaseSha,operationMode,startup,null);
   const retryAfterMs=startup.retryAfterMs??15000;
   console.log(JSON.stringify({releaseSha,operationMode,timestamp:new Date().toISOString(),...startup,retryAfterMs,startup:true}));
   if(!daemon||shutdown.signal.aborted)return;
   await waitForV4Daemon(retryAfterMs,shutdown.signal);
  }
 }
 if(!runtime||shutdown.signal.aborted)return;
 const {engine,store,releaseSha,operationMode}=runtime;
 const formalBridge=new Stable4FormalRunnerBridge(releaseSha);
 if(initialize){console.log(JSON.stringify({status:"SIGNED_FLAT_STATE_INITIALIZED",releaseSha,operationMode,orderEnabled:false}));return;}
 let lastCompletedTickAt:number|null=null;
 do{
  const tickStartedAt=Date.now();
  let tickCompleted=false;
  let result:V4TickResult;
  let prepared:V4PreparedDecision|undefined;
  let deferredWaitMs=0;
  let hadLockContention=false;
  try{
   // Complete H1/H2 market-data reads outside the account mutex when V4 has
   // no unresolved order or owned leg. Signed account and STOP recovery always
   // remain inside engine.tick() under the original exclusive lease.
   // Check exact-SHA TIME37 authority *before* any possible flat ENTRY.
   // When the signed store is flat, publish a fail-closed BLOCKED heartbeat and
   // keep the process alive for an explicitly approved root-owned artifact.
   // Existing exposure is never treated as a benign approval deferral.
   let approvalBlock:ReturnType<typeof classifyV4DaemonTimeStopApprovalBlock>;
   try{await readV4TimeStopApproval(releaseSha);}
   catch(error){
    approvalBlock=classifyV4DaemonTimeStopApprovalBlock(error,store.read());
    if(!approvalBlock)throw error;
   }
   if(approvalBlock){
    result={status:"blocked",reason:approvalBlock.reason,eventTs:Date.now(),candidateCount:0,orderEnabled:false};
    deferredWaitMs=approvalBlock.waitMs;
   }else{
    prepared=await engine.prepareFlatMarketDecision();
    await writeV4IdleBaselineSnapshot(releaseSha,prepared);
    if(shutdown.signal.aborted)break;
    result=await executeV4WithContentionAudit({
     operation:()=>engine.tick(prepared),releaseSha,operationMode,
     accountLockPath:env("DISDEX_ACCOUNT_LOCK_PATH"),
     attempts:10,retryMs:750,shouldStop:()=>shutdown.signal.aborted,
     onContention:()=>{hadLockContention=true;},
    });
    tickCompleted=true;
    deferredWaitMs=Math.max(deferredWaitMs,result.retryAfterMs??0);
   }
  }catch(error){
   const leaseRenewal=classifyV4AccountLeaseRenewalFailure(error,Date.now());
   if(leaseRenewal){
    result=leaseRenewal;
    deferredWaitMs=leaseRenewal.retryAfterMs??15000;
   }else{
   const staleExitReview=classifyV4StaleExitDecisionFailure(error,Date.now());
   if(staleExitReview){
    result=staleExitReview;
    deferredWaitMs=Math.max(15000,Number(process.env.V12_V4_TICK_INTERVAL_MS||60000));
   }else{
    const recoverableExitGap=classifyV4RecoverableExitFeedFailure(error,Date.now());
    if(recoverableExitGap){
    result=recoverableExitGap;
    deferredWaitMs=Math.max(15000,Number(process.env.V12_V4_TICK_INTERVAL_MS||60000));
    }else{
    const durable=store.read();
    const budget=classifyV4DaemonRateBudgetOutcome(error,durable);
    const recoverable=classifyV4RecoverableSafetyFailure(error,Date.now(),durable);
    if(recoverable){result=recoverable;deferredWaitMs=60000;}
    else if(budget){
     deferredWaitMs=budget.waitMs;
     result={status:budget.status,reason:budget.reason,eventTs:Date.now(),candidateCount:0,orderEnabled:false};
    }else throw error;
    }
   }
   }
  }
  if(tickCompleted){
   const tickCompletedAt=Date.now();
   await writeRunnerTickHeartbeat({
    runnerId:"V12_V4",runtimeSha:releaseSha,
    serviceUnit:String(process.env.V12_V4_SERVICE_UNIT??`disdex-v12-v4@${releaseSha}.service`).trim(),
    tickStartedAt,tickCompletedAt,status:result.status,reason:result.reason,
    newOrdersAllowed:result.orderEnabled===true&&classifyV4HealthSafetyState(result)==="HEALTHY",
   });
   lastCompletedTickAt=tickCompletedAt;
  }
  try{await writeV4DecisionTelemetry(releaseSha,operationMode,prepared,result,lastCompletedTickAt);}catch(error){
   console.error(JSON.stringify({level:"error",status:"V4_TELEMETRY_WRITE_FAILED",error:error instanceof Error?error.message:String(error)}));
  }
  const formalSource=prepared?.kind==="READY"?prepared.decision.candidates.find(candidate=>candidate.orderEnabled===false):undefined;
  const formalCycle=formalBridge.tick({runner:"V4",now:Date.now(),candidate:formalSource?formalCandidateFromSignal({
    id:[formalSource.symbol,formalSource.route,formalSource.eligibleEntryTs].join("|"),symbol:formalSource.symbol,
    side:formalSource.effectiveSide,route:formalSource.route,entryTs:formalSource.eligibleEntryTs,gross:formalSource.requestedGross,
  }):undefined});
  await writeV4Health(releaseSha,operationMode,result,lastCompletedTickAt);
  console.log(JSON.stringify({releaseSha,operationMode,timestamp:new Date().toISOString(),formalCycle:formalCycle.reason,...result,
   ...(deferredWaitMs?{retryAfterMs:deferredWaitMs}:{}),hadLockContention}));
  if(!daemon||shutdown.signal.aborted)break;
  // Persistent lock contention retries quickly, while a resolved collision gets
  // one phase-shifted normal tick so V4 does not re-align with the same peer.
  const normalWait=Math.max(15000,Number(process.env.V12_V4_TICK_INTERVAL_MS||60000));
  const nextDelay=result.status==="locked"?15000:
   deferredWaitMs>0?Math.max(1000,deferredWaitMs):
   normalWait+(hadLockContention?7000:0);
  await waitForV4Daemon(nextDelay,shutdown.signal);
 }while(!shutdown.signal.aborted);
}
if(process.argv[1]?.includes("v12-v4-production-runner"))
 main().catch(error=>{
  console.error(JSON.stringify({level:"fatal",status:"V4_RUNNER_FAILED_CLOSED",
   error:error instanceof Error?error.message:String(error)}));
  process.exitCode=2;
 });
