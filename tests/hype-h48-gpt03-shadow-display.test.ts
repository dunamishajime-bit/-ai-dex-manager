import {strict as assert} from "node:assert";
import {test} from "node:test";
import {decodeH48ShadowDisplay} from "../lib/hype-h48-shadow-display";
const sha="409148aa383d908531320fa8240a2780f7dc40ea";
const now=Date.UTC(2026,11,4,0);
const policy={expectedSha:sha,now,maxAgeMs:60_000};
const tick={event:"h48-native-shadow-tick",sourceSha:sha,mode:"SHADOW",
  asOf:now-1000,formalCycle:"DD_STATE_REQUIRED",status:"EXIT_NOT_DUE",
  formalObservationStatus:"OBSERVE",stop8Verified:true,
  orderAuthority:false,ordersSent:0,cancelsSent:0,positionChangesSent:0};
const decode=(row:unknown,p=policy)=>decodeH48ShadowDisplay(
  row===undefined?undefined:JSON.parse(JSON.stringify(row)),p);
test("current SHADOW wire tick reports protection without granting authority or DD",()=>{
  const d=decode(tick);
  assert.equal(d.status,"OBSERVE"); assert.equal(d.protection,"REPORTED_VERIFIED");
  assert.equal(d.asOf,tick.asOf); assert.equal(d.orderAuthority,false);
  assert.equal(d.formalSizingVerified,false); assert.equal(d.formalDdVerified,false);
});
test("flat research observation does not report verified protection",()=>{
  const d=decode({...tick,status:"RESEARCH_RECORDED",candidate:false,stop8Verified:false});
  assert.equal(d.status,"OBSERVE"); assert.equal(d.protection,"UNKNOWN");
});
test("verified time boundary is observation only",()=>{
  const d=decode({...tick,status:"EXIT_DUE_NOT_AUTHORIZED"});
  assert.equal(d.status,"OBSERVE"); assert.equal(d.orderAuthority,false);
});
for(const [name,row] of [
  ["missing",undefined],["error log",{event:"h48-native-shadow-tick",status:"HOLD"}],
  ["old source",{...tick,sourceSha:"a".repeat(40)}],["wrong mode",{...tick,mode:"LIVE"}],
  ["expired after restart",{...tick,asOf:now-60001}],["future",{...tick,asOf:now+1}],
  ["missing timestamp",{...tick,asOf:undefined}],["unknown status",{...tick,status:"OPEN"}],
  ["HOLD even with old proof",{...tick,formalObservationStatus:"HOLD"}],
  ["monitor HOLD",{...tick,status:"HOLD"}],["unverified exit",{...tick,stop8Verified:false}],
  ["flat research with contradictory STOP8 proof",{...tick,status:"RESEARCH_RECORDED",candidate:false,stop8Verified:true}],
  ["unallocated candidate",{...tick,status:"RESEARCH_RECORDED",candidate:true}],
  ["authority conflict",{...tick,orderAuthority:true}],["missing zero counter",{...tick,cancelsSent:undefined}],
  ["nonzero counter",{...tick,ordersSent:1}],["string proof",{...tick,stop8Verified:"true"}],
] as const) test("display holds: "+name,()=>{
  const d=decode(row);assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");
  assert.equal(d.orderAuthority,false);assert.equal(d.formalDdVerified,false);
});
test("freshness boundary and invalid display policy",()=>{
  assert.equal(decode({...tick,asOf:now-60000}).status,"OBSERVE");
  assert.equal(decode(tick,{...policy,maxAgeMs:0}).status,"HOLD");
});
import {makeH48ShadowHoldTick,makeH48ShadowWireTick,decodeH48ShadowOrderedLog} from "../lib/hype-h48-shadow-display";
const wire=(time=now-1000)=>makeH48ShadowWireTick({sourceSha:sha,asOf:time,
  formalCycle:"DD_STATE_REQUIRED",
  outcome:{status:"EXIT_NOT_DUE",reason:"H48_POSITION_MONITORED",ordersSent:0,stop8Verified:true},
  projection:{status:"OBSERVE",reason:"H48_SIGNED_STOP8_READBACK",stop8Verified:true,position:undefined,exit:undefined}});
const batch=(...rows:unknown[])=>decodeH48ShadowOrderedLog(rows.map(x=>JSON.stringify(x)),policy);
test("actual wire builder serializes read-only observation for display decoder",()=>{
  const d=batch(wire());assert.equal(d.protection,"REPORTED_VERIFIED");
  assert.equal(d.formalDdVerified,false);assert.equal(d.orderAuthority,false);
});
for(const reason of ["ASTER_SINGLE_WRITER_LOCK_BUSY","H48_NATIVE_SHADOW_READ_FAILED","H48_FORMAL_SIZING_DD_REQUIRED"]){
  test("new HOLD replaces previous protection: "+reason,()=>{
    const h=makeH48ShadowHoldTick(sha,now-500,reason);
    const d=batch(wire(),h);assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");
    assert.equal(d.asOf,now-500);
  });
}
test("projection HOLD serializes as HOLD without candidate or STOP proof",()=>{
  const h=makeH48ShadowWireTick({sourceSha:sha,asOf:now,formalCycle:"H48_FORMAL_SIZING_DD_REQUIRED",
    outcome:{status:"RESEARCH_RECORDED",reason:"RESEARCH_CANDIDATE",candidate:true,ordersSent:0},
    projection:{status:"HOLD",reason:"H48_FORMAL_SIZING_DD_REQUIRED",stop8Verified:false,position:undefined,exit:undefined}});
  assert.equal(h.status,"HOLD");assert.equal(h.stop8Verified,false);
  assert.equal(batch(h).status,"HOLD");
});
test("fatal, malformed, missing and out-of-order streams cannot revive old proof",()=>{
  const old=wire(now-1000),h=makeH48ShadowHoldTick(sha,now-500,"HOLD");
  for(const d of [batch(old,{event:"h48-native-shadow-fatal",status:"FAIL_CLOSED"}),
    decodeH48ShadowOrderedLog([JSON.stringify(old),"{truncated"],policy),
    batch(),batch(h,old),batch(h,wire(now-500)),batch(old,wire(now+1))]){
    assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");
  }
});
test("newer current observation after HOLD is observation only",()=>{
  const d=batch(makeH48ShadowHoldTick(sha,now-2000,"HOLD"),wire(now-1000));
  assert.equal(d.status,"OBSERVE");assert.equal(d.orderAuthority,false);
});
