import {strict as assert} from "node:assert";
import {test} from "node:test";
import {makeH48NativeJournalSource,type H48NativeJournalReader} from "../lib/server/hype-h48-shadow-journal-source";
import {loadH48NativeShadowObservability} from "../lib/server/hype-h48-shadow-observability";
import {makeH48ShadowHoldTick,makeH48ShadowWireTick} from "../lib/hype-h48-shadow-display";
const sha="d7207bb63e37823e07e8a2a38a3ce72d4219fbf5";
const now=Date.UTC(2026,11,4,0);
const invocation="1".repeat(32);
const pin={expectedSha:sha,serviceUnit:"disdex-h48-native-shadow@"+sha+".service",
  releaseRoot:"/home/deploy/disdex-trading/releases/"+sha,maxAgeMs:2000};
const properties={Id:pin.serviceUnit,LoadState:"loaded",ActiveState:"active",SubState:"running",
  WorkingDirectory:pin.releaseRoot,InvocationID:invocation,MainPID:"1234",
  ExecStart:"{ path=/usr/bin/node ; argv[]=node scripts/disdex-hype-h48-native-shadow.ts --protected-stop8-shadow --daemon ; }"};
const show=(overrides:Record<string,string>={})=>Object.entries({...properties,...overrides}).map(([k,v])=>k+"="+v).join("\n");
const tick=makeH48ShadowWireTick({sourceSha:sha,asOf:now-1000,formalCycle:"DD_STATE_REQUIRED",
  outcome:{status:"EXIT_NOT_DUE",reason:"H48_POSITION_MONITORED",ordersSent:0,stop8Verified:true},
  projection:{status:"OBSERVE",reason:"H48_SIGNED_STOP8_READBACK",stop8Verified:true,position:undefined,exit:undefined}});
const journal=(message:unknown,overrides:Record<string,unknown>={})=>JSON.stringify({
  _SYSTEMD_UNIT:pin.serviceUnit,_SYSTEMD_INVOCATION_ID:invocation,_PID:"1234",_TRANSPORT:"stdout",__CURSOR:"cursor1",
  MESSAGE:JSON.stringify(message),...overrides});
function fixture(options:{before?:string;after?:string;raw?:string;marker?:string;lastMarker?:string;fail?:boolean}={}){
  const calls:Array<{program:string;args:readonly string[]}>=[];
  let reads=0,shows=0;
  const reader:H48NativeJournalReader={
    readReleaseMarker:async(path)=>{assert.equal(path,pin.releaseRoot+"/.disdex-release-sha");
      return ++reads===1?(options.marker??sha):(options.lastMarker??sha);},
    run:async(program,args)=>{calls.push({program,args});
      if(program==="systemctl")return ++shows===1?(options.before??show()):(options.after??show());
      if(options.fail)throw Error("private transport detail");
      return options.raw??journal(tick);}
  };
  return {reader,calls};
}
const load=(reader:H48NativeJournalReader)=>loadH48NativeShadowObservability(makeH48NativeJournalSource(pin,reader),()=>now);
test("journal source is bound to dedicated current invocation, and remains display only",async()=>{
  const f=fixture(),d=await load(f.reader);
  assert.equal(d.status,"OBSERVE");assert.equal(d.protection,"REPORTED_VERIFIED");
  assert.equal(d.orderAuthority,false);assert.equal(d.formalDdVerified,false);
  assert.deepEqual(f.calls.map(x=>x.program),["systemctl","journalctl","systemctl"]);
  assert.deepEqual(f.calls[1].args,["--no-pager","--quiet","--output=json","--lines=64",
    "_SYSTEMD_UNIT="+pin.serviceUnit,"_SYSTEMD_INVOCATION_ID="+invocation]);
});
test("invalid reviewed pin or legacy unit cannot construct a reader",()=>{
  const f=fixture();
  for(const p of [{...pin,serviceUnit:"disdex-hype-long@"+sha+".service"},
    {...pin,expectedSha:"bad"},{...pin,releaseRoot:"/tmp/other"},{...pin,maxAgeMs:0}])
    assert.throws(()=>makeH48NativeJournalSource(p,f.reader),/UNVERIFIED/);
  assert.equal(f.calls.length,0);
});
for(const [name,options] of [
  ["inactive unit",{before:show({ActiveState:"inactive"})}],
  ["wrong working directory",{before:show({WorkingDirectory:"/tmp"})}],
  ["legacy entrypoint",{before:show({ExecStart:"node scripts/disdex-hype-trend-live-runner.ts --daemon"})}],
  ["unprotected entrypoint",{before:show({ExecStart:"node scripts/disdex-hype-h48-native-shadow.ts --daemon"})}],
  ["initialization flag",{before:show({ExecStart:properties.ExecStart+" --initialize-shadow-if-flat"})}],
  ["release mismatch",{marker:"a".repeat(40)}],
  ["release changed during read",{lastMarker:"a".repeat(40)}],
  ["invocation changed",{after:show({InvocationID:"2".repeat(32)})}],
  ["PID changed",{after:show({MainPID:"9999"})}],
  ["foreign service log",{raw:journal(tick,{_SYSTEMD_UNIT:"other.service"})}],
  ["old invocation log",{raw:journal(tick,{_SYSTEMD_INVOCATION_ID:"2".repeat(32)})}],
  ["foreign PID in same invocation",{raw:journal(tick,{_PID:"5678"})}],
  ["missing PID",{raw:journal(tick,{_PID:undefined})}],
  ["numeric rather than trusted string PID",{raw:journal(tick,{_PID:1234})}],
  ["non-stdout transport",{raw:journal(tick,{_TRANSPORT:"journal"})}],
  ["missing transport",{raw:journal(tick,{_TRANSPORT:undefined})}],
  ["foreign-process tail cannot revive old proof",{raw:journal(tick)+"\n"+journal(tick,{__CURSOR:"cursor2",_PID:"5678"})}],
  ["duplicate cursor",{raw:journal(tick)+"\n"+journal(tick)}],
  ["malformed journal",{raw:"{truncated"}],
  ["transport failure",{fail:true}],
  ["empty journal",{raw:""}],
] as const) test("journal receiver fails closed: "+name,async()=>{
  const f=fixture(options),d=await load(f.reader);
  assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");
  assert.equal(d.orderAuthority,false);assert.equal(d.formalDdVerified,false);
  assert.ok(!JSON.stringify(d).includes("private transport detail"));
});
test("latest HOLD from current invocation replaces earlier protection",async()=>{
  const f=fixture({raw:journal(tick)+"\n"+journal(makeH48ShadowHoldTick(sha,now-500,"READ_FAILED"),{__CURSOR:"cursor2"})});
  const d=await load(f.reader);assert.equal(d.status,"HOLD");assert.equal(d.protection,"UNKNOWN");
});