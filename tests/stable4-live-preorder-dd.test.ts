import test from "node:test";
import assert from "node:assert/strict";
import {assertStable4EntryDd,isNewExposureOrder} from "../lib/stable4-live-preorder-dd";
const sha="a".repeat(40),now=1800000000000;
const ids=["V4","Q102","PENGU","FET","IDLE","HYPE","V52"];
function snapshot():any{return {schema:"stable4-cumulative-dd-ledger/v1",liveEvidence:{source:"SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE",status:"RECONCILED",baselineAt:now-1000},
 state:{schema:"disdex-runner-cumulative-dd/v1",releaseSha:sha,updatedAt:now,proofId:"signed-current",accountEquityUsd:100,
 netMtmPnlUsd:Object.fromEntries(ids.map(r=>[r,0])),runners:Object.fromEntries(ids.map(r=>[r,{index:1,peak:1,currentDd:0,maximumDd:0}]))}};}
test("every actual Runner receives its own pre-order DD decision",()=>{
 for(const runner of ids)assert.doesNotThrow(()=>assertStable4EntryDd(snapshot(),runner,sha,now));
 const s=snapshot();s.state.runners.IDLE={index:.69,peak:1,currentDd:.31,maximumDd:.31};
 assert.throws(()=>assertStable4EntryDd(s,"IDLE",sha,now),/MAX_DD_EXCEEDED/);
 assert.doesNotThrow(()=>assertStable4EntryDd(s,"FET",sha,now));
});
test("missing, stale, unverified and wrong-source marks never become zero DD",()=>{
 for(const s of [undefined,{}, {...snapshot(),liveEvidence:{source:"OFFLINE"}},(()=>{const x=snapshot();x.state.updatedAt=now-120001;return x;})()]){
  assert.throws(()=>assertStable4EntryDd(s,"IDLE",sha,now));
 }
 assert.throws(()=>assertStable4EntryDd(snapshot(),"IDLE","b".repeat(40),now));
});
test("sticky cumulative DD survives recovery and the UTC boundary",()=>{
 const s=snapshot();s.state.runners.V4={index:1,peak:1,currentDd:0,maximumDd:.31};
 assert.throws(()=>assertStable4EntryDd(s,"V4",sha,now),/MAX_DD_EXCEEDED/);
 assert.throws(()=>assertStable4EntryDd(s,"V4",sha,now+86400000));
});
test("DD never blocks protective STOP, reduce-only exits or cancels",()=>{
 assert.equal(isNewExposureOrder("POST","/fapi/v3/order",{reduceOnly:"true"}),false);
 assert.equal(isNewExposureOrder("POST","/fapi/v3/order",{closePosition:true}),false);
 assert.equal(isNewExposureOrder("DELETE","/fapi/v3/order",{}),false);
 assert.equal(isNewExposureOrder("POST","/fapi/v3/leverage",{}),false);
 assert.equal(isNewExposureOrder("POST","/fapi/v3/order",{reduceOnly:"false",type:"MARKET"}),true);
});
