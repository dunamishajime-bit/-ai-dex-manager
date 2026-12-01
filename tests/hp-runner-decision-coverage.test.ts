import assert from "node:assert/strict";
import test from "node:test";
import {classifyMonitorDecision} from "../lib/hp-runner-decision-coverage";
import {RUNNERS} from "../lib/hp-operation-summary";
const now=1796100000000;
const obs=(monitorState:Record<string,unknown>)=>({matchesCurrent:true,monitorOnly:true,processActive:true,updatedAt:now,monitorState});
test("all seven runners have an explicit evidence classification",()=>{
 for(const [,name] of RUNNERS)assert.equal(classifyMonitorDecision(name,null,now).status,"UNAVAILABLE");
});
test("Q102 and V52 read-only preflight is not no-signal",()=>{
 for(const name of ["Q102","V52"] as const)assert.equal(classifyMonitorDecision(name,obs({status:"observing",positionCount:0}),now).status,"PRECHECK_ONLY");
});
test("V4 kill switch blocks evaluation rather than marking a skipped trade",()=>assert.equal(classifyMonitorDecision("V4",obs({status:"blocked"}),now).status,"BLOCKED_PRECHECK"));
test("PENGU explicit no-signal text is distinct from missing data",()=>{
 assert.equal(classifyMonitorDecision("PENGU",obs({status:"shadow",message:"PENGU V8 base Long/Short conditions are not active."}),now).status,"NO_SIGNAL");
 assert.equal(classifyMonitorDecision("PENGU",obs({status:"shadow"}),now).status,"PRECHECK_ONLY");
});
test("FET candidate, blocked candidate and no candidate are distinct",()=>{
 const signal={symbol:"FETUSDT",side:"LONG",referenceTs:now-1000};
 assert.equal(classifyMonitorDecision("FET",obs({signal,eligible:true}),now).status,"CANDIDATE");
 assert.equal(classifyMonitorDecision("FET",obs({signal,eligible:false}),now).status,"BLOCKED_CANDIDATE");
 assert.equal(classifyMonitorDecision("FET",obs({signal:null,eligible:false,blockReason:"NO_SIGNAL"}),now).status,"NO_SIGNAL");
});
test("stale or mismatched decision is never shown as a fresh no-signal",()=>{
 for(const name of ["HYPE","IDLE","PENGU","FET"] as const){
  assert.equal(classifyMonitorDecision(name,{...obs({}),updatedAt:now-300001},now).status,"STALE");
  assert.equal(classifyMonitorDecision(name,{...obs({}),matchesCurrent:false},now).status,"STALE");
 }
});
test("monitor observation does not grant order authority",()=>{
 for(const [,name] of RUNNERS)assert.equal(classifyMonitorDecision(name,obs({}),now).newOrdersAllowed,false);
});
