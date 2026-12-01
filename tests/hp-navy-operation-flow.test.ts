import assert from "node:assert/strict";
import test from "node:test";
import { jstDay,jstTime,runnerLabel,matchPositionOwner,operationMotion,RUNNERS,type OwnerPosition } from "../lib/hp-operation-summary";
const owner:OwnerPosition={logic:"V4",symbol:"BTCUSDT",side:"LONG",quantity:0.01,entryPrice:100,signalAt:null,entryAt:null,fillAt:null};
test("seven lanes in the approved display order",()=>assert.deepEqual(RUNNERS.map(x=>x[1]),["V4","V52","PENGU","Q102","IDLE","HYPE","FET"]));
test("signed venue matching requires unique owner and exact side/quantity/price",()=>{
 assert.equal(matchPositionOwner([owner],owner),owner);
 assert.equal(matchPositionOwner([owner,{...owner,logic:"Q102"}],owner),null);
 for(const p of [{...owner,quantity:0.02},{...owner,entryPrice:120},{...owner,side:"SHORT"},{...owner,symbol:"ETHUSDT"}])assert.equal(matchPositionOwner([owner],p),null);
});
test("legacy V12 cannot be mislabelled as V4",()=>{
 assert.equal(runnerLabel("V12_X1.00_ALL","V12"),"V12");
 assert.equal(runnerLabel("V12_V4","V12"),"V4");
 assert.equal(runnerLabel("HYPE_TREND_LONG","UNATTRIBUTED"),"HYPE");
 assert.equal(runnerLabel("IDLE_PRIORITY_SHORT","UNATTRIBUTED"),"IDLE");
});
test("JST day boundary and unavailable timestamps",()=>{
 assert.notEqual(jstDay("2026-12-01T14:59:59Z"),jstDay("2026-12-01T15:00:00Z"));
 assert.equal(jstTime(null),"未取得");
 assert.equal(jstTime("invalid"),"未取得");
});
test("signal and skip motion uses a constant distance-based speed",()=>{
 for(const [,logic] of RUNNERS){
  const e=operationMotion("SIGNAL",logic,null);
  const s=operationMotion("SKIPPED",logic,null);
  assert.ok(e.path.startsWith("M 112 132"));
  assert.ok(e.tagFraction>0&&e.tagFraction<1);
  assert.ok(Math.abs(s.seconds-e.seconds-1.73)<1e-10);
 }
 assert.equal(operationMotion("ENTRY_FILL","V4",null).seconds,2.5);
 assert.equal(operationMotion("EXIT_FILL","V4",null).path,"");
 assert.equal(operationMotion("SIGNAL","UNATTRIBUTED",null).path,"");
});
