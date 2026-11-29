/** Native V4 candidate-window/priority fixtures, no external adapters or venue calls. */
import test from "node:test";
import assert from "node:assert/strict";
import {createProductionState,planProductionEntry,applyProductionEvent,HOUR,type State} from "../lib/v12-v4-production-lifecycle";
import {V4RunnerEngine} from "../lib/v12-v4-runner-engine";
import {evaluateV12V4Routes,type V12V4ShadowCandidate} from "../lib/v12-multilogic-v4-shadow";
const t=200*HOUR;
const init={equityUsd:1000,foreign:[],holdProtected:false};
const normalizer:any={normalizeMarketQuantity:async(_s:string,q:number,p:number)=>({quantity:q,quantityText:String(q),notional:q*p})};
const make=(symbol:string,rank:number,eligibleEntryTs=t):V12V4ShadowCandidate=>{
 const c=evaluateV12V4Routes({symbol,sourceSide:"SHORT",sourceSignalTs:eligibleEntryTs,age:2,volRatio:.5,er24:.5})[0];
 return {...c,symbol,rank,eligibleEntryTs,sourceSignalTs:eligibleEntryTs,route:"REC_X01_TIME_24H",family:"RECOVERY_X",effectiveSide:"LONG",requestedGross:.1};
};
const key=(c:V12V4ShadowCandidate)=>[c.symbol,c.route,c.effectiveSide,c.eligibleEntryTs].join("|");
const plan=(state:State,c:V12V4ShadowCandidate,observedAtMs:number,eventId:string)=>planProductionEntry(state,{candidate:c,ts:c.eligibleEntryTs,observedAtMs,eventId,referencePrice:100,minimumOrderNotionalUsd:5,quantityNormalizer:normalizer,entryAtr:2});
function fixture(state:State,now:number,advanceOnRead=0){
 const calls:string[]=[];let authority=0;let clock=now;
 const engine=new V4RunnerEngine({
  store:{read:()=>({state,intents:{}})},now:()=>clock,
  assertEntrySafety:async()=>{},assertSourceParity:async()=>{},
  referencePrice:async(s:string)=>{calls.push(s);clock+=advanceOnRead;return 100;},
  minimumVenueOrderNotional:async()=>5,requiredResidentStop:async()=>92,
  quantityNormalizer:normalizer,
  assertAuthority:async()=>{authority++;throw Error("FIXTURE_AUTHORITY_DENIED_NO_SEND");}
 } as any);
 const run=(candidates:V12V4ShadowCandidate[],extra={})=>(engine as any).tryCandidate({
   candidates,candidateCount:candidates.length,entryAtrByCandidate:Object.fromEntries(candidates.map(c=>[key(c),2])),...extra
 },undefined,undefined);
 return {run,calls,authority:()=>authority};
}
test("V4 live observation validity is inclusive at 15 min and rejects future or expired",async()=>{
 const s=createProductionState(init),c=make("ETHUSDT",1);
 assert.equal((await plan(s,c,t,"start")).ts,t);
 assert.equal((await plan(s,c,t+900000,"end")).ts,t+900000);
 await assert.rejects(plan(s,c,t+900001,"late"),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);
 await assert.rejects(plan(s,c,t-1,"future"),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);
 const p=await plan(s,c,t+60000,"later");const next=applyProductionEvent(s,p);
 await assert.rejects(plan(next,make("SOLUSDT",1),t+59999,"reversed"),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);
 await assert.rejects(plan(next,c,t+60001,"duplicate"),/DUPLICATE_ENTRY/);
});
test("V4 actual candidate loop sorts, skips stale/future/consumed, then checks exactly one fresh rank",async()=>{
 const a=make("ETHUSDT",1),b=make("SOLUSDT",1),c=make("AAVEUSDT",2),stale=make("BTCUSDT",0,t-HOUR),future=make("BNBUSDT",0,t+HOUR);
 const initial=createProductionState(init),f=fixture(initial,t+60000);
 await assert.rejects(f.run([c,b,future,a,stale]),/FIXTURE_AUTHORITY_DENIED_NO_SEND/);
 assert.deepEqual(f.calls,["ETHUSDT"]);assert.equal(f.authority(),1);
 const p=await plan(initial,a,t+30000,"fixture-consumed");
 const f2=fixture(applyProductionEvent(initial,p),t+60000);
 await assert.rejects(f2.run([c,b,a,stale,future]),/FIXTURE_AUTHORITY_DENIED_NO_SEND/);
 assert.deepEqual(f2.calls,["SOLUSDT"]);assert.equal(f2.authority(),1);
});
test("V4 rank admission hold stops lower ranks before any authority or send",async()=>{
 const a=make("ETHUSDT",1),b=make("SOLUSDT",2);
 const s=createProductionState(init);
 const f=fixture({...s,cooldown:{...s.cooldown,[a.symbol+":"+a.route]:t+HOUR}},t);
 const out=await f.run([b,a]);
 assert.equal(out.reason,"V4_ENTRY_ADMISSION_HOLD:COOLDOWN");
 assert.deepEqual(f.calls,["ETHUSDT"]);assert.equal(f.authority(),0);assert.equal(out.orderEnabled,false);
});
test("R21 release gate stays closed before quote reads, authority and dispatch",async()=>{
 const f=fixture(createProductionState(init),t);
 const out=await f.run([make("ETHUSDT",1)],{adoptedR21:true});
 assert.equal(out.reason,"R21_EXACT_NEW_ROUTE_CERT_REQUIRED");assert.deepEqual(f.calls,[]);assert.equal(f.authority(),0);
});
test("V4 delayed quote crossing deadline fails before authority; classify planner error mismatch",async()=>{
 const f=fixture(createProductionState(init),t+899999,2);
 await assert.rejects(f.run([make("ETHUSDT",1)]),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);
 assert.equal(f.authority(),0);assert.deepEqual(f.calls,["ETHUSDT"]);
});
