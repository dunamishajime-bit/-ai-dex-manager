import test from "node:test";
import assert from "node:assert/strict";
import { validateNativeDisplayEvidence, Q102_HELD_REASON } from "../lib/server/pinned-native-runtime-display";
import { classifyQ102Holding, completeTick } from "../lib/server/hp-runner-order-observation";
import { classifyCurrentRunnerDecision } from "../lib/hp-runner-decision-coverage";
import { loadQuality102SymbolObservability } from "../lib/server/quality102-symbol-observability";
import { RUNNER_PIN_PREFIX } from "../lib/server/runner-pin-manifest";

const id = "QUALITY102_CAUSAL_V1", sha = "a".repeat(40), now = 1800000000000;
const pin = {sha, serviceUnit: RUNNER_PIN_PREFIX[id]+"@"+sha+".service", releaseRoot:"/releases/"+sha,
  statePath:"", tickPath:"", healthPath:"", evidenceMode:"legacy" as const};
const completed = now - 3500000, started = completed - 20000;
const tick = {schema:"disdex-runner-tick/v1",runnerId:id,runtimeSha:sha,expectedSha:sha,
  serviceUnit:pin.serviceUnit,workingDirectory:pin.releaseRoot,mainPid:11,tickStartedAt:started,tickCompletedAt:completed,
  status:"held",outcome:"held",reason:Q102_HELD_REASON,newOrdersAllowed:false,ordersSent:0};
const stop = {symbol:"TESTUSDT",side:"BUY",quantity:2,stopPrice:10,orderId:123,clientOrderId:"test",
  lastReconciledAt:completed-100,protected:true,readBackStatus:"VERIFIED"};
const position = {symbol:stop.symbol,side:-1,quantity:2,entryPrice:9,entryTs:now-86400000,residentStop:stop};
const state = {version:1,strategyId:id,mode:"LIVE",runtimeCommitSha:sha,updatedAt:position.entryTs,position};
const order = {orderId:123,clientOrderId:"test",side:"BUY",quantity:2,stopPrice:10,status:"NEW",reduceOnly:true};
const venue = {symbol:stop.symbol,positionSide:"SHORT",strategy:"Q102",quantity:2,protected:true,
  readBackStatus:"VERIFIED",lastReconciledAt:now-1000,orders:[order]};
const snapshot = {schema:"resident-stop-observation/v1",ok:true,readOnly:true,ordersSent:0,cancelsSent:0,
  ownerShaByStrategy:{Q102:sha},checkedAt:venue.lastReconciledAt,positions:[venue],orphanStops:[]};
type Obj = Record<string,unknown>;
function check(v:Obj=snapshot, s:Obj=state, t:Obj=tick, members=[10,11]) {
  return validateNativeDisplayEvidence(id,pin,10,t,s,{runtimeSha:"obsolete",mainPid:0},now,members,v);
}
function row(t:Obj=tick) {
  return completeTick({name:"Q102",process:"RUNNING",sourceSha:sha,permitExpiresAt:null,tickAt:null,
    decision:"UNKNOWN",runnerReportsNewOrdersAllowed:null},t,id,pin.serviceUnit,pin.releaseRoot,["10","11"],now,3900000);
}
test("hourly exit decision and current independent STOP establish holding, never entry permission",()=>{
  const proof = {...check(),env:{}};
  assert.equal(proof.safetyState,"POSITION_HELD");
  assert.equal(proof.liveEnabled,false);
  assert.equal(proof.updatedAt,completed);
  const result=classifyQ102Holding(row(),proof,10);
  assert.equal(classifyCurrentRunnerDecision(result).status,"POSITION_HELD");
  assert.equal(result.runnerReportsNewOrdersAllowed,false);
  assert.equal(result.permitExpiresAt,null);
  for (const invalid of [null,{...proof,mainPid:12},{...proof,updatedAt:now},{...proof,processActive:false}])
    assert.equal(classifyQ102Holding(row(),invalid,10).decision,"HOLDING_UNVERIFIED");
  assert.equal(classifyQ102Holding(row({...tick,reason:"OTHER_HOLD"}),proof,10).decision,"BLOCKED");
  assert.equal(row({...tick,status:"blocked-local",outcome:"blocked-local"}).decision,"BLOCKED");
});
test("owner, STOP, quantity and time must agree",()=>{
  for (const v of [{positions:[]},{positions:[venue,venue]}, {ownerShaByStrategy:{Q102:"b".repeat(40)}},
    {checkedAt:now+1},{checkedAt:now-301000,positions:[{...venue,lastReconciledAt:now-301000}]},
    {orphanStops:[{symbol:stop.symbol}]},{ok:false},{readOnly:false}]) assert.throws(()=>check({...snapshot,...v}));
  for(const patch of [{positionSide:"LONG"},{quantity:1},{protected:false},{strategy:"V4"},{orders:[]},
    ...[{side:"SELL"},{orderId:456},{clientOrderId:"foreign"},{reduceOnly:false},{quantity:1},
      {stopPrice:11},{status:"CANCELED"},{status:"PARTIALLY_FILLED"}].map(o=>({orders:[{...order,...o}]}))])
    assert.throws(()=>check({...snapshot,positions:[{...venue,...patch}]}));
});
test("stale decision, PID turnover, pending, manual review and old local STOP cannot show healthy holding",()=>{
  for(const patch of [{position:null},{pending:{}},{manualReview:"review"},{runtimeCommitSha:"old"},
    {position:{...position,residentStop:{...stop,lastReconciledAt:started-1}}}]) assert.throws(()=>check(snapshot,{...state,...patch}));
  for(const patch of [{mainPid:12},{serviceUnit:"other"},{ordersSent:1},{newOrdersAllowed:true},
    {tickStartedAt:now-4000000,tickCompletedAt:now-3999999}]) assert.throws(()=>check(snapshot,state,{...tick,...patch}));
  assert.throws(()=>check(snapshot,state,tick,[10]));
});
test("held slot suppresses historical candidate rankings without claiming zero signals",async()=>{
  const loadRuntime=async()=>({status:"POSITION_HELD" as const,runtimeSha:sha,expectedReleaseSha:sha,releaseShaVerified:true});
  const result=await loadQuality102SymbolObservability({loadRuntime});
  assert.equal(result.observationMode,"POSITION_HELD");
  assert.equal(result.rankingAvailable,false);
  assert.equal(result.items.length,0);
  await assert.rejects(loadQuality102SymbolObservability({loadRuntime:async()=>({...await loadRuntime(),releaseShaVerified:false})}));
});
