import {V4EntrySafetyBlock} from "../lib/v12-v4-entry-safety";
import test from "node:test";
import assert from "node:assert/strict";
import {mkdtempSync,rmSync,writeFileSync,readFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {FileAccountOrderLock} from "../lib/disdex-account-order-lock";
import {V4ExecutionStore,advanceV4Intent,v4OrderIdentity,type V4ExecutionDocument} from "../lib/v12-v4-execution-store";
import {V4RunnerEngine,hasUnresolvedV4EntryLifecycle,isReconciliableV4EntryIntent,classifyV4StaleExitDecisionFailure,classifyV4AccountLeaseRenewalFailure,classifyV4MarketDataReadFailure} from "../lib/v12-v4-runner-engine";
import {FreshMarginGuardPreOrderRejection} from "../lib/direct-trade-executor";
import {AsterApiError} from "../lib/aster-v3-client";
import {readPendingExposureRegistry} from "../lib/disdex-pending-exposure-registry";
import {v4PeerPendingRegistry} from "../lib/v12-v4-shared-reservations";
import {classifyV4HealthSafetyState,classifyV4RecoverableSafetyFailure} from "../scripts/v12-v4-production-runner";
const sha="a".repeat(40);
const families=["V12","PENGU","Q102","V52","FET","HYPE_LONG","IDLE","RESIDUAL"] as const;

test("unresolved V4 entry lifecycle blocks fresh candidate admission",()=>{
 const doc:any={
  intents:{cid:{action:"ENTRY",stage:"UNKNOWN"}},
  state:{legs:{leg:{status:"PENDING_ENTRY",reservationUsd:10}}},
 };
 assert.equal(hasUnresolvedV4EntryLifecycle(doc),true);
 assert.equal(hasUnresolvedV4EntryLifecycle({intents:{cid:{action:"ENTRY",stage:"TERMINAL"}},state:{legs:{leg:{status:"OPEN",reservationUsd:0}}}} as any),false);
});
test("already accounted and protected terminal V4 entries do not reconcile again after restart",()=>{
 assert.equal(isReconciliableV4EntryIntent({action:"ENTRY",stage:"TERMINAL"}),false);
 assert.equal(isReconciliableV4EntryIntent({action:"ENTRY",stage:"UNKNOWN"}),true);
 assert.equal(isReconciliableV4EntryIntent({action:"STOP",stage:"ACKNOWLEDGED"}),false);
});
test("terminal venue ACK with unresolved V4 fill or protection is selected after restart",()=>{
 const intent={action:"ENTRY",stage:"TERMINAL",legId:"leg"} as const;
 const state=(status:string,phase:string)=>({
  state:{legs:{leg:{status}}},protections:{leg:{phase}},
 }) as unknown as Pick<V4ExecutionDocument,"state"|"protections">;
 assert.equal(isReconciliableV4EntryIntent(intent,state("PENDING_ENTRY","ENTRY_SENT")),true);
 assert.equal(isReconciliableV4EntryIntent(intent,state("OPEN","ENTRY_SENT")),true);
 assert.equal(isReconciliableV4EntryIntent(intent,state("OPEN","ENTRY_FILLED_STOP_PENDING")),true);
 assert.equal(isReconciliableV4EntryIntent(intent,state("OPEN","STOP_CONFIRMED")),false);
 assert.equal(isReconciliableV4EntryIntent(intent,state("OPEN","STOP_SENT_UNKNOWN")),false);
 assert.equal(isReconciliableV4EntryIntent(intent,state("CLOSED","CLOSED")),false);
});
test("restart reconciles a terminal ENTRY by ID, then protects the fill before another cycle",async()=>{
 const steps:string[]=[];
 const entry={action:"ENTRY",stage:"TERMINAL",legId:"leg",clientOrderId:"cid"};
 const leg={id:"leg",status:"PENDING_ENTRY",qty:0,reservationUsd:10};
 const protection={phase:"ENTRY_SENT"};
 const doc={intents:{cid:entry},state:{legs:{leg},journal:[]},protections:{leg:protection}};
 const engine=new V4RunnerEngine({store:{read:()=>doc}} as any) as any;
 engine.commitProtection=(_leg:string,phase:string)=>{steps.push(phase);protection.phase=phase;};
 engine.ensureResidentProtection=async()=>{steps.push("protect");protection.phase="STOP_CONFIRMED";return true;};
 const dispatcher={reconcile:async (id:string)=>{assert.equal(id,"cid");steps.push("query");return {status:"FILLED"};}};
 const cycle={reconcileEntry:async (id:string)=>{
  assert.equal(id,"cid");steps.push("signed-fills");Object.assign(leg,{status:"OPEN",qty:2.24,reservationUsd:0});
 }};
 await engine.reconcileEntriesAndProtection(dispatcher,cycle);
 await engine.reconcileEntriesAndProtection(dispatcher,cycle);
 assert.deepEqual(steps,["query","signed-fills","ENTRY_FILLED_STOP_PENDING","protect"]);
 assert.equal(hasUnresolvedV4EntryLifecycle(doc as unknown as V4ExecutionDocument),false);
});
test("terminal V4 intents do not block flat market-data preparation",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"v4-terminal-flat-"));
 try{
  const store=new V4ExecutionStore(join(dir,"orders.json"),sha);
  store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const doc=store.read();
  const terminalId=v4OrderIdentity(sha,"BTCUSDT:ROUTE:SHORT:1","EXIT",0);
  store.commit(doc.revision,{...doc,intents:{
   [terminalId]:{clientOrderId:terminalId,legId:"BTCUSDT:ROUTE:SHORT:1",action:"EXIT",sequence:0,stage:"PREPARED",
    createdAt:1,updatedAt:1,command:{legId:"BTCUSDT:ROUTE:SHORT:1",action:"EXIT",sequence:0,symbol:"BTCUSDT",
     positionSide:"SHORT",quantity:1,price:100,signalTs:1}},
  } as any});
  const terminalDoc=store.read();
  store.commit(terminalDoc.revision,advanceV4Intent(terminalDoc,terminalId,"TERMINAL",2));
  let fetches=0;
  const engine=new V4RunnerEngine({store,fetchDecision:async()=>{fetches++;return {schema:"v12-v4-live-decision/v1",errors:[],candidateCount:0} as any}} as any);
  const prepared=await engine.prepareFlatMarketDecision();
  assert.equal(prepared?.kind,"READY");
  assert.equal(fetches,1);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("terminal V4 reduction intents are not re-queried on every tick",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"v4-terminal-reduction-"));
 try{
  const store=new V4ExecutionStore(join(dir,"orders.json"),sha);
  store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const doc=store.read();
  const terminalId=v4OrderIdentity(sha,"BTCUSDT:ROUTE:SHORT:1","EXIT",0);
  store.commit(doc.revision,{...doc,intents:{
   [terminalId]:{clientOrderId:terminalId,legId:"BTCUSDT:ROUTE:SHORT:1",action:"EXIT",sequence:0,stage:"PREPARED",
    createdAt:1,updatedAt:1,command:{legId:"BTCUSDT:ROUTE:SHORT:1",action:"EXIT",sequence:0,symbol:"BTCUSDT",
     positionSide:"SHORT",quantity:1,price:100,signalTs:1}},
  } as any});
  const terminalDoc=store.read();
  store.commit(terminalDoc.revision,advanceV4Intent(terminalDoc,terminalId,"TERMINAL",2));
  let reconciles=0;
  const engine=new V4RunnerEngine({store} as any);
  await (engine as any).reconcileReductions({reconcile:async()=>{reconciles++;return null;}},{reconcileExit:async()=>{}});
  assert.equal(reconciles,0);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("stale V4 exit decisions remain blocked review instead of terminating the daemon",()=>{
 const result=classifyV4StaleExitDecisionFailure(
  new Error("V4_STALE_EXIT_DECISION_REQUIRES_REVIEW:AAVEUSDT:REC_Y06_REV_D0_T72:SHORT:1792598400000"),
  1792859642887,
 );
 assert.deepEqual(result,{
  status:"blocked",
  reason:"V4_STALE_EXIT_REVIEW_REQUIRED:V4_STALE_EXIT_DECISION_REQUIRES_REVIEW:AAVEUSDT:REC_Y06_REV_D0_T72:SHORT:1792598400000",
  eventTs:1792859642887,
  candidateCount:0,
  orderEnabled:false,
 });
 assert.equal(classifyV4StaleExitDecisionFailure(new Error("OTHER_FAILURE")),undefined);
});
test("account lease renewal failure is a bounded blocked retry, never an order-enabled heartbeat",()=>{
 const eventTs=1792859642887;
 assert.deepEqual(classifyV4AccountLeaseRenewalFailure(new Error("V4_ACCOUNT_LEASE_RENEWAL_FAILED"),eventTs),{
  status:"blocked",
  reason:"V4_ACCOUNT_LEASE_RENEWAL_FAILED_RETRY:V4_ACCOUNT_LEASE_RENEWAL_FAILED",
  eventTs,
  candidateCount:0,
  orderEnabled:false,
  retryAfterMs:15000,
 });
 assert.equal(classifyV4AccountLeaseRenewalFailure(new Error("ACCOUNT_LOCK_NOT_OWNER"),eventTs),undefined);
});
test("startup exchange-read failures distinguish bounded transient retries from fatal integrity errors",()=>{
 const eventTs=1792859642887;
 for(const message of ["ECONNRESET","ETIMEDOUT","EAI_AGAIN","HTTP 503 /fapi/v3/exchangeInfo","HTTP 429 /fapi/v3/exchangeInfo"]){
  const result=classifyV4MarketDataReadFailure(new Error(message),eventTs);
  assert.equal(result?.status,"blocked",message);
  assert.equal(result?.reason,"V4_MARKET_DATA_UNAVAILABLE:"+message,message);
  assert.equal(result?.eventTs,eventTs,message);
  assert.equal(result?.candidateCount,0,message);
  assert.equal(result?.orderEnabled,false,message);
  assert.equal(result?.retryAfterMs,15000,message);
 }
 assert.equal(classifyV4MarketDataReadFailure(new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4200"),eventTs)?.status,"observing");
 for(const message of [
  "V4_MISSING_CONFIGURATION:ASTER_USER_ADDRESS",
  "V4_SIGNED_VENUE_CREDENTIALS_REQUIRED",
  "V4_TIME37_APPROVAL_SHA_MISSING_OR_MISMATCH",
  "V4_STATE_INTEGRITY_MISMATCH",
  "V4_SHARED_RISK_FATAL",
  "UNKNOWN_INFRASTRUCTURE_FAILURE",
 ]) assert.equal(classifyV4MarketDataReadFailure(new Error(message),eventTs),undefined,message);
});
test("transient wording alone never downgrades integrity, credential, approval, or risk failures",()=>{
 for(const message of [
  "V4_RISK_TEMPORARY_APPROVAL_REQUIRED",
  "V4_CREDENTIAL_TRANSIENT_FAILURE",
  "V4_STATE_INTEGRITY_TEMPORARY_MISMATCH",
  "UNKNOWN_TRANSIENT_INFRASTRUCTURE_FAILURE",
 ]) assert.equal(classifyV4MarketDataReadFailure(new Error(message)),undefined,message);
});
test("in-lease rate-budget saturation is BLOCKED when durable state is non-flat",()=>{
 const eventTs=1792859642887;
 const active={
  schema:2,releaseSha:sha,revision:0,
  state:{legs:{leg:{qty:1,status:"OPEN"}},journal:[],initial:{}},
  intents:{},protections:{},
 } as any;
 assert.deepEqual(classifyV4MarketDataReadFailure(
  new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4200"),eventTs,active),{
  status:"blocked",
  reason:"V4_RATE_BUDGET_RECONCILIATION_BLOCKED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:4200",
  eventTs,
  candidateCount:0,
  orderEnabled:false,
  retryAfterMs:15000,
 });
});
function peers(now:number){return families.map(kind=>({kind,programSha:sha,raw:{
 updatedAt:now,...(kind==="V12"?{schema:"v12-x1-all-runner-state/v2",strategyId:"V12_X1.00_ALL",mode:"LIVE",activePositions:[]}:
 kind==="V52"?{positions:{}}:kind==="IDLE"||kind==="HYPE_LONG"?{positions:[]}:kind==="PENGU"?{version:2,strategyId:"PENGU_DUAL_LS_V2_FINAL",mode:"LIVE",position:null}:{position:null})
}}));}
function attestedPeers(observedAt:number,updatedAt:number){return families.map(kind=>({kind,programSha:sha,raw:{
 updatedAt,...(kind==="V12"?{schema:"v12-x1-all-runner-state/v2",strategyId:"V12_X1.00_ALL",mode:"LIVE",activePositions:[]}:
 kind==="V52"?{positions:{}}:kind==="HYPE_LONG"?{schema:"disdex-hype-zec-long/v1",mode:"LIVE",positions:[]}:kind==="IDLE"?{positions:[]}:
 kind==="RESIDUAL"?{schema:"disdex-idle-residual-long-state/v1",position:null,pending:null,manualReview:null}:
 kind==="PENGU"?{version:2,strategyId:"PENGU_DUAL_LS_V2_FINAL",mode:"LIVE",position:null}:
 kind==="Q102"?{version:1,strategyId:"QUALITY102_CAUSAL_V1",position:null}:
 {schema:"fet-brk48-residual-state/v1",strategyId:"FET_BRK48_RESIDUAL",position:null})},
 service:{unit:`peer@${sha}.service`,active:true,retiredV12:false,observedAt,mainPid:123}
 }));}
test("runner takes real shared lock and signed account mark, then stays non-ordering with no signals",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"v4-engine-"));const now=Date.now();
 try{
  const store=new V4ExecutionStore(join(dir,"orders.json"),sha);
  store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,join(dir,"pending.json"));
  let apiReads=0,mutationCalls=0;
  const client:any={getBalances:async()=>{apiReads++;return [{asset:"USDT",balance:"1000",availableBalance:"1000"}]},
   getPositions:async()=>[],getOpenOrders:async()=>[],
   getUserTrades:async()=>[],getIncomeHistory:async()=>[]};
  let time=now;
  const engine=new V4RunnerEngine({store,accountLock:lock,adapter:{} as any,client,
   pendingRegistryPath:join(dir,"pending.json"),fetchPeers:async()=>peers(time),
   fetchExitFeed:async()=>({closed:[]}),
   fetchDecision:async()=>({schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",
    decisionTs:time-5000,capturedAtMs:time,sourceFingerprint:"1",candidateCount:0,filteredCount:0,
    sourceCount:0,nativeCoreEvents:[],entryAtrByCandidate:{},errors:[],candidates:[],filtered:[],
    orderEnabled:false,realOrderEnabledV4:0,tradingMutation:0}),
   assertAuthority:async()=>{mutationCalls++;throw Error("AUTHORITY_FORBIDDEN")},
   assertEntrySafety:async()=>{},
   assertSourceParity:async()=>{throw Error("SOURCE_PARITY_NOT_PROVEN")},
   requiredResidentStop:async()=>{throw Error("STOP_NOT_CERTIFIED")},
   quantityNormalizer:{} as any,referencePrice:async()=>{throw Error("NO_PRICE")},
   minimumVenueOrderNotional:async()=>{throw Error("NO_FILTER")},
   now:()=>time,
  });
  assert.equal((await engine.tick()).status,"observing");
  assert.equal(apiReads,1);assert.equal(mutationCalls,0);
  assert.equal(store.read().state.journal.length,1);
  time+=1000;
  assert.equal((await engine.tick()).status,"observing");
  assert.equal(store.read().state.journal.length,2);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("market-data prefetch failure stays fail-closed without terminating the V4 tick loop",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"v4-prefetch-failure-"));let time=Date.now();let mutationCalls=0,fetchAttempts=0;
 try{
  const store=new V4ExecutionStore(join(dir,"orders.json"),sha);
  store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,join(dir,"pending.json"));
  const client:any={getBalances:async()=>[{asset:"USDT",balance:"1000",availableBalance:"1000"}],
   getPositions:async()=>[],getOpenOrders:async()=>[],getUserTrades:async()=>[],getIncomeHistory:async()=>[]};
  const engine=new V4RunnerEngine({store,accountLock:lock,adapter:{} as any,client,
   pendingRegistryPath:join(dir,"pending.json"),fetchPeers:async()=>peers(time),
   fetchExitFeed:async()=>({closed:[]}),
   fetchDecision:async()=>{fetchAttempts++;throw Error("V4_H1_WARMUP_INSUFFICIENT:APTUSDT")},
   assertAuthority:async()=>{mutationCalls++;throw Error("AUTHORITY_FORBIDDEN")},
   assertEntrySafety:async()=>{},assertSourceParity:async()=>{},
   requiredResidentStop:async()=>{throw Error("STOP_NOT_CERTIFIED")},
   quantityNormalizer:{} as any,referencePrice:async()=>{throw Error("NO_PRICE")},
   minimumVenueOrderNotional:async()=>{throw Error("NO_FILTER")},now:()=>time,
  });
  const prepared=await engine.prepareFlatMarketDecision();
  assert.equal(prepared?.kind,"FAILED");
  const result=await engine.tick(prepared);
  assert.equal(result.status,"observing");
  assert.equal(result.reason,"V4_MARKET_DATA_UNAVAILABLE:V4_H1_WARMUP_INSUFFICIENT:APTUSDT");
  assert.equal(result.orderEnabled,false);
  assert.equal(mutationCalls,0);
  assert.equal(store.read().state.journal.length,1,"signed account reconciliation completes before fail-closed observation");
  time+=60_000;
  const retryPrepared=await engine.prepareFlatMarketDecision();
  const retry=await engine.tick(retryPrepared);
  assert.equal(retry.status,"observing","a later failed source read remains a tick result, not a process-fatal throw");
  assert.equal(retry.orderEnabled,false);
  assert.equal(fetchAttempts,2);
  assert.equal(mutationCalls,0);
  assert.equal(store.read().state.journal.length,2);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("refreshes peer attestation after slow signed account reads",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"v4-peer-refresh-"));let time=Date.now(),peerCalls=0;
 try{
  const store=new V4ExecutionStore(join(dir,"orders.json"),sha);
  store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,join(dir,"pending.json"));
  const client:any={
   getBalances:async()=>{await Promise.resolve();time+=16_000;return [{asset:"USDT",balance:"1000",availableBalance:"1000"}]},
   getPositions:async()=>[],getOpenOrders:async()=>[],getUserTrades:async()=>[],getIncomeHistory:async()=>[],
  };
  const engine=new V4RunnerEngine({store,accountLock:lock,adapter:{} as any,client,
   pendingRegistryPath:join(dir,"pending.json"),
   fetchPeers:async()=>{peerCalls++;return attestedPeers(time,time-121_000)},
   fetchExitFeed:async()=>({closed:[]}),fetchDecision:async()=>({
    schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",decisionTs:time-5_000,
    capturedAtMs:time,sourceFingerprint:"peer-refresh",candidateCount:0,filteredCount:0,sourceCount:0,
    nativeCoreEvents:[],entryAtrByCandidate:{},errors:[],candidates:[],filtered:[],orderEnabled:false,
    realOrderEnabledV4:0,tradingMutation:0,
   }),
   assertAuthority:async()=>{throw Error("AUTHORITY_FORBIDDEN")},assertEntrySafety:async()=>{},assertSourceParity:async()=>{},
   requiredResidentStop:async()=>{throw Error("STOP_NOT_CERTIFIED")},quantityNormalizer:{} as any,
   referencePrice:async()=>{throw Error("NO_PRICE")},minimumVenueOrderNotional:async()=>{throw Error("NO_FILTER")},now:()=>time,
  });
  const result=await engine.tick();
  assert.equal(result.status,"observing");
  assert.equal(result.orderEnabled,false);
  assert.equal(peerCalls,2,"peer service/state attestation must be refreshed after slow account reads");
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("candidate source errors and stale data remain fail-closed observations",async()=>{
 const now=Date.now(),dir=mkdtempSync(join(tmpdir(),"v4-invalid-decision-"));
 try{
  for(const scenario of [
   {name:"partial source errors",capturedAtMs:now,errors:["APTUSDT:INVALID_SIGNED_H1_CANDLE"],reason:"V4_MARKET_DATA_UNAVAILABLE:APTUSDT:INVALID_SIGNED_H1_CANDLE"},
   {name:"stale snapshot",capturedAtMs:now-136*60_000,errors:[],reason:"V4_MARKET_DATA_UNAVAILABLE:V4_DECISION_SNAPSHOT_STALE"},
  ]){
   const caseDir=join(dir,scenario.name.replaceAll(" ","-"));const store=new V4ExecutionStore(join(caseDir,"orders.json"),sha);
   store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
   const lock=new FileAccountOrderLock(join(caseDir,"account.lock"),120000,join(caseDir,"pending.json"));
   const client:any={getBalances:async()=>[{asset:"USDT",balance:"1000",availableBalance:"1000"}],
    getPositions:async()=>[],getOpenOrders:async()=>[],getUserTrades:async()=>[],getIncomeHistory:async()=>[]};
   const decision={schema:"v12-v4-live-decision/v1" as const,policyId:"V2_M150_D05_CORE_NATIVE" as const,
    decisionTs:now-5000,capturedAtMs:scenario.capturedAtMs,sourceFingerprint:"test",candidateCount:0,
    filteredCount:0,sourceCount:0,nativeCoreEvents:[],entryAtrByCandidate:{},errors:scenario.errors,
    candidates:[],filtered:[],orderEnabled:false as const,realOrderEnabledV4:0 as const,tradingMutation:0 as const};
   const engine=new V4RunnerEngine({store,accountLock:lock,adapter:{} as any,client,
    pendingRegistryPath:join(caseDir,"pending.json"),fetchPeers:async()=>peers(now),fetchExitFeed:async()=>({closed:[]}),
    fetchDecision:async()=>decision,assertAuthority:async()=>{throw Error("AUTHORITY_FORBIDDEN")},
    assertEntrySafety:async()=>{},assertSourceParity:async()=>{},requiredResidentStop:async()=>{throw Error("STOP_NOT_CERTIFIED")},
    quantityNormalizer:{} as any,referencePrice:async()=>{throw Error("NO_PRICE")},minimumVenueOrderNotional:async()=>{throw Error("NO_FILTER")},now:()=>now});
   const result=await engine.tick();
   assert.equal(result.status,"observing",scenario.name);
   assert.equal(result.reason,scenario.reason,scenario.name);
   assert.equal(result.orderEnabled,false,scenario.name);
   assert.equal(store.read().state.journal.length,1,scenario.name);
  }
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("mock Aster dispatch reaches signed entry fill, STOP, and shared reservation retirement",async()=>{
 const fixture=(await import("./fixtures/v12-v4-native-route-20261009.json")).default;
 const {adaptProductionCandidates}=await import("../lib/v12-v4-production-features");
 const {readPendingExposureRegistry}=await import("../lib/disdex-pending-exposure-registry");
 const {productionExitSpec}=await import("../lib/v12-v4-production-lifecycle");
 const candidate=adaptProductionCandidates({...fixture,source:{...fixture.source,side:"SHORT",sourceEngine:"buildV12Signals"}}).candidates[0];
 let time=candidate.eligibleEntryTs+5000;const dir=mkdtempSync(join(tmpdir(),"v4-fullcycle-"));
 try{
  const store=new V4ExecutionStore(join(dir,"state.json"),sha);
  store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,join(dir,"pending.json"));
  let submitted=0,stops=0,exits=0,positionQty=0,exitFeed:any={closed:[]};
  let venueExitDrift=false,cancelCount=0;const orders=new Map<string,any>(),fills:any[]=[];
  const adapter:any={client:{getOrder:async(_s:string,cid:string)=>orders.get(cid)},
   executor:{},normalizeStopPrice:async(_s:string,p:number)=>({price:Math.round(p*100)/100,text:p.toFixed(2)}),
   cancel:async(cid:string)=>{cancelCount++;orders.delete(cid);},
   executeEntry:async(x:any)=>{
    submitted++;const qty=x.quantity,id=51;positionQty=qty*(x.side==="LONG"?1:-1);
    orders.set(x.clientOrderId,{symbol:x.symbol,clientOrderId:x.clientOrderId,orderId:id,
     status:"FILLED",side:x.side==="LONG"?"BUY":"SELL",origQty:String(qty),
     executedQty:String(qty),avgPrice:"99",cumQuote:String(qty*99)});
    fills.push({symbol:x.symbol,id:91,orderId:id,side:x.side==="LONG"?"BUY":"SELL",
     price:"99",qty:String(qty),commission:"0",commissionAsset:"USDT",time});
    return {status:"FILLED",executionUnknown:false};
   },
   placeStopMarket:async(x:any)=>{
    stops++;orders.set(x.clientOrderId,{...x,orderId:52,status:"NEW",type:"STOP_MARKET",
     origQty:String(x.quantity),executedQty:"0",avgPrice:"0",cumQuote:"0"});
    return {acknowledged:true,orderId:"52"};
   },
   executeExit:async(x:any)=>{
    exits++;const qty=x.quantity,id=53;positionQty=0;
    const side=x.positionSide==="LONG"?"SELL":"BUY";
    orders.set(x.clientOrderId,{symbol:x.symbol,clientOrderId:x.clientOrderId,
     orderId:id,status:"FILLED",side,reduceOnly:true,origQty:String(qty),
     executedQty:String(qty),avgPrice:"100",cumQuote:String(qty*100)});
    fills.push({symbol:x.symbol,id:92,orderId:id,side,price:"100",qty:String(qty),
     commission:"0",commissionAsset:"USDT",time});
    return {status:"FILLED",executionUnknown:false};
   },
  };
  const client:any={getBalances:async()=>[{asset:"USDT",balance:"1000",availableBalance:"1000"}],
   getPositions:async()=>{
    const signedQty=exits>0&&venueExitDrift?0.25:positionQty;
    return signedQty?[{symbol:candidate.symbol,positionAmt:String(signedQty),markPrice:"100",unRealizedProfit:"0"}]:[];
   },
   getOpenOrders:async()=>[...orders.values()].filter(o=>o.status==="NEW"),
   getUserTrades:async()=>fills,getIncomeHistory:async()=>[]};
  const atrKey=[candidate.symbol,candidate.route,candidate.effectiveSide,candidate.eligibleEntryTs].join("|");
  const runner=new V4RunnerEngine({store,accountLock:lock,adapter,client,
   pendingRegistryPath:join(dir,"pending.json"),fetchPeers:async()=>peers(time),
   fetchExitFeed:async()=>exitFeed,fetchDecision:async()=>({
    schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",
    decisionTs:candidate.eligibleEntryTs,capturedAtMs:time,sourceFingerprint:"mock-signed-fixture",
    candidateCount:1,filteredCount:0,sourceCount:1,nativeCoreEvents:[],
    entryAtrByCandidate:{[atrKey]:1},errors:[],candidates:[candidate],filtered:[],
    orderEnabled:false,realOrderEnabledV4:0,tradingMutation:0,
   }),
   assertAuthority:async()=>{},assertEntrySafety:async()=>{},assertSourceParity:async()=>{},
   requiredResidentStop:async({entryPrice}:any)=>candidate.effectiveSide==="LONG"?entryPrice*.92:entryPrice*1.08,
   quantityNormalizer:{normalizeMarketQuantity:async(_s:string,q:number,p:number)=>({quantity:q,notional:q*p})} as any,
   referencePrice:async()=>100,minimumVenueOrderNotional:async()=>5,now:()=>time,
  });
  const result=await runner.tick();
  assert.equal(result.status,"submitted");
  assert.equal(submitted,1);assert.equal(stops,1);
  const activeStop=[...orders.values()].find(o=>o.type==="STOP_MARKET");
  assert.ok(activeStop);
  const expectedStop=candidate.effectiveSide==="LONG"?99*.92:99*1.08;
  assert.ok(Math.abs(Number(activeStop.stopPrice)-expectedStop)<1e-7);
  const leg=Object.values(store.read().state.legs)[0];
  assert.equal(leg.status,"OPEN");assert.ok(leg.qty>0);
  const registry=await readPendingExposureRegistry(join(dir,"pending.json"));
  assert.equal(registry.entries.filter(x=>x.status!=="RELEASED").length,0);
  const spec=productionExitSpec(candidate.route);
  const end=candidate.eligibleEntryTs+spec.hours*3600000;
  exitFeed={closed:Array.from({length:spec.hours},(_,i)=>({openTs:candidate.eligibleEntryTs+i*3600000,
   open:100,high:100.1,low:99.9,close:100})),nextOpens:[{ts:end,price:100}]};
  time=end+5000;
  venueExitDrift=true;
  await assert.rejects(runner.tick(),/V4_SHARED_SYMBOL_EXIT_VENUE_QTY_DRIFT/);
  assert.equal(exits,1);
  assert.equal(cancelCount,0,"unreconciled broker net quantity must not retire the STOP");
  assert.equal(store.read().state.legs[leg.id].status,"CLOSED");
  assert.equal([...orders.values()].filter(o=>o.status==="NEW").length,1);
  // Once the signed venue inventory is reconciled, restart retirement safely
  // cancels the orphan STOP without a second EXIT mutation.
  venueExitDrift=false;
  time+=1000; // A restart receives a fresh signed account-mark event ID.
  const recovered=await runner.tick();
  assert.equal(recovered.status,"observing");
  assert.equal(exits,1);
  assert.equal(cancelCount,1);
  assert.equal([...orders.values()].filter(o=>o.status==="NEW").length,0);
 }finally{rmSync(dir,{recursive:true,force:true});}
});

async function protectionRecoveryHarness(
 mode:"UNKNOWN_STOP_ACK"|"PARTIAL_GROWTH"|"FULL_ENTRY",
 ledgerDelay?:{beforeSizingMs:number; refreshedBalance:number;refreshError?:Error},
){
 const fixture=(await import("./fixtures/v12-v4-native-route-20261009.json")).default;
 const {adaptProductionCandidates}=await import("../lib/v12-v4-production-features");
 const candidate=adaptProductionCandidates({...fixture,source:{...fixture.source,side:"SHORT",sourceEngine:"buildV12Signals"}}).candidates[0];
 let time=candidate.eligibleEntryTs+5000;
 const dir=mkdtempSync(join(tmpdir(),"v4-protection-recovery-"));
 const store=new V4ExecutionStore(join(dir,"state.json"),sha);
 store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
 const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,join(dir,"pending.json"));
 const orders=new Map<string,any>(),fills:any[]=[];
 const otherPositions=new Map<string,number>();
 let entrySends=0,stopSends=0,cancels=0,positionQty=0,firstStop=true,decisionFailure:Error|undefined;
 let entryHistoryHidden=false;
 let balance=1000,signedBalanceReads=0,delayed=false;
 const adapter:any={
  client:{getOrder:async(_s:string,cid:string)=>orders.get(cid)},
  executor:{},
  normalizeStopPrice:async(_s:string,p:number)=>({price:Math.round(p*100)/100,text:p.toFixed(2)}),
  cancel:async(cid:string)=>{cancels++;const o=orders.get(cid);if(o)o.status="CANCELED";},
  executeEntry:async(x:any)=>{
   entrySends++;const full=x.quantity,qty=mode==="PARTIAL_GROWTH"?full/2:full,id=700+entrySends;
   const signedQty=qty*(x.side==="LONG"?1:-1);
   if(x.symbol===candidate.symbol)positionQty=signedQty;
   else otherPositions.set(x.symbol,signedQty);
   orders.set(x.clientOrderId,{symbol:x.symbol,clientOrderId:x.clientOrderId,orderId:id,
    status:mode==="PARTIAL_GROWTH"?"PARTIALLY_FILLED":"FILLED",side:x.side==="LONG"?"BUY":"SELL",
    type:"MARKET",positionSide:"BOTH",reduceOnly:false,origQty:String(full),executedQty:String(qty),avgPrice:"99",cumQuote:String(qty*99),updateTime:time});
   fills.push({symbol:x.symbol,id:800+entrySends,orderId:id,side:x.side==="LONG"?"BUY":"SELL",
    price:"99",qty:String(qty),commission:"0",commissionAsset:"USDT",time});
   return {status:mode==="PARTIAL_GROWTH"?"PARTIALLY_FILLED":"FILLED",executionUnknown:false};
  },
  placeStopMarket:async(x:any)=>{
   stopSends++;const id=710+stopSends;
   orders.set(x.clientOrderId,{...x,orderId:id,status:"NEW",type:"STOP_MARKET",
    side:x.side,reduceOnly:true,origQty:String(x.quantity),executedQty:"0",
    avgPrice:"0",cumQuote:"0",stopPrice:String(x.stopPrice)});
   if(mode==="UNKNOWN_STOP_ACK"&&firstStop){firstStop=false;throw Error("simulated response loss after venue accept");}
   return {acknowledged:true,orderId:String(id)};
  },
  executeExit:async()=>{throw Error("UNEXPECTED_EXIT")},
 };
 const client:any={
  getBalances:async()=>{
   signedBalanceReads++;
   if(delayed&&ledgerDelay?.refreshError)throw ledgerDelay.refreshError;
   return [{asset:"USDT",balance:String(balance),availableBalance:String(balance)}];
  },
  getPositions:async(symbol?:string)=>[[candidate.symbol,positionQty] as const,...otherPositions]
   .filter(([name,qty])=>qty&&(!symbol||name===symbol))
   .map(([name,qty])=>({symbol:name,positionAmt:String(qty),markPrice:"100",unRealizedProfit:"0"})),
  getOpenOrders:async(symbol?:string)=>[...orders.values()]
   .filter(o=>(!symbol||o.symbol===symbol)&&["NEW","PARTIALLY_FILLED"].includes(o.status)),
  getUserTrades:async()=>entryHistoryHidden?[]:fills,
  getIncomeHistory:async()=>[],
 };
 const atrKey=[candidate.symbol,candidate.route,candidate.effectiveSide,candidate.eligibleEntryTs].join("|");
 const engine=new V4RunnerEngine({store,accountLock:lock,adapter,client,
  pendingRegistryPath:join(dir,"pending.json"),fetchPeers:async()=>peers(time),
  fetchExitFeed:async()=>({closed:[]}),
  fetchDecision:async()=>{if(decisionFailure)throw decisionFailure;return {schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",
   decisionTs:candidate.eligibleEntryTs,capturedAtMs:time,sourceFingerprint:"recovery-fixture",
   candidateCount:1,filteredCount:0,sourceCount:1,nativeCoreEvents:[],
   entryAtrByCandidate:{[atrKey]:1},errors:[],candidates:[candidate],filtered:[],
   orderEnabled:false,realOrderEnabledV4:0,tradingMutation:0};},
  assertAuthority:async()=>{},assertEntrySafety:async()=>{},assertSourceParity:async()=>{},
  requiredResidentStop:async({entryPrice}:any)=>candidate.effectiveSide==="LONG"?entryPrice*.92:entryPrice*1.08,
  quantityNormalizer:{normalizeMarketQuantity:async(_s:string,q:number,p:number)=>({quantity:q,notional:q*p})} as any,
  referencePrice:async()=>{
   if(ledgerDelay&&!delayed){
    delayed=true;
    time+=ledgerDelay.beforeSizingMs;
    balance=ledgerDelay.refreshedBalance;
   }
   return 100;
  },
  minimumVenueOrderNotional:async()=>5,now:()=>time,
 });
 return {dir,store,engine,orders,fills,candidate,
  get time(){return time},set time(v:number){time=v},
  set entryHistoryHidden(v:boolean){entryHistoryHidden=v},
  failDecision(error:Error){decisionFailure=error},
  get entrySends(){return entrySends},get stopSends(){return stopSends},get cancels(){return cancels},
  get signedBalanceReads(){return signedBalanceReads},
  get positionQty(){return positionQty},set positionQty(v:number){positionQty=v}};
}

test("V4 admits a signed account mark exactly 180 seconds old",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH",{beforeSizingMs:180_000,refreshedBalance:800});
 try{
  const result=await h.engine.tick();
  assert.equal(result.status,"submitted",result.reason);
  assert.equal(h.signedBalanceReads,1);
  assert.equal(h.store.read().state.equityUsd,1000);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("V4 refreshes a signed ledger older than 180 seconds before building and dispatching the entry",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH",{beforeSizingMs:180_001,refreshedBalance:800});
 try{
  const result=await h.engine.tick();
  assert.equal(result.status,"submitted",result.reason);
  const doc=h.store.read();
  const entry=Object.values(doc.intents).find(i=>i.action==="ENTRY");
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
  assert.ok(h.signedBalanceReads>=2);
  assert.equal(doc.state.equityUsd,800);
  assert.ok(entry);
  assert.equal(Number(h.orders.get(entry.clientOrderId)?.origQty),800*h.candidate.requestedGross/100);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("V4 rechecks the DD limit against the fresh ledger before any entry intent or order",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH",{beforeSizingMs:189_321,refreshedBalance:650});
 try{
  const result=await h.engine.tick();
  assert.equal(result.status,"blocked");
  assert.equal(result.reason,"V4_ENTRY_ADMISSION_HOLD:V4_SHARED_RESERVATION_HOLD");
  assert.equal(h.store.read().state.equityUsd,650);
  assert.ok(h.store.read().state.maxDrawdown>0.30);
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  assert.deepEqual(h.store.read().intents,{});
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("V4 never creates an entry intent if the signed refresh fails",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH",{
  beforeSizingMs:180_001,refreshedBalance:800,refreshError:new Error("signed account read failed"),
 });
 try{
  await assert.rejects(h.engine.tick(),/signed account read failed/);
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  assert.equal(h.cancels,0);
  assert.deepEqual(h.store.read().intents,{});
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("V4 skips an expired signal after refreshing the signed ledger",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH",{beforeSizingMs:15*60_000,refreshedBalance:800});
 try{
  const result=await h.engine.tick();
  assert.equal(result.reason,"NO_FRESH_NON_DUPLICATE_CANDIDATE");
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  assert.deepEqual(h.store.read().intents,{});
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("a revision change after market preparation forbids submission from the old decision",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  const prepared=await h.engine.prepareFlatMarketDecision();
  const doc=h.store.read();
  h.store.commit(doc.revision,doc);
  const result=await h.engine.tick(prepared);
  assert.equal(result.reason,"V4_ENTRY_STATE_CHANGED_REPREPARE");
  assert.equal(h.signedBalanceReads,1,"the protective reconciliation still uses signed venue data");
  assert.equal(h.entrySends,0);
  assert.deepEqual(h.store.read().intents,{});
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("a fresh distinct-symbol entry survives funding and read-back of an unchanged held STOP",async()=>{
 const h=await protectionRecoveryHarness("FULL_ENTRY");
 try{
  const first=await h.engine.tick();
  assert.equal(first.status,"submitted",first.reason);
  const before=h.store.read();
  const held=Object.values(before.state.legs)[0];
  const stop=before.protections[held.id];
  assert.equal(stop.phase,"STOP_CONFIRMED");
  const next={...h.candidate,symbol:h.candidate.symbol==="INJUSDT"?"ETHUSDT":"INJUSDT"};
  const fetch=h.engine.deps.fetchDecision;
  h.engine.deps.fetchDecision=async()=>{
   const decision=await fetch();
   h.time+=1; // The entry pass must reconcile fresh funding again.
   return {...decision,candidates:[next],entryAtrByCandidate:{
    [[next.symbol,next.route,next.effectiveSide,next.eligibleEntryTs].join("|")]:1,
   }};
  };
  h.time+=60_000;
  const result=await h.engine.tick();
  assert.equal(result.status,"submitted",result.reason);
  const current=h.store.read();
  assert.equal(current.state.legs[held.id].qty,held.qty);
  assert.deepEqual(current.protections[held.id],stop);
  assert.equal(h.orders.get(stop.stopClientOrderId!)?.status,"NEW");
  assert.ok(current.state.journal.slice(before.state.journal.length).some(e=>e.type==="FUNDING_SCAN"));
  assert.ok(Object.values(current.state.legs).some(l=>l.candidate.symbol===next.symbol&&l.qty>0&&
   current.protections[l.id]?.phase==="STOP_CONFIRMED"));
  assert.equal(h.entrySends,2);
  assert.equal(h.stopSends,2);
  assert.equal(h.cancels,0);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("a concurrent V4 book change during signed funding retries without appending a scan or sending an entry",async()=>{
 const h=await protectionRecoveryHarness("FULL_ENTRY");
 try{
  const first=await h.engine.tick();
  assert.equal(first.status,"submitted",first.reason);
  const book=h.store.read();
  h.time+=60_000;
  h.engine.deps.client.getIncomeHistory=async()=>{
   const current=h.store.read();
   h.store.commit(current.revision,current);
   return [];
  };
  const result=await h.engine.tick();
  assert.equal(result.reason,"V4_FUNDING_LEDGER_RETRY");
  assert.deepEqual(h.store.read().state.journal,book.state.journal);
  assert.deepEqual(h.store.read().protections,book.protections);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
  assert.equal(h.cancels,0);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("a signed unowned open order on the entry symbol blocks before placing a new order",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  h.orders.set("manual-entry",{symbol:h.candidate.symbol,clientOrderId:"manual-entry",status:"NEW"});
  const result=await h.engine.tick();
  assert.equal(result.reason,"V4_ENTRY_SIGNED_ORDER_OWNERSHIP_UNRESOLVED");
  assert.equal(h.entrySends,0);
  assert.deepEqual(h.store.read().intents,{});
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("an entry that expires while revalidating the lease is retired locally without sending",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  const lock=h.engine.deps.accountLock,acquire=lock.acquire.bind(lock);
  let delayed=false;
  lock.acquire=async(...args)=>{
   const lease=await acquire(...args);
   if(!lease)return lease;
   const renew=lease.renew.bind(lease);
   lease.renew=async()=>{
    if(!delayed&&Object.values(h.store.read().intents).some(i=>i.stage==="SUBMITTING")){
     delayed=true;
     h.time+=15*60_000;
    }
    return renew();
   };
   return lease;
  };
  const result=await h.engine.tick();
  assert.equal(result.reason,"V4_ENTRY_PRE_SUBMIT_REJECTED:V4_ENTRY_CANDIDATE_EXPIRED");
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  assert.equal(Object.values(h.store.read().intents)[0].stage,"TERMINAL");
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("a failed fresh Margin Guard check retires only the unsent V4 entry and keeps processing",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  h.engine.deps.adapter.executeEntry=async()=>{
   throw new FreshMarginGuardPreOrderRejection(new Error("JSONDecodeError: Extra data"));
  };
  const result=await h.engine.tick();
  assert.equal(result.status,"blocked");
  assert.equal(result.reason,"V4_ENTRY_PRE_SUBMIT_REJECTED:V4_ENTRY_MARGIN_GUARD_REJECTED");
  assert.equal(result.orderEnabled,false);
  const doc=h.store.read(), [intent]=Object.values(doc.intents);
  assert.equal(intent.stage,"TERMINAL");
  assert.equal(doc.state.legs[intent.legId].status,"CANCELLED");
  assert.equal(doc.protections[intent.legId].phase,"CLOSED");
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  const reservations=await readPendingExposureRegistry(h.engine.deps.pendingRegistryPath);
  assert.ok(reservations.entries.length>0);
  assert.ok(reservations.entries.every(entry=>entry.status==="RELEASED"));
  h.time+=1_000;
  await h.engine.tick();
  assert.equal(h.entrySends,0);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("only the explicitly unsent DD rejection releases the V4 reservation",async()=>{
 for(const tagged of [true,false]){
  const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
  try{
   h.engine.deps.adapter.client.getOrder=async()=>{throw new AsterApiError({status:400,code:-2013,message:"Order does not exist."});};
   h.engine.deps.adapter.executeEntry=async input=>({
    requestId:input.clientOrderId!,clientOrderId:input.clientOrderId!,symbol:input.symbol,side:"BUY",
    status:"REJECTED",requestedQuantity:input.quantity,submittedQuantity:0,executedQuantity:0,averagePrice:0,
    quoteQuantity:0,executionUnknown:false,reconciled:false,error:"STABLE4_LIVE_DD_MARK_UNVERIFIED",
    ...(tagged?{localPreTransmissionRejection:"STABLE4_DD" as const}:{}),
   });
   if(tagged){
    const result=await h.engine.tick();
    assert.equal(result.reason,"V4_ENTRY_PRE_SUBMIT_REJECTED:V4_ENTRY_DD_REJECTED");
    const doc=h.store.read(),[intent]=Object.values(doc.intents);
    assert.equal(intent.stage,"TERMINAL");
    assert.equal(doc.state.legs[intent.legId].status,"CANCELLED");
    assert.equal(doc.protections[intent.legId].phase,"CLOSED");
   }else{
    await assert.rejects(h.engine.tick(),/V4_AMBIGUOUS_ENTRY_NOT_ABSENT_PROOF/);
    assert.equal(Object.values(h.store.read().intents)[0].stage,"ACKNOWLEDGED");
   }
   const registry=await readPendingExposureRegistry(h.engine.deps.pendingRegistryPath);
   assert.equal(registry.entries.length,1);
   assert.equal(registry.entries[0].status,tagged?"RELEASED":"PENDING");
   assert.equal(h.entrySends,0);
   assert.equal(h.stopSends,0);
  }finally{rmSync(h.dir,{recursive:true,force:true});}
 }
});

test("a live protected leg is reconciled before any subsequent market fetch, which runs outside the lease",async()=>{
 const h=await protectionRecoveryHarness("UNKNOWN_STOP_ACK");
 try{
  await assert.rejects(h.engine.tick(),/simulated response loss after venue accept/);
  h.time+=1000;
  const fetch=h.engine.deps.fetchDecision;
  h.engine.deps.fetchDecision=async()=>{
   assert.equal(Object.values(h.store.read().protections)[0].phase,"STOP_CONFIRMED");
   const peer=await h.engine.deps.accountLock.acquire("OFFLINE_PEER_PROBE");
   assert.ok(peer,"market must not run under V4's shared lease");
   await peer.release();
   return fetch();
  };
  assert.equal((await h.engine.tick()).status,"observing");
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("peer review blocks a valid V4 candidate and a fresh tick resumes on the same engine",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  const fetchPeers=h.engine.deps.fetchPeers;
  let manualReview="IDLE_RUNNER_FAIL_CLOSED:fetch failed";
  h.engine.deps.fetchPeers=async()=>(await fetchPeers()).map(peer=>peer.kind==="IDLE"?
   {...peer,raw:{...peer.raw,manualReview}}:peer);
  const before=h.store.readVersioned().version;
  const blocked=await h.engine.tick();
  assert.equal(blocked.status,"blocked");
  assert.equal(blocked.reason,"PEER_PENDING_OR_MANUAL_REVIEW:IDLE");
  assert.equal(blocked.orderEnabled,false);
  assert.equal(classifyV4HealthSafetyState(blocked),"BLOCKED");
  assert.deepEqual(h.store.readVersioned().version,before);
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  assert.equal(h.cancels,0);
  const peerLease=await h.engine.deps.accountLock.acquire("OFFLINE_IDLE_RECONCILE");
  assert.ok(peerLease,"the peer must be able to reconcile between V4 ticks");
  await peerLease.release();
  const signedReads=h.signedBalanceReads;
  manualReview="";
  h.time+=1000;
  assert.equal((await h.engine.tick()).status,"submitted");
  assert.ok(h.signedBalanceReads>signedReads,"admission must re-read the signed account");
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("peer review leaves a resident V4 STOP intact",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  assert.equal((await h.engine.tick()).status,"submitted");
  const stop=Object.values(h.store.read().protections)[0];
  assert.equal(stop.phase,"STOP_CONFIRMED");
  const stopBefore={...h.orders.get(stop.stopClientOrderId!)};
  const fetchPeers=h.engine.deps.fetchPeers;
  h.engine.deps.fetchPeers=async()=>(await fetchPeers()).map(peer=>peer.kind==="IDLE"?
   {...peer,raw:{...peer.raw,pendingOrder:{action:"ENTRY"}}}:peer);
  h.time+=1000;
  const held=await h.engine.tick();
  assert.equal(held.status,"blocked");
  assert.equal(held.orderEnabled,false);
  assert.deepEqual(h.orders.get(stop.stopClientOrderId!),stopBefore);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
  assert.equal(h.cancels,0);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("concurrent cycles cannot transmit the same prepared entry twice",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  const prepared=await h.engine.prepareFlatMarketDecision();
  const results=await Promise.all([h.engine.tick(prepared),h.engine.tick(prepared)]);
  assert.equal(results.filter(r=>r.status==="submitted").length,1);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("in-lease decision read keeps a protected non-flat store BLOCKED on rate saturation",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  const first=await h.engine.tick();
  assert.equal(first.status,"submitted");
  let doc=h.store.read(),leg=Object.values(doc.state.legs)[0];
  const entry=Object.values(doc.intents).find(i=>i.legId===leg.id&&i.action==="ENTRY")!;
  const entryOrder=h.orders.get(entry.clientOrderId),extra=leg.requestedQty-leg.qty;
  entryOrder.status="FILLED";entryOrder.executedQty=String(leg.requestedQty);
  entryOrder.cumQuote=String(leg.requestedQty*99);entryOrder.avgPrice="99";
  h.fills.push({symbol:h.candidate.symbol,id:803,orderId:entryOrder.orderId,side:entryOrder.side,
   price:"99",qty:String(extra),commission:"0",commissionAsset:"USDT",time:h.time+500});
  h.positionQty=leg.requestedQty*(h.candidate.effectiveSide==="LONG"?1:-1);
  h.failDecision(new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4200"));
  h.time+=1000;
  const result=await h.engine.tick();
  assert.equal(result.status,"blocked");
  assert.equal(result.reason,"V4_RATE_BUDGET_RECONCILIATION_BLOCKED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:4200");
  assert.equal(result.orderEnabled,false);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("restart recovers venue-accepted STOP after response loss without duplicate ENTRY or STOP",async()=>{
 const h=await protectionRecoveryHarness("UNKNOWN_STOP_ACK");
 try{
  await assert.rejects(h.engine.tick(),/simulated response loss after venue accept/);
  assert.equal(h.entrySends,1);assert.equal(h.stopSends,1);
  const before=Object.values(h.store.read().protections)[0];
  assert.equal(before.phase,"STOP_SENT_UNKNOWN");
  h.time+=1000;
  const recovered=await h.engine.tick();
  assert.equal(recovered.status,"observing");
  assert.equal(h.entrySends,1,"restart must not resend ENTRY");
  assert.equal(h.stopSends,1,"readback of accepted STOP must prevent duplicate STOP send");
  const doc=h.store.read(),leg=Object.values(doc.state.legs)[0];
  assert.equal(doc.protections[leg.id].phase,"STOP_CONFIRMED");
  assert.equal(doc.protections[leg.id].protectedQty,leg.qty);
  assert.equal([...h.orders.values()].filter((o:any)=>o.status==="NEW"&&o.type==="STOP_MARKET").length,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("signed GET agent rejection preserves the resident STOP and the next cycle can reconcile",async()=>{
 const h=await protectionRecoveryHarness("FULL_ENTRY");
 try{
  assert.equal((await h.engine.tick()).status,"submitted");
  const stop=Object.values(h.store.read().protections)[0];
  const openStop={...h.orders.get(stop.stopClientOrderId!)};
  const signedRead=h.engine.deps.client.getPositions;
  h.time+=1000;
  h.engine.deps.client.getPositions=async()=>{throw new AsterApiError({
   status:400,path:"/fapi/v3/positionRisk",message:"No agent found",
  });};
  await assert.rejects(h.engine.tick(),error=>{
   const blocked=classifyV4RecoverableSafetyFailure(error,h.time);
   return blocked?.status==="blocked"&&blocked.orderEnabled===false;
  });
  assert.deepEqual(h.orders.get(stop.stopClientOrderId!),openStop);
  assert.equal(h.cancels,0);
  h.engine.deps.client.getPositions=async()=>{throw new AsterApiError({
   status:400,path:"/fapi/v3/order",message:"No agent found",executionUnknown:true,
  });};
  await assert.rejects(h.engine.tick(),error=>error instanceof AsterApiError&&error.executionUnknown);
  h.engine.deps.client.getPositions=signedRead;
  h.time+=1000;
  const recovered=await h.engine.tick();
  assert.equal(recovered.status,"observing",recovered.reason);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("an accepted ENTRY with delayed signed trades stays blocked, then protects without resending",async()=>{
 const h=await protectionRecoveryHarness("FULL_ENTRY");
 try{
  h.entryHistoryHidden=true;
  const first=await h.engine.tick();
  assert.equal(first.status,"blocked");
  assert.equal(first.reason,"V4_ENTRY_TRADE_HISTORY_RETRY");
  assert.equal(first.orderEnabled,false);
  assert.equal(first.retryAfterMs,15_000);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,0);
  const pendingPath=join(h.dir,"pending.json");
  assert.equal((await readPendingExposureRegistry(pendingPath)).entries.filter(x=>x.status!=="RELEASED").length,1);

  h.time+=95_000;
  const review=await h.engine.tick();
  assert.equal(review.reason,"V4_ENTRY_TRADE_HISTORY_REVIEW_REQUIRED");
  assert.equal(review.orderEnabled,false);
  assert.equal(review.retryAfterMs,60_000);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,0);

  h.entryHistoryHidden=false;
  h.time+=60_000;
  await h.engine.tick();
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
  const [leg]=Object.values(h.store.read().state.legs);
  const stop=h.store.read().protections[leg.id];
  assert.equal(stop.phase,"STOP_CONFIRMED");
  assert.equal(stop.protectedQty,leg.qty);
  assert.equal(h.orders.get(stop.stopClientOrderId!)?.reduceOnly,true);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("V4 restarts a terminal entry with a rounded signed average and installs exactly one resident STOP",async()=>{
 const h=await protectionRecoveryHarness("FULL_ENTRY");
 try{
  h.entryHistoryHidden=true;
  const first=await h.engine.tick();
  assert.equal(first.reason,"V4_ENTRY_TRADE_HISTORY_RETRY");
  const [intent]=Object.values(h.store.read().intents);
  assert.equal(intent.stage,"TERMINAL");
  const original=h.fills[0],quantity=Number(original.qty);
  const firstQty=quantity*.4,secondQty=quantity-firstQty;
  const firstPrice=99,secondPrice=99.00007;
  const quote=firstQty*firstPrice+secondQty*secondPrice;
  const order=h.orders.get(intent.clientOrderId);
  order.avgPrice=(quote/quantity).toFixed(5);
  order.cumQuote=String(quote);
  assert.ok(Math.abs(quote/quantity-Number(order.avgPrice))>Number(order.avgPrice)*1e-8);
  h.fills.splice(0,1,{...original,price:String(firstPrice),qty:String(firstQty)},
   {...original,id:original.id+1,price:String(secondPrice),qty:String(secondQty)});
  h.entryHistoryHidden=false;
  h.time+=15_000;

  const recoveredStore=new V4ExecutionStore(h.store.path,sha);
  const recovered=new V4RunnerEngine({...h.engine.deps,store:recoveredStore});
  await recovered.tick();
  const doc=recoveredStore.read(),leg=doc.state.legs[intent.legId];
  const protection=doc.protections[leg.id];
  assert.equal(leg.status,"OPEN");
  assert.equal(leg.qty,quantity);
  assert.equal(leg.entryNotional,quote);
  assert.equal(protection.phase,"STOP_CONFIRMED");
  assert.equal(protection.protectedQty,quantity);
  assert.equal(h.orders.get(protection.stopClientOrderId!)?.reduceOnly,true);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
  assert.equal(h.cancels,0);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("additional cumulative ENTRY fill re-arms larger STOP before retiring smaller STOP",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  const first=await h.engine.tick();
  assert.equal(first.status,"submitted");
  assert.equal(h.entrySends,1);assert.equal(h.stopSends,1);
  h.time+=1000;
  const waiting=await h.engine.tick();
  assert.equal(waiting.status,"blocked");
  assert.equal(waiting.reason,"V4_ENTRY_RECONCILIATION_REQUIRED");
  assert.equal(waiting.orderEnabled,false);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
  assert.equal(h.cancels,0);
  const registry=await readPendingExposureRegistry(join(h.dir,"pending.json"));
  const pending=registry.entries.filter(row=>row.status!=="RELEASED");
  assert.equal(pending.length,1);
  assert.equal(pending[0].notionalUsd,Object.values(h.store.read().state.legs)[0].reservationUsd);
  assert.throws(()=>v4PeerPendingRegistry(registry,h.store.read(),[]),/V4_PARTIAL_ENTRY_RESERVATION_UNVERIFIED/);
  const signedEntry=h.orders.get(pending[0].reservationId);
  assert.throws(()=>v4PeerPendingRegistry(registry,h.store.read(),[{...signedEntry,orderId:"other"}]),
   /V4_PARTIAL_ENTRY_RESERVATION_UNVERIFIED/);
  let doc=h.store.read(),leg=Object.values(doc.state.legs)[0];
  const half=leg.qty,requested=leg.requestedQty;
  assert.ok(half>0&&half<requested);
  const oldStop=Object.values(doc.intents).find(i=>i.legId===leg.id&&i.action==="STOP")!;
  assert.equal(doc.protections[leg.id].phase,"STOP_CONFIRMED");
  const entry=Object.values(doc.intents).find(i=>i.legId===leg.id&&i.action==="ENTRY")!;
  const entryOrder=h.orders.get(entry.clientOrderId);
  const extra=requested-half;
  entryOrder.status="FILLED";entryOrder.executedQty=String(requested);
  entryOrder.cumQuote=String(requested*99);entryOrder.avgPrice="99";
  h.fills.push({symbol:h.candidate.symbol,id:802,orderId:entryOrder.orderId,side:entryOrder.side,
   price:"99",qty:String(extra),commission:"0",commissionAsset:"USDT",time:h.time+500});
  h.positionQty=requested*(h.candidate.effectiveSide==="LONG"?1:-1);
  h.time+=1000;
  const second=await h.engine.tick();
  assert.equal(second.status,"observing");
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,2,"larger cumulative fill requires a new deterministic STOP generation");
  assert.equal(h.cancels,1,"old smaller STOP retires only after replacement confirmation");
  doc=h.store.read();leg=doc.state.legs[leg.id];
  assert.equal(leg.qty,requested);
  assert.equal(doc.protections[leg.id].phase,"STOP_CONFIRMED");
  assert.equal(doc.protections[leg.id].protectedQty,requested);
  const active=[...h.orders.values()].filter((o:any)=>o.status==="NEW"&&o.type==="STOP_MARKET");
  assert.equal(active.length,1);
  assert.equal(Number(active[0].origQty),requested);
  assert.notEqual(active[0].clientOrderId,oldStop.clientOrderId);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});

test("peer settlement race: full signed STOP holds entries, releases lease, then resumes after Q102 ledger catches up",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"v4-q102-closed-peer-"));
 try{
  const stopTs=1740000000000,cid="q102-stop-0123456789abcdef012345",qsha="b".repeat(40);
  let time=stopTs+60000,ledgerCleared=false,mode="good",queries=0,mutations=0,decisions=0;
  const v4=new V4ExecutionStore(join(dir,"orders.json"),sha);
  v4.initialize({equityUsd:1000,foreign:[],holdProtected:false});
  const reg=join(dir,"pending.json");
  writeFileSync(reg,JSON.stringify({schema:"disdex-pending-exposure/v1",accountScope:"ASTER_FUTURES",updatedAt:stopTs,entries:[]}));
  const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,reg);
  const illegal=async()=>{mutations++;throw Error("UNEXPECTED_ORDER_OR_MUTATION");};
  const engine=new V4RunnerEngine({store:v4,accountLock:lock,pendingRegistryPath:reg,peerLineageMode:"ATTEST_EACH_PEER",
   adapter:{submit:illegal,cancel:illegal} as any,client:{
    getBalances:async()=>[{asset:"USDT",balance:"1000",availableBalance:"1000"}],
    getPositions:async()=>[],getOpenOrders:async()=>[],getIncomeHistory:async()=>[],getUserTrades:async()=>[],
    getOrder:async(symbol:string,id:string)=>{
     assert.equal(symbol,"DEMOUSDT");assert.equal(id,cid);queries++;
     if(mode==="unavailable")throw Error("READ_TIMEOUT");
     if(mode==="slow")time+=31000;
     if(mode==="registryChanged")writeFileSync(reg,JSON.stringify({schema:"disdex-pending-exposure/v1",accountScope:"ASTER_FUTURES",updatedAt:time,entries:[]}));
     return {orderId:mode==="other"?920002:920001,symbol,clientOrderId:id,type:"MARKET",origType:"STOP_MARKET",
       status:mode==="partial"?"PARTIALLY_FILLED":"FILLED",side:"BUY",positionSide:"BOTH",workingType:"MARK_PRICE",
       reduceOnly:true,origQty:"37.25",executedQty:mode==="partial"?"9":"37.25",stopPrice:"1.234500",updateTime:stopTs};
    }
   } as any,
   fetchPeers:async()=>attestedPeers(time,time).map(other=>other.kind!=="Q102"?other:{
    kind:"Q102",programSha:qsha,programShaSource:"STATE",service:{...other.service,unit:"disdex-quality102-causal-v1@"+qsha+".service"},
    raw:{...other.raw,version:1,strategyId:"QUALITY102_CAUSAL_V1",mode:"LIVE",runtimeCommitSha:qsha,
     position:ledgerCleared?null:{symbol:"DEMOUSDT",side:-1,entryTs:stopTs-3*3600000,quantity:37.25,
       residentStop:{protected:true,readBackStatus:"VERIFIED",symbol:"DEMOUSDT",side:"BUY",clientOrderId:cid,orderId:920001,
         originalQuantity:37.25,quantity:37.25,stopPrice:1.2345,lastReconciledAt:stopTs-15*60000}}}
   }),
   fetchDecision:async()=>{decisions++;return {schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",decisionTs:time-5000,
    capturedAtMs:time,sourceFingerprint:"1".repeat(64),candidateCount:ledgerCleared?0:1,filteredCount:0,sourceCount:1,
    nativeCoreEvents:[],entryAtrByCandidate:{},errors:[],candidates:ledgerCleared?[]:[{symbol:"ETHUSDT",eligibleEntryTs:time-1000}],
    filtered:[],orderEnabled:false,realOrderEnabledV4:0,tradingMutation:0} as any},
   fetchExitFeed:illegal,assertEntrySafety:illegal,assertAuthority:illegal,assertSourceParity:illegal,requiredResidentStop:illegal,
   referencePrice:illegal,minimumVenueOrderNotional:illegal,quantityNormalizer:{} as any,now:()=>time});
  const original=v4.readVersioned().version;
  for(const wait of [2,31,59]){
   time=stopTs+wait*60000;
   const before=queries;
   const tick=await engine.tick();
   assert.deepEqual(tick,{status:"blocked",reason:"V4_Q102_CONFIRMED_STOP_WAITING_FOR_LEDGER",candidateCount:0,
    eventTs:time,orderEnabled:false});
   assert.equal(classifyV4HealthSafetyState(tick),"BLOCKED");
   assert.equal(queries,before+1);
   assert.equal(mutations,0);assert.deepEqual(v4.readVersioned().version,original);
   const qLease=await lock.acquire("Q102");assert.ok(qLease,"Q102 must not wait behind a sleeping V4");await qLease.release();
  }
  for(const bad of ["partial","other","unavailable","slow","registryChanged","expired"]){
   mode=bad;time=stopTs+(bad==="expired"?66:1)*60000;
   await assert.rejects(()=>engine.tick(),/VENUE_POSITION_OWNER_COUNT_MISMATCH/,bad);
   assert.deepEqual(v4.readVersioned().version,original);
  }
  mode="good";time=stopTs+2*60000;
  const savedRegistry=readFileSync(reg);
  rmSync(reg);
  const beforeMissing=queries;
  await assert.rejects(()=>engine.tick(),/VENUE_POSITION_OWNER_COUNT_MISMATCH/);
  assert.equal(queries,beforeMissing,"a missing registry is never proof there are no reservations");
  writeFileSync(reg,savedRegistry);assert.equal(mutations,0);
  mode="good";ledgerCleared=true;time=stopTs+31*60000+10000;
  const priorDecisions=decisions,priorQueries=queries;
  const resumed=await engine.tick();
  assert.equal(resumed.status,"observing");assert.equal(resumed.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(resumed.orderEnabled,false);assert.equal(decisions,priorDecisions+1,"never recycle waiting-cycle entry candidates");
  assert.equal(queries,priorQueries);assert.equal(mutations,0);
  assert.equal(v4.read().state.journal.length,1);
 }finally{rmSync(dir,{recursive:true,force:true});}
});


test("only exact venue-backed decimal closure proves a persisted binary subtraction residue",async()=>{
 const {provedClosedV4ExitRounding,canV4WaitForProtectedQ102}=await import("../lib/v12-v4-runner-engine");
 const id="ADAUSDT:route:LONG:10000",symbol="ADAUSDT",requested=0.1+0.2;
 const leg={id,candidate:{symbol},status:"CLOSED",qty:0,reservationUsd:0,entryNotional:0,exitRemainingQty:requested-0.3};
 const mk=(action:string)=>({legId:id,action,stage:"TERMINAL",venueOrderId:action==="ENTRY"?"101":"102"});
 const data={state:{legs:{[id]:leg},journal:[
  {id,type:"ENTRY_FILL",eventId:"venue-trade:"+symbol+":110",qty:0.1},
  {id,type:"ENTRY_FILL",eventId:"venue-trade:"+symbol+":111",qty:0.2},
  {id,type:"EXIT_REQUEST",eventId:"route-exit:"+id,qty:requested},
  {id,type:"EXIT_FILL",eventId:"venue-exit:"+symbol+":115",qty:0.3}
 ]},intents:{entry:mk("ENTRY"),exit:mk("EXIT")},protections:{[id]:{legId:id,phase:"CLOSED",protectedQty:0}}};
 const run=(doc:any,l:any)=>provedClosedV4ExitRounding(doc,l);
 assert.equal(run(data,leg),true);assert.ok(leg.exitRemainingQty>0);
 const witness={owners:[{owner:"Q102"}],venuePositionCount:1,venueOpenOrderCount:1,observedAt:10_000,
  registry:{accountScope:"ASTER_FUTURES",updatedAt:9_000,entries:[]}};
 assert.equal(canV4WaitForProtectedQ102(data as any,witness),true,"a proven closed remainder permits the signed wait");
 assert.equal(canV4WaitForProtectedQ102(data as any,{...witness,venueOpenOrderCount:2}),false);
 assert.equal(canV4WaitForProtectedQ102(data as any,{...witness,registry:{...witness.registry,entries:[{status:"RESERVED"}]}}),false);
 for(const mutate of [
  (d:any)=>d.state.journal.pop(),(d:any)=>{d.state.journal[3].qty=0.29999999;},
  (d:any)=>{d.state.journal[3].eventId="venue-exit:BTCUSDT:115";},(d:any)=>{d.state.journal[3].id="another";},
  (d:any)=>{d.state.journal[1].eventId=d.state.journal[0].eventId;},(d:any)=>{delete d.intents.exit;},
  (d:any)=>{d.intents.exit.stage="UNKNOWN";},(d:any)=>{d.intents.entry.venueOrderId=null;},
  (d:any)=>{d.protections[id].protectedQty=.001;},(d:any)=>{d.state.journal[2].qty=0.3;}
 ]){const d=structuredClone(data);mutate(d);assert.equal(run(d,leg),false);assert.equal(canV4WaitForProtectedQ102(d as any,witness),false);}
 for(const change of [{status:"CANCELLED"},{status:"PENDING_EXIT"},{qty:1e-16},{reservationUsd:1e-16},
        {entryNotional:1e-16},{exitRemainingQty:1e-16},{exitRemainingQty:1e-10}])
  assert.equal(run(data,{...leg,...change}),false);
});

test("V4 pauses entry through the UTC daily risk rollover and checks fresh risk on the next tick",async()=>{
 const h=await protectionRecoveryHarness("PARTIAL_GROWTH");
 try{
  h.engine.deps.assertEntrySafety=async()=>{throw new V4EntrySafetyBlock("V4_SHARED_DAILY_RISK_BLOCK:DAY_MISMATCH");};
  const held=await h.engine.tick();
  assert.equal(held.status,"blocked");
  assert.equal(held.reason,"V4_SHARED_DAILY_RISK_BLOCK:DAY_MISMATCH");
  assert.equal(held.orderEnabled,false);
  assert.equal(h.entrySends,0);
  assert.equal(h.stopSends,0);
  assert.deepEqual(h.store.read().intents,{});
  h.time+=1000;
  h.engine.deps.assertEntrySafety=async()=>{};
  const result=await h.engine.tick();
  assert.equal(result.status,"submitted",result.reason);
  assert.equal(h.entrySends,1);
  assert.equal(h.stopSends,1);
 }finally{rmSync(h.dir,{recursive:true,force:true});}
});
