import {strict as assert} from "node:assert";
import {test} from "node:test";
import {loadReviewedH48NativeDisplaySource,selectH48ReviewedDisplaySource} from "../lib/server/hype-h48-shadow-reviewed-source";
import {makeH48NativeJournalSource,type H48NativeJournalPin} from "../lib/server/hype-h48-shadow-journal-source";
import {attachH48NativeShadowObservation} from "../lib/server/hype-h48-shadow-observability";
import {makeH48ShadowWireTick} from "../lib/hype-h48-shadow-display";

const sha="d767e3b3ad1624742ddbd15221dc29f53977a114",now=Date.UTC(2026,11,4,0);
const pin:H48NativeJournalPin={expectedSha:sha,serviceUnit:"disdex-h48-native-shadow@"+sha+".service",
  releaseRoot:"/home/deploy/disdex-trading/releases/"+sha,maxAgeMs:2000,
  expectedExecPath:"/usr/bin/node",expectedExecArgv:"node scripts/disdex-hype-h48-native-shadow.ts --protected-stop8-shadow --daemon"};
test("unpopulated reviewed registry leaves default HP display HOLD without executing commands",async()=>{
  assert.equal(loadReviewedH48NativeDisplaySource(),undefined);
  const data=await attachH48NativeShadowObservation({serviceActive:true},loadReviewedH48NativeDisplaySource(),()=>now);
  assert.equal(data.nativeShadow.status,"HOLD");
  assert.equal(data.nativeShadow.transport,"NOT_CONFIGURED");
  assert.equal(data.nativeShadow.orderAuthority,false);
});
test("invalid or ambiguous pins never reach journal factory",()=>{
  let calls=0;
  const factory=()=>{calls++;throw Error("unexpected factory");};
  for(const pins of [[],[pin,pin],[{...pin,serviceUnit:"disdex-hype-long@"+sha+".service"}],
    [{...pin,expectedSha:"bad"}],[{...pin,releaseRoot:"/tmp"}],[{...pin,maxAgeMs:0}],
    [{...pin,expectedExecPath:"/bin/sh"}],[{...pin,expectedExecArgv:"node --self-test"}]]){
    assert.equal(selectH48ReviewedDisplaySource(pins,factory),undefined);
  }
  assert.equal(calls,0);
});
test("factory failures are fail closed",()=>{
  assert.equal(selectH48ReviewedDisplaySource([pin],()=>{throw Error("private");}),undefined);
});
test("fixture reviewed pin joins journal reader to HP observation, not an authority",async()=>{
  const invocation="a".repeat(32);
  const unit=Object.entries({Id:pin.serviceUnit,LoadState:"loaded",ActiveState:"active",SubState:"running",
    WorkingDirectory:pin.releaseRoot,InvocationID:invocation,MainPID:"1234",
    ExecStart:"{ path=/usr/bin/node ; argv[]=node scripts/disdex-hype-h48-native-shadow.ts --protected-stop8-shadow --daemon ; }"}).map(([k,v])=>k+"="+v).join("\n");
  const tick=makeH48ShadowWireTick({sourceSha:sha,asOf:now-1000,formalCycle:"DD_STATE_REQUIRED",
    outcome:{status:"EXIT_NOT_DUE",reason:"H48_POSITION_MONITORED",ordersSent:0,stop8Verified:true},
    projection:{status:"OBSERVE",reason:"H48_SIGNED_STOP8_READBACK",stop8Verified:true,position:undefined,exit:undefined}});
  const source=selectH48ReviewedDisplaySource([pin],p=>makeH48NativeJournalSource(p,{
    readReleaseMarker:async()=>sha,
    run:async(program)=>program==="systemctl"?unit:JSON.stringify({
      _SYSTEMD_UNIT:pin.serviceUnit,_SYSTEMD_INVOCATION_ID:invocation,_PID:"1234",_TRANSPORT:"stdout",__CURSOR:"fixture",MESSAGE:JSON.stringify(tick)}),
  }));
  assert.ok(source);
  const d=await attachH48NativeShadowObservation({releaseSha:"b".repeat(40),serviceActive:false},source,()=>now);
  assert.equal(d.nativeShadow.status,"OBSERVE");assert.equal(d.nativeShadow.protection,"REPORTED_VERIFIED");
  assert.equal(d.nativeShadow.orderAuthority,false);assert.equal(d.nativeShadow.formalSizingVerified,false);
  assert.equal(d.nativeShadow.formalDdVerified,false);assert.equal(d.serviceActive,false);
});