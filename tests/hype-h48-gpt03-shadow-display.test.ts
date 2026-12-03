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