import test from "node:test";
import assert from "node:assert/strict";
import {v4PeerOwners,liveV4PeerLineageMode,type V4PeerKind,type V4PeerSource} from "../lib/v12-v4-peer-state-owners";
import {parseV4SystemdShow} from "../lib/v12-v4-peer-service-attestation";
import {validateV4HypeShadowEnvironment,validateV4HypeShadowPin} from "../lib/v12-v4-hype-shadow-peer";

test("a different HYPE shadow release needs the exact Root monitor pin",()=>{
 const sha="b".repeat(40);
 const pin={sha,serviceUnit:`disdex-hype-long@${sha}.service`,
  releaseRoot:`/home/deploy/disdex-trading/releases/${sha}`,monitorOnly:true};
 validateV4HypeShadowPin({runners:{HYPE_TREND_LONG:pin}},sha);
 for(const invalid of [{...pin,monitorOnly:false},{...pin,sha:"c".repeat(40)},
  {...pin,serviceUnit:"disdex-hype-other.service"},{...pin,releaseRoot:"/home/deploy/disdex-trading/current"}]){
  assert.throws(()=>validateV4HypeShadowPin({runners:{HYPE_TREND_LONG:invalid}},sha),/V4_HYPE_SHADOW_RELEASE_NOT_PINNED/);
 }
 assert.throws(()=>validateV4HypeShadowPin({runners:{}},sha),/V4_HYPE_SHADOW_RELEASE_NOT_PINNED/);
});
const sha="a".repeat(40),oldSha="b".repeat(40),now=Date.now();
const kinds:V4PeerKind[]=["V12","PENGU","Q102","V52","FET","HYPE_LONG","IDLE","RESIDUAL"];
function sources():V4PeerSource[]{
 return kinds.map(kind=>{
  const runtime=kind==="V12"?oldSha:sha;
  const raw:any={updatedAt:now-40*60000,runtimeCommitSha:runtime};
  if(kind==="V12")Object.assign(raw,{schema:"v12-x1-all-runner-state/v2",
   strategyId:"V12_X1.00_ALL",mode:"LIVE"});
  if(kind==="PENGU")Object.assign(raw,{version:2,strategyId:"PENGU_DUAL_LS_V2_FINAL",mode:"LIVE"});
  if(kind==="V52")raw.positions={};
  if(kind==="FET")Object.assign(raw,{schema:"fet-brk48-residual-state/v1",strategyId:"FET_BRK48_RESIDUAL"});
  if(kind==="Q102")Object.assign(raw,{version:1,strategyId:"QUALITY102_CAUSAL_V1"});
  if(kind==="HYPE_LONG")Object.assign(raw,{schema:"disdex-hype-zec-long/v1",mode:"LIVE"});
  if(kind==="IDLE")raw.positions=[];
  if(kind==="RESIDUAL")raw.schema="disdex-idle-residual-long-state/v1";
  const retired=kind==="V12";
  return {kind,programSha:runtime,raw,service:{
   unit:retired?"disdex-v12-x1-all@*.service":"disdex-"+kind.toLowerCase()+"@"+sha+".service",
   active:!retired,retiredV12:retired,observedAt:now,mainPid:retired?0:1234
  }};
 });
}
test("a fresh HYPE SHADOW peer requires an attested handoff and flat state",()=>{
 const v=sources(),hype=v.find(row=>row.kind==="HYPE_LONG")!;
 Object.assign(hype.raw,{mode:"SHADOW",updatedAt:now,positions:[]});
 assert.throws(()=>v4PeerOwners(v,sha,now,"ATTEST_EACH_PEER"),/HYPE_SHADOW_PEER_INVALID/);
 Object.assign(hype.service!,{hypeShadow:true,unit:`disdex-hype-long@${sha}.service`});
 assert.deepEqual(v4PeerOwners(v,sha,now,"ATTEST_EACH_PEER"),[]);
 for(const change of [{positions:[{}]},{manualReview:"pending"},{pending:{}},{updatedAt:now-120001}]){
  const prior=hype.raw;hype.raw={...prior,...change};
  assert.throws(()=>v4PeerOwners(v,sha,now,"ATTEST_EACH_PEER"),/HYPE_SHADOW_PEER_INVALID/);
  hype.raw=prior;
 }
});
test("HYPE SHADOW service attestation rejects an armed action or a different journal",()=>{
 const path=`/var/lib/disdex/stable4-dd30-monitor/${sha}/hype/runner.json`;
 const env=["DISDEX_HYPE_ZEC_MODE=SHADOW","DISDEX_HYPE_ZEC_LIVE_EXECUTION_ENABLED=false",
  "DISDEX_HYPE_ZEC_PRODUCTION_CONFIG_LIVE_ENABLED=false","DISDEX_HYPE_ZEC_OPERATOR_ARMED=false",
  "DISDEX_HYPE_ZEC_RUNTIME_SHA="+sha,"DISDEX_HYPE_ZEC_STATE_PATH="+path].join("\0");
 validateV4HypeShadowEnvironment(Buffer.from(env),sha,path);
 for(const invalid of [env.replace("ARMED=false","ARMED=true"),env.replace(path,"/tmp/other.json"),env+"\0DISDEX_HYPE_ZEC_MODE=LIVE"])
  assert.throws(()=>validateV4HypeShadowEnvironment(Buffer.from(invalid),sha,path),/V4_HYPE_SHADOW_ENVIRONMENT_INVALID/);
});
test("stale flat peer state is accepted only alongside current release-bound live systemd observation",()=>{
 const v=sources();
 assert.deepEqual(v4PeerOwners(v,sha,now),[]);
 const noService=sources();
 noService[2].service=undefined;
 assert.throws(()=>v4PeerOwners(noService,sha,now),/STALE_PEER_OWNER_SNAPSHOT/);
 const expired=sources();expired[3].service!.observedAt=now-30_000;
 assert.throws(()=>v4PeerOwners(expired,sha,now),/STALE_PEER_OWNER_SNAPSHOT/);
 const dead=sources();dead[3].service!.active=false;
 assert.throws(()=>v4PeerOwners(dead,sha,now),/STALE_PEER_OWNER_SNAPSHOT/);
});
test("dormant flat Residual may outlive six hours only with fresh exact service attestation",()=>{
 const dormant=sources();
 dormant[7].raw.updatedAt=now-8*3600000;
 assert.deepEqual(v4PeerOwners(dormant,sha,now),[]);
 const positioned=sources();
 positioned[7].raw.updatedAt=now-8*3600000;
 positioned[7].raw.position={symbol:"DOGEUSDT",side:"LONG",quantity:1};
 assert.throws(()=>v4PeerOwners(positioned,sha,now),/STALE_PEER_OWNER_SNAPSHOT/);
 const pending=sources();
 pending[7].raw.updatedAt=now-8*3600000;
 pending[7].raw.pending={phase:"planned"};
 assert.throws(()=>v4PeerOwners(pending,sha,now),/STALE_PEER_OWNER_SNAPSHOT/);
 const dead=sources();
 dead[7].raw.updatedAt=now-8*3600000;
 dead[7].service!.active=false;
 assert.throws(()=>v4PeerOwners(dead,sha,now),/STALE_PEER_OWNER_SNAPSHOT/);
});

test("flat peer state may outlive six hours only with exact live service attestation",()=>{
 const dormant=sources();
 for(const source of dormant)source.raw.updatedAt=now-8*3600000;
 dormant[3].raw={schemaVersion:3,strategyId:"DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96",
  runtimeCommitSha:sha,mode:"DISABLED",status:"intentional-stop",updatedAt:now-8*3600000,
  positions:{},pending:null,manualReview:null,ordersAllowed:false,newOrdersAllowed:false};
 dormant[3].service={unit:"disdex-v52-aster-only@"+sha+".service",active:false,retiredV12:false,
  disabled:true,observedAt:now,mainPid:0};
 dormant[6].raw.schema="disdex-idle-priority-state/v2";
 assert.deepEqual(v4PeerOwners(dormant,sha,now,"ATTEST_EACH_PEER"),[]);

 const positioned=sources();
 for(const source of positioned)source.raw.updatedAt=now-8*3600000;
 positioned[1].raw.position={symbol:"PENGUUSDT",side:"SHORT",quantity:1};
 assert.throws(()=>v4PeerOwners(positioned,sha,now,"ATTEST_EACH_PEER"),/STALE_PEER_OWNER_SNAPSHOT/);

 const pending=sources();
 for(const source of pending)source.raw.updatedAt=now-8*3600000;
 pending[2].raw.pending={phase:"planned"};
 assert.throws(()=>v4PeerOwners(pending,sha,now,"ATTEST_EACH_PEER"),/STALE_PEER_OWNER_SNAPSHOT/);

 const dead=sources();
 for(const source of dead)source.raw.updatedAt=now-8*3600000;
 dead[4].service!.active=false;
 assert.throws(()=>v4PeerOwners(dead,sha,now,"ATTEST_EACH_PEER"),/STALE_PEER_OWNER_SNAPSHOT/);
});

test("an explicitly disabled flat V52 peer is attested without inventing a live service",()=>{
 const disabled=sources();
 disabled[3].raw={
  schemaVersion:3,strategyId:"DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96",
  runtimeCommitSha:sha,mode:"DISABLED",status:"intentional-stop",updatedAt:now,
  positions:{},pending:null,manualReview:null,ordersAllowed:false,newOrdersAllowed:false,
 };
 disabled[3].programSha=sha;
 disabled[3].service={
  unit:"disdex-v52-aster-only@"+sha+".service",active:false,retiredV12:false,
  disabled:true,observedAt:now,mainPid:0,
 };
 assert.deepEqual(v4PeerOwners(disabled,sha,now,"ATTEST_EACH_PEER"),[]);
 const exposed=structuredClone(disabled);
 exposed[3].raw.positions={DOGEUSDT:{quantity:1}};
 assert.throws(()=>v4PeerOwners(exposed,sha,now,"ATTEST_EACH_PEER"),/DISABLED_PEER_NOT_FLAT/);
});

test("retired legacy V12 must be flat and cannot conceal pending work",()=>{
 const okay=sources();assert.deepEqual(v4PeerOwners(okay,sha,now),[]);
 const positioned=sources();positioned[0].raw.activePositions=[{symbol:"ADAUSDT",side:"LONG",quantity:3}];
 assert.throws(()=>v4PeerOwners(positioned,sha,now),/RETIRED_V12_NOT_SIGNED_FLAT/);
 const pending=sources();pending[0].raw.pending={phase:"entry"};
 assert.throws(()=>v4PeerOwners(pending,sha,now),/RETIRED_V12_NOT_SIGNED_FLAT/);
 const review=sources();review[5].raw.manualReview="unknown";
 assert.throws(()=>v4PeerOwners(review,sha,now),/PEER_PENDING_OR_MANUAL_REVIEW/);
});
test("Production canary may attest each non-V12 peer at its own exact active release; service-derived SHA is accepted only when state omits its own SHA",()=>{
 const v=sources();
 const peerShas=["c","d","e","f","1","2","3"].map(x=>x.repeat(40));
 for(let i=1;i<v.length;i++){
  const peerSha=peerShas[i-1];
  v[i].programSha=peerSha;
  (v[i].raw as any).runtimeCommitSha=peerSha;
  v[i].service!.unit=v[i].service!.unit.replace(sha,peerSha);
 }
 assert.throws(()=>v4PeerOwners(v,sha,now),/PEER_PROGRAM_LINEAGE_MISMATCH/);
 assert.deepEqual(v4PeerOwners(v,sha,now,"ATTEST_EACH_PEER"),[]);
 const serviceDerived=sources();
 delete (serviceDerived[1].raw as any).runtimeCommitSha;
 delete (serviceDerived[1].raw as any).runtimeSha;
 serviceDerived[1].programSha="c".repeat(40);
 (serviceDerived[1] as any).programShaSource="SYSTEMD";
 serviceDerived[1].service!.unit=serviceDerived[1].service!.unit.replace(sha,"c".repeat(40));
 assert.deepEqual(v4PeerOwners(serviceDerived,sha,now,"ATTEST_EACH_PEER"),[]);
 const contradictory=structuredClone(serviceDerived);
 (contradictory[1].raw as any).runtimeCommitSha="d".repeat(40);
 assert.throws(()=>v4PeerOwners(contradictory,sha,now,"ATTEST_EACH_PEER"),/PEER_PROGRAM_LINEAGE_MISMATCH/);

 const wrongService=sources();
 wrongService[1].programSha="c".repeat(40);
 (wrongService[1].raw as any).runtimeCommitSha="c".repeat(40);
 assert.throws(()=>v4PeerOwners(wrongService,sha,now,"ATTEST_EACH_PEER"),/STALE_PEER_OWNER_SNAPSHOT/);
 const wrongState=sources();
 wrongState[1].programSha="c".repeat(40);
 wrongState[1].service!.unit=wrongState[1].service!.unit.replace(sha,"c".repeat(40));
 assert.throws(()=>v4PeerOwners(wrongState,sha,now,"ATTEST_EACH_PEER"),/PEER_PROGRAM_LINEAGE_MISMATCH/);
});

test("systemd must identify exact release-bound active runner and live PID",()=>{
 const unit="disdex-pengu-dual-ls-v2@"+sha+".service";
 const release="/home/deploy/disdex-trading/releases/"+sha;
 const fields="WorkingDirectory="+release+"\nExecStart={ path="+release+"/runner; argv[]="+release+"/runner --daemon }\n";
 assert.equal(parseV4SystemdShow(
  "Id="+unit+"\nActiveState=active\nSubState=running\nMainPID=1234\n"+fields,unit,now).mainPid,1234);
 assert.throws(()=>parseV4SystemdShow(
  "Id="+unit+"\nActiveState=inactive\nSubState=dead\nMainPID=0\n"+fields,unit,now),/NOT_RUNNING/);
 assert.throws(()=>parseV4SystemdShow(
  "Id="+unit+"\nActiveState=active\nSubState=running\nMainPID=12\n"+fields,unit.replace(sha,oldSha),now),/WRONG_SHA/);
 assert.throws(()=>parseV4SystemdShow(
  "Id="+unit+"\nActiveState=active\nSubState=running\nMainPID=12\n"+
  "WorkingDirectory=/home/deploy/disdex-trading/releases/"+oldSha+
  "\nExecStart={ path=/home/deploy/disdex-trading/releases/"+oldSha+"/runner }\n",
  unit,now),/EXECUTABLE_RELEASE_SHA_MISMATCH/);

});

test("both approved LIVE modes attest each independently active peer SHA and reject false unified identity",()=>{
 assert.equal(liveV4PeerLineageMode("CERTIFIED"),"ATTEST_EACH_PEER");
 assert.equal(liveV4PeerLineageMode("CANARY"),"ATTEST_EACH_PEER");
 assert.throws(()=>liveV4PeerLineageMode("UNVERIFIED" as any),/MODE_UNRECOGNIZED/);
 const v=sources();
 v[1].programSha="c".repeat(40);
 (v[1].raw as any).runtimeCommitSha="c".repeat(40);
 v[1].service!.unit=v[1].service!.unit.replace(sha,"c".repeat(40));
 assert.deepEqual(v4PeerOwners(v,sha,now,liveV4PeerLineageMode("CERTIFIED")),[]);
 v[1].service!.active=false;
 assert.throws(()=>v4PeerOwners(v,sha,now,liveV4PeerLineageMode("CERTIFIED")),/STALE_PEER_OWNER_SNAPSHOT/);
});
