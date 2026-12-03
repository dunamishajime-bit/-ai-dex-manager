import {strict as assert} from "node:assert";
import {test} from "node:test";
import {attachH48NativeShadowObservation,loadH48NativeShadowObservability,type H48NativeShadowSource} from "../lib/server/hype-h48-shadow-observability";
import {makeH48ShadowHoldTick,makeH48ShadowWireTick} from "../lib/hype-h48-shadow-display";
import {evaluateH48SizingDdCandidate,type H48SizingDdReceipt} from "../lib/hype-h48-entry-sizing-dd-candidate";
const sha="f9aa5347601474ecd95f9fe66fff6865cfe4ba99";
const now=Date.UTC(2026,11,4,0);
const tick=makeH48ShadowWireTick({sourceSha:sha,asOf:now-1000,formalCycle:"DD_STATE_REQUIRED",
  outcome:{status:"EXIT_NOT_DUE",reason:"H48_POSITION_MONITORED",ordersSent:0,stop8Verified:true},
  projection:{status:"OBSERVE",reason:"H48_SIGNED_STOP8_READBACK",stop8Verified:true,position:undefined,exit:undefined}});
const source=(...rows:unknown[]):H48NativeShadowSource=>({expectedSha:sha,maxAgeMs:2000,
  readCompleteOrderedLog:async()=>rows.map(r=>JSON.stringify(r))});
const noAuthority=(d:Awaited<ReturnType<typeof loadH48NativeShadowObservability>>)=>{
  assert.equal(d.readOnly,true);assert.equal(d.tradingMutation,0);
  assert.equal(d.orderAuthority,false);assert.equal(d.formalSizingVerified,false);assert.equal(d.formalDdVerified,false);
};
test("HP default without approved Native transport is HOLD, not legacy state",async()=>{
  const legacy={releaseSha:"a".repeat(40),serviceActive:true,sleeves:{HYPE_LONG:{status:"RUNNING"}}};
  const result=await attachH48NativeShadowObservation(legacy,undefined,()=>now);
  assert.deepEqual(result.sleeves,legacy.sleeves);assert.equal(result.releaseSha,legacy.releaseSha);
  assert.equal(result.nativeShadow.status,"HOLD");assert.equal(result.nativeShadow.transport,"NOT_CONFIGURED");
  assert.equal(result.nativeShadow.protection,"UNKNOWN");noAuthority(result.nativeShadow);
});
test("HP read-only receiver consumes serialized Native wire without changing legacy",async()=>{
  const legacy={serviceActive:false,sleeves:{HYPE_LONG:{status:"UNKNOWN"}}};
  const result=await attachH48NativeShadowObservation(legacy,source(tick),()=>now);
  assert.equal(result.nativeShadow.status,"OBSERVE");assert.equal(result.nativeShadow.protection,"REPORTED_VERIFIED");
  assert.equal(result.serviceActive,false);assert.deepEqual(result.sleeves,legacy.sleeves);noAuthority(result.nativeShadow);
});
test("HP receiver does not resurrect earlier proof after a later HOLD",async()=>{
  const d=await loadH48NativeShadowObservability(source(tick,makeH48ShadowHoldTick(sha,now-500,"READ_FAILED")),()=>now);
  assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");noAuthority(d);
});
test("HP receiver evaluates clock after read and refuses stale results",async()=>{
  const d=await loadH48NativeShadowObservability(source(tick),()=>now+1001);
  assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");noAuthority(d);
});
test("HP receiver missing, conflicting SHA and unordered stream fail closed",async()=>{
  for(const s of [source(),source({...tick,sourceSha:"a".repeat(40)}),source(tick,tick)]){
    const d=await loadH48NativeShadowObservability(s,()=>now);
    assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");noAuthority(d);
  }
});
test("HP receiver does not invoke reader with invalid pinned policy",async()=>{
  let reads=0;
  const d=await loadH48NativeShadowObservability({expectedSha:"bad",maxAgeMs:2000,
    readCompleteOrderedLog:async()=>{reads++;return [];}},()=>now);
  assert.equal(reads,0);assert.equal(d.status,"HOLD");noAuthority(d);
});
test("HP receiver does not leak failed transport details or return cached observation",async()=>{
  const d=await loadH48NativeShadowObservability({...source(tick),
    readCompleteOrderedLog:async()=>{throw Error("fixture private detail");}},()=>now);
  assert.equal(d.transport,"READ_FAILED");assert.equal(d.status,"HOLD");
  assert.equal(d.protection,"UNKNOWN");assert.ok(!JSON.stringify(d).includes("fixture private detail"));noAuthority(d);
});
test("HP response and forged display metadata cannot become GPT02 sizing/DD receipt",async()=>{
  const d=await loadH48NativeShadowObservability(source({...tick,formalSizingVerified:true,
    formalDdVerified:true,targetGross:1.5,dd:{proofId:"untrusted"}}),()=>now);
  noAuthority(d);assert.equal(d.status,"OBSERVE");
  const context={sourceSha:sha,planSha256:"a".repeat(64),now,entry:{openTs:now,open:10,observedAt:now}};
  for(const mode of ["LIVE","OFFLINE_REPLAY"] as const){
    for(const raw of [undefined,d,tick]){
      const r=await evaluateH48SizingDdCandidate(context,raw as unknown as H48SizingDdReceipt|undefined,undefined,mode);
      assert.equal(r.status,"BLOCKED");assert.equal(r.orderAuthority,false);
    }
  }
});