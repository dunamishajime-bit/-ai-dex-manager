import {createRequire} from "node:module";
const require=createRequire(import.meta.url);
import assert from "node:assert/strict";
import test from "node:test";
const { buildV4AccountMark }=require("../lib/v12-v4-peer-account-mark.ts");
const { v4PeerOwners }=require("../lib/v12-v4-peer-state-owners.ts");
const { collectFreshQ102Held, matchesFreshQ102Held }=require("../lib/v12-v4-q102-held-peer-proof.ts");
const SHA='b'.repeat(40), LEGACY='faa64802b343fb8815f99293f9b4084c12cc9233';
const unit='disdex-quality102-causal-v1@'+SHA+'.service', cwd='/home/deploy/disdex-trading/releases/'+SHA;
const symbol='DOGEUSDT', quantity=321, price=.0232, entry=.0230, cid='q102-stop-01234567890123456789ab', orderId=555444777;
const t0=(Date.UTC(2025,0,2,10,0,5)),t1=(t0+40_000),now=(t0+120_000), original=(t0-6*3_600_000-5_000);
const plan={clientOrderId:cid,symbol,side:'BUY',reduceOnly:true,quantity,stopPrice:price};
const q={version:1,mode:'LIVE',strategyId:'QUALITY102_CAUSAL_V1',runtimeCommitSha:SHA,initialDaemonReconciliation:{runtimeCommitSha:SHA,completedAt:t0-6000},updatedAt:original,lastReconciledAt:(original+6000),position:{symbol,quantity,side:-1,entryTs:(original+5000),entryPrice:entry,hardStop:.05,residentStop:{...plan,protected:true,readBackStatus:'VERIFIED',lastReconciledAt:t1-9000,orderId,originalQuantity:quantity},stopLedger:{originalQuantity:quantity,plans:[plan],fills:[]}}};
const ordinary={V12:{schema:'v12-x1-all-runner-state/v2',strategyId:'V12_X1.00_ALL',mode:'LIVE',activePositions:[]},PENGU:{version:2,strategyId:'PENGU_DUAL_LS_V2_FINAL',mode:'LIVE',position:null},Q102:q,V52:{positions:{}},FET:{schema:'fet-brk48-residual-state/v1',strategyId:'FET_BRK48_RESIDUAL',position:null},HYPE_LONG:{schema:'disdex-hype-zec-long/v1',mode:'LIVE'},IDLE:{schema:'disdex-idle-priority-state/v2',positions:[]},RESIDUAL:{schema:'disdex-idle-residual-long-state/v1',position:null}};
const src=()=>Object.entries(structuredClone(ordinary)).map(([kind,raw])=>({kind,programSha:SHA,raw:{...raw,runtimeCommitSha:SHA,updatedAt:kind==="Q102"?original:now-1000},service:{active:kind!=="V12",retiredV12:kind==="V12",unit:kind==="Q102"?unit:kind+"@"+SHA+".service",observedAt:now-100,mainPid:1876}}));
const qsrc=(sources)=>sources.find(a=>a.kind==="Q102");
const pos=[{symbol,positionAmt:"-321",positionSide:'BOTH',entryPrice:entry,notional:-quantity*entry}];
const orders=[{...plan,positionSide:'BOTH',orderId,origQty:quantity,executedQty:0,type:'STOP_MARKET',status:'NEW'}];
const runtime={unit,cwd,pid:4511,boot:'a'.repeat(32),invocation:'b'.repeat(32),startedAt:t0-800000};
const legacy={schema:'disdex-runner-heartbeat/v1',mode:'MONITOR_ONLY',runtimeSha:LEGACY,expectedSha:LEGACY,serviceUnit:'disdex-quality102-causal-v1@'+LEGACY+'.service',mainPid:0,safetyState:'BLOCKED'};
const tick={schema:'disdex-runner-tick/v1',runnerId:'QUALITY102_CAUSAL_V1',runtimeSha:SHA,expectedSha:SHA,serviceUnit:unit,workingDirectory:cwd,mainPid:4511,status:'held',outcome:'held',reason:'QUALITY102_CAUSAL_V1_POSITION_HELD',newOrdersAllowed:false,ordersSent:0,tickStartedAt:t0,tickCompletedAt:t1};
function fixture(){const sources=src(),component=qsrc(sources);let readCount=0;let attestCount=0;
 const books={pin:JSON.stringify({schema:"disdex-runner-pin-manifest/v1",target:"professional-dismanager.net",runners:{QUALITY102_CAUSAL_V1:{sha:SHA,serviceUnit:unit}}}),marker:SHA+'\n',state:JSON.stringify(component.raw),legacy:JSON.stringify(legacy),tick:JSON.stringify(tick)};
 return {sources,component,books,inv:{...runtime}, getReadCount:()=>readCount,getAttestCount:()=>attestCount,proofArgs:{source:component,mode:"ATTEST_EACH_PEER",positions:structuredClone(pos),orders:structuredClone(orders),capturedAt:now-1000,clock:()=>now,
  async read(k){ readCount++;return books[k];},async attest(_sha,_pid){attestCount++;return {...fixtureRef.inv};}}};
}
let fixtureRef;
function fresh(){const f=fixture();fixtureRef=f;return f;}
const mk=(f,proof)=>buildV4AccountMark({sources:f.sources,venue:{capturedAt:now-1000,equityUsd:100,positions:[{symbol,quantity:-321,markPrice:.023}]},registry:{schema:1,accountScope:"ASTER_FUTURES",entries:[],updatedAt:now},state:{legs:{}},expectedPeerSha:SHA,now,eventId:"TEST_SIGNED_MARK",peerLineageMode:"ATTEST_EACH_PEER",q102HeldProof:proof});
test("reproduces the native 6h halt and fixes only V4's same signed mark with a fresh branded Q102 proof",async()=>{
 const f=fresh();assert.throws(()=>mk(f),/STALE_PEER_OWNER_SNAPSHOT/); const p=await collectFreshQ102Held(f.proofArgs);
 assert.ok(p);assert.equal(mk(f,p).event.foreign[0].owner,"Q102");assert.equal(f.component.raw.updatedAt,original);
 assert.throws(()=>v4PeerOwners(f.sources,SHA,now,"ATTEST_EACH_PEER"),/STALE_PEER_OWNER_SNAPSHOT/);
 assert.equal(f.getAttestCount(),2);
});
test("branded evidence cannot be copied, reused for different source or outlive exact deadline",async()=>{
 const f=fresh();const p=await collectFreshQ102Held(f.proofArgs);assert.ok(p);
 assert.equal(matchesFreshQ102Held({...p},f.component,now),false);assert.equal(matchesFreshQ102Held(p,structuredClone(f.component),now),false);
 assert.equal(matchesFreshQ102Held(p,f.component,now+30_000),false);
});
test("good peer still rejects mismatched current account inventory",async()=>{
 const f=fresh(),p=await collectFreshQ102Held(f.proofArgs);assert.ok(p); const a=mk(f,p);assert.equal(a.event.foreign[0].qty,321);
 for(const bad of [[],[{symbol,quantity:-320,markPrice:.0230}]])assert.throws(()=>buildV4AccountMark({sources:f.sources,venue:{capturedAt:now-1000,equityUsd:100,positions:bad},registry:{entries:[],updatedAt:now},state:{legs:{}},expectedPeerSha:SHA,now,eventId:"BAD_ACCOUNT",peerLineageMode:"ATTEST_EACH_PEER",q102HeldProof:p}),/VENUE_POSITION_OWNER_COUNT_MISMATCH|VENUE_OWNED_QUANTITY_MISMATCH/);
});
test("non-affected Q102 uses no extra file or venue work",async()=>{
 const f=fresh(); f.proofArgs.clock=()=>original+1;
 assert.equal(await collectFreshQ102Held(f.proofArgs),undefined);assert.equal(f.getReadCount(),0);
});
for(const [name,mutate] of Object.entries({
 "old signed read":f=>f.proofArgs.capturedAt=now-30001,"wrong symbol position":f=>f.proofArgs.positions[0].positionAmt="-323",
 "unknown native worker":f=>f.proofArgs.attest=async()=>{throw Error("BAD_WORKER");},
 "ambiguous stop":f=>f.proofArgs.orders.push(f.proofArgs.orders[0]),"later hour":f=>{f.proofArgs.clock=()=>(Date.UTC(2025,0,2,11));f.proofArgs.capturedAt=(Date.UTC(2025,0,2,11)-1);},
 "failed hold pass":f=>f.books.tick=JSON.stringify({...tick,status:"blocked"}),"no canonical pin":f=>f.books.pin="{}",
 "order ID mismatch":f=>f.proofArgs.orders[0].orderId++,"future state":f=>f.component.raw.updatedAt=now+1,
 "other peer":f=>f.component.kind="FET","unneeded proof for known flat":f=>delete f.component.raw.position,
 "unsupported order update":f=>f.proofArgs.orders[0].status="PARTIALLY_FILLED","foreign state manual review":f=>{f.component.raw.manualReview="bad";f.books.state=JSON.stringify(f.component.raw);},
 "peer state changed mid cycle":f=>{let i=0;f.proofArgs.read=async k=>k==="state"&&++i>1?JSON.stringify({...q,updatedAt:now-1}):f.books[k];},
 "worker generation changed":f=>{let i=0;f.proofArgs.attest=async()=>({...runtime,invocation:++i>1?"c".repeat(32):runtime.invocation});}
}))test("rejects "+name,async()=>{const f=fresh();mutate(f);assert.equal(await collectFreshQ102Held(f.proofArgs),undefined);});

const {collectQ102HeldForSignedAccount,matchesQ102HeldHourWait,V4Q102HourWait}=require("../lib/v12-v4-q102-held-peer-proof.ts");
const rolled=(Date.UTC(2025,0,2,11));
function nextHourWindow(elapsed=40000){const f=fresh(),at=rolled+elapsed;f.proofArgs.clock=()=>at;f.proofArgs.capturedAt=at-1000;f.component.service.observedAt=at-100;return {f,at};}
test("an exact prior-hour proof at the scheduled transition is WAIT-ONLY and cannot bless a signed account mark",async()=>{const {f,at}=nextHourWindow(),p=await collectQ102HeldForSignedAccount(f.proofArgs);assert.equal(p?.kind,"Q102_HELD_HOUR_WAIT_ONLY");assert(machesOnly(p,f,at));assert(!matchesFreshQ102Held(p,f.component,at));});
test("a confirmed protected Q102 position with a blocked quote only defers V4 entries",async()=>{
 const f=fresh();
 f.books.tick=JSON.stringify({...tick,status:"blocked-local",outcome:"blocked-local",
  reason:"Q102 active mark quote is stale or invalid."});
 const proof=await collectQ102HeldForSignedAccount(f.proofArgs);
 assert.equal(proof?.kind,"Q102_HELD_QUOTE_WAIT_ONLY");
 assert(machesOnly(proof,f,now));
 assert.equal(matchesFreshQ102Held(proof,f.component,now),false);
 assert.throws(()=>mk(f,proof),/STALE_PEER_OWNER_SNAPSHOT/);
 const wait=new V4Q102HourWait(proof.waitUntil,proof);
 assert.equal(wait.message,"V4_Q102_HELD_QUOTE_WAIT");
 assert.equal(wait.retryAt(now),60_000);
 assert.equal(await waitLocallyForQ102HeldHour(proof,now+179_999,f.proofArgs.read,f.proofArgs.attest),true);
 assert.equal(await waitLocallyForQ102HeldHour(proof,now+180_000,f.proofArgs.read,f.proofArgs.attest),false);
 assert.equal(await collectFreshQ102Held(f.proofArgs),undefined);
});
test("a blocked Q102 quote cannot defer V4 when signed protection or the exact no-order result is missing",async()=>{
 for(const change of [{ordersSent:1},{newOrdersAllowed:true},{reason:"Q102_ENTRY_HISTORY_UNAVAILABLE"},
  {outcome:"held"},{reduceOnly:false},{missingStop:true}]){
  const f=fresh();
  const {reduceOnly,missingStop,...tickChange}=change;
  f.books.tick=JSON.stringify({...tick,status:"blocked-local",outcome:"blocked-local",
   reason:"Q102 active mark quote is stale or invalid.",...tickChange});
  if(reduceOnly===false)f.proofArgs.orders[0].reduceOnly=false;
  if(missingStop)f.proofArgs.orders=[];
  assert.equal(await collectQ102HeldForSignedAccount(f.proofArgs),undefined);
 }
});
function machesOnly(p,f,at){return matchesQ102HeldHourWait(p,f.component,at,f.proofArgs.capturedAt)}
for(const [n,m] of Object.entries({late:f=>{f.proofArgs.clock=()=>rolled+180001;f.proofArgs.capturedAt=rolled+180000;f.component.service.observedAt=rolled+180000;},wrongStop:f=>f.proofArgs.orders[0].reduceOnly=false,mismatch:f=>f.proofArgs.positions[0].positionAmt="-319",newBoot:f=>{let k=0;f.proofArgs.attest=async()=>({...runtime,boot:++k===1?runtime.boot:"e".repeat(32)});}}))test("boundary still rejects "+n,async()=>{const {f}=nextHourWindow();m(f);assert.equal(await collectQ102HeldForSignedAccount(f.proofArgs),undefined);});
test("boundary waiting error is bounded and cannot turn into a permission",()=>{const e=new V4Q102HourWait(rolled+180000);assert.equal(e.retryAt(rolled+5000),60000);assert.equal(e.retryAt(rolled+179000),1000);assert.equal(e.retryAt(rolled+180000),undefined);});

const {mayV4WaitForQ102HourNoOrder}=require("../lib/v12-v4-q102-held-peer-proof.ts");
const waiter={verifiedNoV4Work:true,owners:[{owner:"Q102"}],venuePositionCount:1,venueOpenOrderCount:1,
 registry:{accountScope:"ASTER_FUTURES",updatedAt:rolled+1000,entries:[{status:"RELEASED"}]}, observedAt:rolled+10000};
test("native bounded wait admits only the proved current Q102-only exposure shape",()=>assert.equal(mayV4WaitForQ102HourNoOrder(waiter),true));
for(const [n,m] of Object.entries({ ownLeg:x=>x.verifiedNoV4Work=false,otherPeer:x=>x.owners.push({owner:"FET"}),extraOrder:x=>x.venueOpenOrderCount++,
 noStop:x=>x.venueOpenOrderCount=0, extraPosition:x=>x.venuePositionCount++, staleRegistry:x=>x.registry.updatedAt=x.observedAt-180001,
 futureRegistry:x=>x.registry.updatedAt=x.observedAt+1, queuedOrder:x=>x.registry.entries.push({status:"PENDING"})}))
 test("native no-order wait rejects "+n,()=>{const b=structuredClone(waiter);m(b);assert.equal(mayV4WaitForQ102HourNoOrder(b),false);});

const {waitLocallyForQ102HeldHour}=require("../lib/v12-v4-q102-held-peer-proof.ts");
test("an established no-order wait locally rechecks immutable proof; no new venue read",async()=>{const {f,at}=nextHourWindow();const p=await collectQ102HeldForSignedAccount(f.proofArgs);assert.equal(p?.kind,"Q102_HELD_HOUR_WAIT_ONLY");const reads=f.getReadCount();assert.equal(await waitLocallyForQ102HeldHour(p,at+50000,f.proofArgs.read,f.proofArgs.attest),true);assert(f.getReadCount()>reads);});
test("changed Q102 tick, restarted worker, or elapsed deadline end local wait and require normal signed arbiter",async()=>{const {f,at}=nextHourWindow();const p=await collectQ102HeldForSignedAccount(f.proofArgs);assert.ok(p);assert.equal(await waitLocallyForQ102HeldHour(p,rolled+180000,f.proofArgs.read,f.proofArgs.attest),false);const save=f.books.tick;f.books.tick=JSON.stringify({...tick,tickStartedAt:rolled+1000,tickCompletedAt:at-1000});assert.equal(await waitLocallyForQ102HeldHour(p,at+40000,f.proofArgs.read,f.proofArgs.attest),false);f.books.tick=save;f.inv.boot="e".repeat(32);assert.equal(await waitLocallyForQ102HeldHour(p,at+40000,f.proofArgs.read,f.proofArgs.attest),false);});

const {trustedV4HeldQ102Metadata}=require("../lib/v12-v4-q102-held-peer-proof.ts");
const root={uid:0,gid:1000,mode:0o770},tickMeta={uid:1000,gid:1000,mode:0o600};
test("accept exact documented /ticks root:deploy 0770 and private deploy tick, not arbitrary writable parents",()=>{
 assert(trustedV4HeldQ102Metadata("tick",root,tickMeta,1000,1000));
 assert(!trustedV4HeldQ102Metadata("state",root,tickMeta,1000,1000));
 assert(!trustedV4HeldQ102Metadata("tick",{...root,gid:323},tickMeta,1000,1000));
 assert(!trustedV4HeldQ102Metadata("tick",{...root,uid:1000},tickMeta,1000,1000));
 assert(!trustedV4HeldQ102Metadata("tick",{...root,mode:0o777},tickMeta,1000,1000));
 assert(!trustedV4HeldQ102Metadata("tick",root,{...tickMeta,gid:323},1000,1000));
 assert(!trustedV4HeldQ102Metadata("tick",root,{...tickMeta,mode:0o640},1000,1000));
});
test("root pin/marker may never be written by the runtime user or an outside group",()=>{
 assert(trustedV4HeldQ102Metadata("pin",{uid:0,gid:0,mode:0o755},{uid:0,gid:0,mode:0o444},1000,1000));
 assert(!trustedV4HeldQ102Metadata("pin",{uid:0,gid:0,mode:0o755},tickMeta,1000,1000));
 assert(!trustedV4HeldQ102Metadata("marker",{uid:0,gid:0,mode:0o755},{uid:0,gid:0,mode:0o664},1000,1000));
});
