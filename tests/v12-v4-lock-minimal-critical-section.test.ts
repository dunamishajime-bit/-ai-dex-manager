import test from "node:test";
import assert from "node:assert/strict";
import {mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {FileAccountOrderLock} from "../lib/disdex-account-order-lock";
import {V4ExecutionStore} from "../lib/v12-v4-execution-store";
import {V4RunnerEngine,verifyV4ProtectedPeerWait} from "../lib/v12-v4-runner-engine";
import {V4NativeHypeTickUnavailable} from "../lib/v12-v4-hype-native-peer";
import {asterQueueHorizonMs,planAsterRateSlot,type AsterRatePriority} from "../lib/disdex-aster-rate-budget-policy";

import {V4StalePeerOwnerSnapshot} from "../lib/v12-v4-peer-state-owners";
const sha="a".repeat(40);
const H2=7200000;
const families=["V12","PENGU","Q102","V52","FET","HYPE_LONG","IDLE","RESIDUAL"] as const;

function fixture(now:number,readMarket:(()=>Promise<any>)){
 const dir=mkdtempSync(join(tmpdir(),"v4-shortlock-"));
 const store=new V4ExecutionStore(join(dir,"orders.json"),sha);
 store.initialize({equityUsd:1000,foreign:[],holdProtected:false});
 const lock=new FileAccountOrderLock(join(dir,"account.lock"),120000,join(dir,"pending.json"));
 let reads=0,clock=now,acquires=0,staleIdle=false,staleQ102=false;
 let peerIssue:Error|undefined;
 const acquire=lock.acquire.bind(lock);
 lock.acquire=(...args)=>{acquires++;return acquire(...args);};
 const client:any={
  getBalances:async()=>{reads++;return [{asset:"USDT",balance:"1000",availableBalance:"1000"}];},
  getPositions:async()=>[],getOpenOrders:async()=>[],
  getUserTrades:async()=>[],getIncomeHistory:async()=>[],
 };
 const engine=new V4RunnerEngine({
  store,accountLock:lock,client,adapter:{} as any,
  pendingRegistryPath:join(dir,"pending.json"),
  fetchDecision:readMarket,
  fetchPeers:async()=>{if(peerIssue)throw peerIssue;return families.map(kind=>({kind,programSha:sha,raw:{
   updatedAt:(kind==="IDLE"&&staleIdle)||(kind==="Q102"&&staleQ102)?clock-7*3600000:clock,...(kind==="V12"?{schema:"v12-x1-all-runner-state/v2",strategyId:"V12_X1.00_ALL",mode:"LIVE",activePositions:[]}:
   kind==="Q102"&&staleQ102?{version:1,strategyId:"QUALITY102_CAUSAL_V1",mode:"LIVE",position:{symbol:"DEMOUSDT",side:-1,quantity:1}}:
   kind==="V52"?{positions:{}}:kind==="IDLE"||kind==="HYPE_LONG"?{positions:[]}:
   kind==="PENGU"?{version:2,strategyId:"PENGU_DUAL_LS_V2_FINAL",mode:"LIVE",position:null}:{position:null}),
  }}));},
  fetchExitFeed:async()=>({closed:[]}),
  assertAuthority:async()=>{throw Error("ORDERS_FORBIDDEN")},
  assertEntrySafety:async()=>{throw Error("ORDERS_FORBIDDEN")},
  assertSourceParity:async()=>{throw Error("ORDERS_FORBIDDEN")},
  requiredResidentStop:async()=>{throw Error("ORDERS_FORBIDDEN")},
  quantityNormalizer:{} as any,referencePrice:async()=>{throw Error("ORDERS_FORBIDDEN")},
  minimumVenueOrderNotional:async()=>{throw Error("ORDERS_FORBIDDEN")},
  now:()=>clock,
 });
 const pending=(entries:unknown[]=[])=>writeFileSync(join(dir,"pending.json"),JSON.stringify({
  schema:"disdex-pending-exposure/v1",accountScope:"ASTER_FUTURES",updatedAt:clock,entries,
 }));
 return {engine,store,client,pending,setPeerIssue:(e?:Error)=>{peerIssue=e;},setStaleQ102:(v:boolean)=>{staleQ102=v;},setStaleIdle:(v:boolean)=>{staleIdle=v;},acquires:()=>acquires,clock:()=>clock,setClock:(ms:number)=>{clock=ms;},reads:()=>reads,cleanup:()=>rmSync(dir,{recursive:true,force:true})};
}
test("stale or absent production peers defer a flat decision independently, then recover on a new snapshot",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 for(const peer of families.filter(p=>p!=="V12")){
  for(const error of [new V4StalePeerOwnerSnapshot(peer),Error("V4_PEER_CURRENT_SERVICE_NOT_UNIQUE:"+peer+":0")]){
   const f=fixture(now,async()=>emptyDecision(now));
   try{
    f.pending();const before=f.store.readVersioned();
    f.setPeerIssue(error);
    const r=await f.engine.tick();
    assert.equal(r.status,"blocked");assert.equal(r.orderEnabled,false);
    assert.equal(r.retryAfterMs,30000);assert.ok(r.reason.endsWith(":"+peer));
    assert.deepEqual(f.store.readVersioned().version,before.version);
    f.setPeerIssue();const next=await f.engine.tick();
    assert.equal(next.reason,"NO_NATIVE_ENTRY_CANDIDATES");assert.equal(f.acquires(),2);
   }finally{f.cleanup();}
  }
 }
});
test("held V4 waits only on its exact net and complete signed STOP inventory",()=>{
 const doc:any={
  state:{foreign:[],legs:{a:{id:"a",status:"OPEN",qty:2,reservationUsd:0,exitRemainingQty:0,candidate:{symbol:"OPUSDT",effectiveSide:"SHORT"}}}},
  protections:{a:{legId:"a",phase:"STOP_CONFIRMED",stopClientOrderId:"s",protectedQty:2}},
  intents:{s:{stage:"ACKNOWLEDGED",action:"STOP",legId:"a",clientOrderId:"s",venueOrderId:"78",command:{price:105}}}
 };
 const p:any={positionAmt:"-2",positionSide:"BOTH",symbol:"OPUSDT"};
 const o:any={symbol:p.symbol,clientOrderId:"s",orderId:78,side:"BUY",type:"STOP_MARKET",reduceOnly:true,
  status:"NEW",origQty:"2",executedQty:"0",stopPrice:"105"};
 assert.equal(verifyV4ProtectedPeerWait(doc,[p],[o]),true);
 for(const bad of [[],[p,p],[{...p,positionAmt:"2"}],[{...p,positionSide:"SHORT"}],[p,{...p,symbol:"ETHUSDT"}]])
  assert.equal(verifyV4ProtectedPeerWait(doc,bad,[o]),false);
 for(const bad of [[],[o,o],[{...o,orderId:79}],[{...o,executedQty:"1"}]])
  assert.equal(verifyV4ProtectedPeerWait(doc,[p],bad),false);
 assert.throws(()=>verifyV4ProtectedPeerWait(doc,[p],[{...o,reduceOnly:false}]),/IDENTITY_INVALID/);
 assert.throws(()=>verifyV4ProtectedPeerWait(doc,[p],[{...o,stopPrice:"106"}]),/TRIGGER_MISMATCH/);
 doc.intents.x={action:"EXIT",stage:"UNKNOWN"};
 assert.equal(verifyV4ProtectedPeerWait(doc,[p],[o]),false);
});
test("a simultaneous signed account failure is not hidden by an offline peer",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(now));
 try{
  f.pending();f.setPeerIssue(Error("V4_PEER_CURRENT_SERVICE_NOT_UNIQUE:Q102:0"));
  f.client.getPositions=async()=>{await new Promise(r=>setTimeout(r,5));throw Error("SIGNED_INVENTORY_FAILED");};
  await assert.rejects(f.engine.tick(),/SIGNED_INVENTORY_FAILED/);
 }finally{f.cleanup();}
});
test("duplicate peers, wrong lineage, corrupted state and retired V12 remain hard failures",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(now));
 try{
  f.pending();
  for(const reason of ["V4_PEER_CURRENT_SERVICE_NOT_UNIQUE:Q102:2","PEER_PROGRAM_LINEAGE_MISMATCH",
    "V4_LEGACY_V12_RUNNER_STILL_ACTIVE","V4_PEER_EXECUTABLE_RELEASE_SHA_MISMATCH:FET",
    "V4_HYPE_NATIVE_PEER_SIGNED_RESIDENT_STOP_MISMATCH","V4_PEER_CURRENT_SERVICE_NOT_UNIQUE:V12:0"]){
   f.setPeerIssue(Error(reason));await assert.rejects(f.engine.tick(),{message:reason});
  }
 }finally{f.cleanup();}
});
function emptyDecision(now:number){
 return {schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",
  decisionTs:now-5000,capturedAtMs:now,sourceFingerprint:"f".repeat(64),
  candidateCount:0,filteredCount:0,sourceCount:0,nativeCoreEvents:[],
  entryAtrByCandidate:{},errors:[],candidates:[],filtered:[],
  orderEnabled:false,realOrderEnabledV4:0,tradingMutation:0};
}
test("market-data prefetch completes while not holding shared account lock; signed account still reconciled under lease",async()=>{
 const initial=Math.floor(Date.now()/H2)*H2+10000;
 let marketReads=0;
 const f=fixture(initial,async()=>{marketReads++;return emptyDecision(f.clock());});
 try{
  const prepared=await f.engine.prepareFlatMarketDecision();
  assert.equal(prepared?.kind,"READY");
  assert.equal(marketReads,1);
  assert.equal(f.reads(),0,"no signed account reads before lock");
  assert.equal((await f.engine.tick(prepared)).status,"observing");
  assert.equal(marketReads,1,"same H2 decision reused under lease");
  assert.equal(f.reads(),1,"account reads still occur with lease");
  assert.equal(f.store.read().state.journal.length,1);
 }finally{f.cleanup();}
});
test("old pre-lock market data is rejected after H2 boundary, not traded or reused",async()=>{
 const initial=(Math.floor(Date.now()/H2)+1)*H2-1000;
 let marketReads=0;
 const f=fixture(initial,async()=>{marketReads++;return emptyDecision(f.clock());});
 try{
  const prepared=await f.engine.prepareFlatMarketDecision();
  assert.equal(prepared?.kind,"READY");
  f.setClock(initial+2000);
  const result=await f.engine.tick(prepared);
  assert.equal(result.status,"observing");
  assert.equal(result.reason,"V4_MARKET_DATA_UNAVAILABLE:V4_PREPARED_DECISION_BOUNDARY_CHANGED");
  assert.equal(marketReads,1,"expired prefetch never triggers a new market read under lease");
  assert.equal(f.reads(),1);
  const next=await f.engine.prepareFlatMarketDecision();
  assert.equal(next?.kind,"READY");
  assert.equal(marketReads,2,"next cycle obtains a fresh H2 snapshot outside the lease");
 }finally{f.cleanup();}
});
test("failed market prefetch stays fail-closed after signed account reconciliation without terminating the runner",async()=>{
 const initial=Math.floor(Date.now()/H2)*H2+10000;
 let marketReads=0;
 const f=fixture(initial,async()=>{marketReads++;throw Error("MARKET_NETWORK_FAILURE");});
 try{
  const prepared=await f.engine.prepareFlatMarketDecision();
  assert.equal(prepared?.kind,"FAILED");
  assert.equal(f.reads(),0);
  const result=await f.engine.tick(prepared);
  assert.equal(result.status,"observing");
  assert.equal(result.reason,"V4_MARKET_DATA_UNAVAILABLE:MARKET_NETWORK_FAILURE");
  assert.equal(result.orderEnabled,false);
  assert.equal(marketReads,1);
  assert.equal(f.reads(),1,"account mark and protection reconciliation precede market failure");
 }finally{f.cleanup();}
});

test("zero candidates with fresh signed flat venue and a stable empty registry acquire no shared lock",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  // One normal signed reconciliation establishes the store's prior equity mark.
  await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  f.setClock(now+1000);
  f.pending();
  const before=f.store.readVersioned();
  const result=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(result.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(result.orderEnabled,false);
  assert.equal(f.acquires(),1,"only the first cycle acquires");
  assert.equal(f.reads(),2,"zero-candidate path still reads fresh signed balances");
  assert.deepEqual(f.store.readVersioned(),before);
 }finally{f.cleanup();}
});

test("signed flat no-candidate cycle defers a temporarily unavailable HYPE tick without repeating inventory under a lease",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  const fetchPeers=f.engine.deps.fetchPeers;
  f.setClock(now+1000);
  f.pending();
  const before=f.store.readVersioned();
  f.engine.deps.fetchPeers=async()=>{throw new V4NativeHypeTickUnavailable();};
  await assert.rejects(f.engine.tick(await f.engine.prepareFlatMarketDecision()),V4NativeHypeTickUnavailable);
  assert.equal(f.acquires(),1,"deferred cycle never acquires the shared account lock");
  assert.equal(f.reads(),2,"signed balances read once per cycle");
  assert.deepEqual(f.store.readVersioned(),before,"no account mark or intent is committed from incomplete peer evidence");
  f.engine.deps.fetchPeers=fetchPeers;
  f.setClock(now+2000);
  f.pending();
  const recovered=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(recovered.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(recovered.orderEnabled,false);
 }finally{f.cleanup();}
});

test("a signed open order or unexplained position prevents lock-free completion",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 for(const hazard of ["order","position"]){
  const f=fixture(now,async()=>emptyDecision(f.clock()));
  try{
   await f.engine.tick(await f.engine.prepareFlatMarketDecision());
   f.setClock(now+1000);
   f.pending();
   if(hazard==="order")f.client.getOpenOrders=async()=>[{symbol:"ETHUSDT",clientOrderId:"foreign-order"}];
   if(hazard==="position")f.client.getPositions=async()=>[{symbol:"ETHUSDT",positionAmt:"1",markPrice:"100",unRealizedProfit:"0"}];
   const prepared=await f.engine.prepareFlatMarketDecision();
   if(hazard==="position")await assert.rejects(f.engine.tick(prepared),/VENUE_POSITION_OWNER_COUNT_MISMATCH/);
   else assert.equal((await f.engine.tick(prepared)).orderEnabled,false);
   assert.equal(f.acquires(),2,hazard);
  }finally{f.cleanup();}
 }
});

test("an uncertain peer reservation appearing during signed reads forces locked reconciliation",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 const peerPending={reservationId:"peer-1",strategyId:"PENGU",sleeve:"CRYPTO",symbol:"PENGUUSDT",
  side:"LONG",gross:0.1,notionalUsd:100,status:"UNKNOWN",createdAt:now,updatedAt:now};
 try{
  await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  f.setClock(now+1000);
  f.pending();
  const getBalances=f.client.getBalances;
  f.client.getBalances=async()=>{f.pending([peerPending]);return getBalances();};
  const result=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(result.orderEnabled,false);
  assert.equal(f.acquires(),2);
  assert.equal(f.store.read().state.foreign[0].owner,"PENGU");
  assert.equal(f.store.read().state.foreign[0].pendingGross,0.1);
 }finally{f.cleanup();}
});

test("a fresh signed wallet change retains the locked equity and drawdown update",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  f.setClock(now+1000);
  f.pending();
  f.client.getBalances=async()=>[{asset:"USDT",balance:"650",availableBalance:"650"}];
  assert.equal((await f.engine.tick(await f.engine.prepareFlatMarketDecision())).orderEnabled,false);
  assert.equal(f.acquires(),2);
  assert.equal(f.store.read().state.equityUsd,650);
  assert.ok(f.store.read().state.maxDrawdown>0.30);
 }finally{f.cleanup();}
});

test("flat V4 proof avoids competing with its own account GETs at the unchanged budget limits",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  await f.engine.tick();
  f.setClock(now+1000);
  f.pending();
  const start=f.clock(),version=f.store.readVersioned().version;
  let cursor=start+1600;
  const calls:{name:string;waitMs:number}[]=[];
  const read=async<T>(name:string,weight:number,priority:AsterRatePriority,value:T)=>{
   const at=f.clock();
   const cost=50*weight;
   const slot=planAsterRateSlot(at,cursor,cost,asterQueueHorizonMs(5000,cost,priority,false));
   cursor=slot.nextAllowedAt;
   calls.push({name,waitMs:slot.waitMs});
   // All parallel siblings reserve at the same time. The signed response arrives
   // only once that reservation can dispatch and the mock venue responds.
   await Promise.resolve();
   f.setClock(Math.max(f.clock(),slot.permitAt+100));
   return value;
  };
  f.client.getOpenOrders=()=>read("orders",40,"RECONCILIATION",[]);
  f.client.getPositions=()=>read("positions",5,"RECONCILIATION",[]);
  f.client.getBalances=()=>read("balance",5,"RISK_READ",[{asset:"USDT",balance:"1000",availableBalance:"1000"}]);
  const result=await f.engine.tick();
  assert.equal(result.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(result.orderEnabled,false);
  assert.equal(f.acquires(),1,"a successful flat proof does not take the account lease");
  assert.deepEqual(calls,[{name:"orders",waitMs:1600},{name:"positions",waitMs:1900},{name:"balance",waitMs:2150}]);
  assert.equal(cursor,start+4100,"the same 50 units were charged at 50 ms each");
  assert.deepEqual(f.store.readVersioned().version,version);
 }finally{f.cleanup();}
});

test("a denied open-order read skips speculative siblings and still uses locked reconciliation",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  await f.engine.tick();
  f.setClock(now+1000);
  f.pending();
  const calls:{name:string;acquires:number}[]=[];
  const record=(name:string)=>calls.push({name,acquires:f.acquires()});
  f.client.getOpenOrders=async()=>{
   record("orders");
   if(f.acquires()===1)throw Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4103");
   return [];
  };
  f.client.getPositions=async()=>{record("positions");return [];};
  f.client.getBalances=async()=>{record("balance");return [{asset:"USDT",balance:"1000",availableBalance:"1000"}];};
  const result=await f.engine.tick();
  assert.equal(result.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(result.orderEnabled,false);
  assert.deepEqual(calls.filter(call=>call.acquires===1),[{name:"orders",acquires:1}]);
  assert.deepEqual(calls.filter(call=>call.acquires===2).map(call=>call.name).sort(),["balance","orders","positions"]);
 }finally{f.cleanup();}
});


test("flat V4 releases its lease without a mark when an IDLE peer is stale, then reconciles fresh data",async()=>{
 const f=fixture(Math.floor(Date.now()/H2)*H2+10000,async()=>emptyDecision(f.clock()));
 try{
  f.setStaleIdle(true);
  f.pending();
  const before=f.store.readVersioned();
  for(let i=0;i<2;i++){
   const r=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
   assert.equal(r.status,"blocked");
   assert.equal(r.reason,"V4_STALE_PEER_SNAPSHOT_RETRY:IDLE");
   assert.equal(r.orderEnabled,false);
   assert.equal(r.candidateCount,0);
   assert.deepEqual(f.store.readVersioned().version,before.version);
   assert.deepEqual(f.store.read().state.journal,before.document.state.journal);
   f.setClock(f.clock()+1000);
  }
  assert.equal(f.acquires(),2,"both cycles required the lease and the first released it");
  f.setStaleIdle(false);
  const fresh=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(fresh.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(fresh.orderEnabled,false);
  assert.equal(f.store.read().state.journal.length,1);
 }finally{f.cleanup();}
});

test("stale Q102 ownership blocks the cycle, discards the mark and recovers only on fresh reads",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(now));
 try{
  f.setStaleQ102(true);
  f.pending();
  const before=f.store.readVersioned();
  const blocked=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(blocked.status,"blocked");
  assert.equal(blocked.reason,"V4_STALE_PEER_SNAPSHOT_RETRY:Q102");
  assert.equal(blocked.orderEnabled,false);
  assert.equal(blocked.retryAfterMs,30000);
  assert.deepEqual(f.store.readVersioned().version,before.version);
  const reads=f.reads();
  assert.ok(reads>0);
  f.pending([{reservationId:"peer-1",strategyId:"QUALITY102_CAUSAL_V1",sleeve:"CRYPTO",symbol:"DEMOUSDT",
   side:"SHORT",gross:0.1,notionalUsd:100,status:"UNKNOWN",createdAt:now,updatedAt:now}]);
  await assert.rejects(f.engine.tick(),/STALE_PEER_OWNER_SNAPSHOT/);
  assert.deepEqual(f.store.readVersioned().version,before.version);
  f.pending();
  f.setStaleQ102(false);
  const fresh=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(fresh.reason,"NO_NATIVE_ENTRY_CANDIDATES");
  assert.equal(fresh.orderEnabled,false);
  assert.ok(f.reads()>reads);
  assert.equal(f.acquires(),3);
  assert.equal(f.store.read().state.journal.length,1);
 }finally{f.cleanup();}
});

test("a stale peer is not absorbed when there is an unresolved shared reservation",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  f.setStaleIdle(true);
  f.pending([{reservationId:"peer-1",strategyId:"PENGU",sleeve:"CRYPTO",symbol:"PENGUUSDT",
   side:"LONG",gross:0.1,notionalUsd:100,status:"UNKNOWN",createdAt:now,updatedAt:now}]);
  const before=f.store.readVersioned().version;
  await assert.rejects(f.engine.tick(await f.engine.prepareFlatMarketDecision()),/STALE_PEER_OWNER_SNAPSHOT/);
  assert.deepEqual(f.store.readVersioned().version,before);
  assert.equal(f.store.read().state.journal.length,0);
 }finally{f.cleanup();}
});

test("a live flat V4 waits on unowned signed exposure and resumes after a fresh flat snapshot",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try{
  f.engine.deps.peerLineageMode="ATTEST_EACH_PEER";
  f.pending();
  await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  f.setClock(now+1000);
  f.pending();
  const before=f.store.readVersioned();
  f.client.getPositions=async()=>[{symbol:"ETHUSDT",positionAmt:"1",markPrice:"100",unRealizedProfit:"0"}];
  const hold=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(hold.status,"blocked");
  assert.equal(hold.reason,"V4_UNOWNED_VENUE_EXPOSURE_WAIT");
  assert.equal(hold.orderEnabled,false);
  assert.deepEqual(f.store.readVersioned(),before);
  f.setClock(now+2000);
  f.pending();
  f.client.getPositions=async()=>[];
  const recovered=await f.engine.tick(await f.engine.prepareFlatMarketDecision());
  assert.equal(recovered.status,"observing");
  assert.equal(recovered.orderEnabled,false);
 }finally{f.cleanup();}
});

test("an unowned position with an open order still requires explicit reconciliation",async()=>{
 const now=Math.floor(Date.now()/H2)*H2+10000;
 const f=fixture(now,async()=>emptyDecision(f.clock()));
 try {
  f.engine.deps.peerLineageMode="ATTEST_EACH_PEER";
  f.pending();
  f.client.getPositions=async()=>[{symbol:"ETHUSDT",positionAmt:"1",markPrice:"100",unRealizedProfit:"0"}];
  f.client.getOpenOrders=async()=>[{symbol:"ETHUSDT",clientOrderId:"foreign-order"}];
  await assert.rejects(f.engine.tick(await f.engine.prepareFlatMarketDecision()),/VENUE_POSITION_OWNER_COUNT_MISMATCH/);
 }finally{f.cleanup();}
});
