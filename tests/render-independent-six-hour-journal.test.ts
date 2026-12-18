import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { emptyRenderShadow, advanceRenderShadow, loadRenderShadow, readRenderShadowForObservation, saveRenderShadow } from "../lib/render-independent-six-hour-journal";
import { RENDER_H1_MS as H, RENDER_M5_MS as M, RENDER_INDEPENDENT_ROUTE } from "../lib/render-highwr-and-legacy-stop";

const sha = "a".repeat(40);
const at = Date.UTC(2026,9,25,0,0,0);
function samples(){
 const renderM5=[],btcM5=[];
 for(let i=-864;i<0;i++){
  const ts=at+i*M,last=i>=-12,j=i+12,n=i+576;
  const open=last?100.3-j*.06:102-n*.003;
  const close=last?open-.06:open-.003;
  renderM5.push({ts,open,high:open+(last&&i===-12?.6:.015),low:close-.01,close,baseVolume:10,takerBuyBaseVolume:4.4});
  const bo=last?100+j*.026:100,bc=last?bo+.026:100;
  btcM5.push({ts,open:bo,high:bc+.01,low:bo-.01,close:bc});
 }
 return {renderM5,btcM5};
}
test("shadow entry exists only after complete causal H1, even without real account entry",()=>{
 const x=advanceRenderShadow({state:emptyRenderShadow(sha),asOfDecisionTs:at,...samples(),
   incumbentAt:()=>undefined,sameSymbolPositionOrPending:true,cooldownUntil:at+H});
 assert.equal(x.state.lastDecisionTs,at);
 assert.equal(x.decision.rawAccepted,true);
 assert.equal(x.state.pendingSignalTs.length,1);
 assert.equal(x.state.settled.length,0);
 assert.equal(x.decision.priority.accepted,false);
 assert.equal(x.decision.priority.incumbentPreserved,true);
});
test("repeated H1 does not duplicate an independent hypothetical signal",()=>{
 const args={...samples(),incumbentAt:()=>undefined,sameSymbolPositionOrPending:false,cooldownUntil:0};
 const one=advanceRenderShadow({state:emptyRenderShadow(sha),asOfDecisionTs:at,...args});
 const two=advanceRenderShadow({state:one.state,asOfDecisionTs:at,...args});
 assert.deepEqual(two.state.pendingSignalTs,[at]);
 assert.equal(two.state.settled.length,0);
});
test("ledger is SHA bound and survives atomic save/reload; tamper fails closed",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"render-hw-journal-"));
 const file=join(dir,"journal.json");
 try{
  const state=advanceRenderShadow({state:emptyRenderShadow(sha),asOfDecisionTs:at,...samples(),
   incumbentAt:()=>undefined,sameSymbolPositionOrPending:false,cooldownUntil:0}).state;
  await saveRenderShadow(file,state);
  assert.deepEqual(await loadRenderShadow(file,sha),state);
  await assert.rejects(loadRenderShadow(file,"b".repeat(40)),/MISMATCH/);
 }finally{await rm(dir,{recursive:true,force:true});}
});
test("missing settled M5 source cannot settle an old signal",()=>{
 const s=emptyRenderShadow(sha);
 s.lastDecisionTs=at-H;
 s.pendingSignalTs=[at-100*H];
 assert.throws(()=>advanceRenderShadow({state:s,asOfDecisionTs:at,...samples(),
  incumbentAt:()=>undefined,sameSymbolPositionOrPending:false,cooldownUntil:0}),/RENDER_SHADOW_ENTRY_M5_MISSING|RENDER_SHADOW_M5_GAP/);
});


test("only monitoring can start a new SHA-scoped RENDER ledger while preserving the old ledger",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"render-shadow-scope-"));
 const file=join(dir,"journal.json");
 const nextSha="b".repeat(40);
 try{
  const old=emptyRenderShadow(sha);
  await saveRenderShadow(file,old);
  const current=await readRenderShadowForObservation(file,nextSha,false);
  assert.notEqual(current.path,file);
  assert.equal(current.state.runtimeSha,nextSha);
  const state=advanceRenderShadow({state:current.state,asOfDecisionTs:at,...samples(),
   incumbentAt:()=>undefined,sameSymbolPositionOrPending:false,cooldownUntil:0}).state;
  await saveRenderShadow(current.path,state);
  assert.deepEqual(await loadRenderShadow(file,sha),old);
  assert.deepEqual((await readRenderShadowForObservation(file,nextSha,false)).state,state);
  await assert.rejects(readRenderShadowForObservation(file,nextSha,true),/RENDER_SHADOW_SHA_OR_SCHEMA_MISMATCH/);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test("an observation gap resumes without inventing missed decisions or settling old signals",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"render-shadow-gap-"));
 try{
  const file=join(dir,"journal.json");
  const last=at-90*H;
  const settled={route:RENDER_INDEPENDENT_ROUTE,signalTs:last-8*H,exitTs:last-2*H,settledAt:last-2*H+M,
   entryPrice:100,exitPrice:100,result:"TIME" as const,net30Pct:-.3};
  const old={...emptyRenderShadow(sha),lastDecisionTs:last,pendingSignalTs:[last],settled:[settled]};
  await saveRenderShadow(file,old);
  const args={asOfDecisionTs:at,...samples(),incumbentAt:()=>undefined,sameSymbolPositionOrPending:false,cooldownUntil:0};
  assert.throws(()=>advanceRenderShadow({state:old,...args}),/RENDER_SHADOW_BACKFILL_GAP_OPERATOR_REVIEW/);
  assert.throws(()=>advanceRenderShadow({state:old,...args,btcM5:[],observationOnly:true}),/M5/);
  assert.deepEqual(await loadRenderShadow(file,sha),old);
  const resumed=advanceRenderShadow({state:old,...args,observationOnly:true});
  assert.equal(resumed.decision.rawAccepted,true);
  assert.deepEqual(resumed.state.pendingSignalTs,[at]);
  assert.deepEqual(resumed.state.settled,[settled]);
  assert.deepEqual(resumed.state.observationGaps,[{lastObservedTs:last,resumedAtTs:at,unresolvedSignalTs:[last]}]);
  await saveRenderShadow(file,resumed.state);
  const restored=await loadRenderShadow(file,sha);
  assert.deepEqual(advanceRenderShadow({state:restored,...args,observationOnly:true}).state,restored);
  assert.throws(()=>advanceRenderShadow({state:restored,...args}),/RENDER_SHADOW_DIAGNOSTIC_GAP_NOT_LIVE_EVIDENCE/);
  const againAt=at+96*H;
  const again=advanceRenderShadow({state:restored,...args,asOfDecisionTs:againAt,
    renderM5:args.renderM5.map(bar=>({...bar,ts:bar.ts+96*H})),
    btcM5:args.btcM5.map(bar=>({...bar,ts:bar.ts+96*H})),observationOnly:true});
  assert.deepEqual(again.state.observationGaps,[...restored.observationGaps!,
   {lastObservedTs:at,resumedAtTs:againAt,unresolvedSignalTs:[at]}]);
  assert.deepEqual(again.state.pendingSignalTs,[againAt]);
 }finally{await rm(dir,{recursive:true,force:true});}
});
