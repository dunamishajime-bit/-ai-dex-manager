import React from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {strict as assert} from "node:assert";
import {test} from "node:test";
import {H48NativeShadowPanel,h48NativeShadowView} from "../components/features/H48NativeShadowPanel";
import {loadH48NativeShadowObservability} from "../lib/server/hype-h48-shadow-observability";
import {makeH48ShadowWireTick,makeH48ShadowHoldTick} from "../lib/hype-h48-shadow-display";
const sha="a481825608db856a345c8b9d01020aa356fda575",now=Date.UTC(2026,11,4,0);
const tick=makeH48ShadowWireTick({sourceSha:sha,asOf:now-1000,formalCycle:"DD_STATE_REQUIRED",
  outcome:{status:"EXIT_NOT_DUE",reason:"H48_POSITION_MONITORED",ordersSent:0,stop8Verified:true},
  projection:{status:"OBSERVE",reason:"H48_SIGNED_STOP8_READBACK",stop8Verified:true,position:undefined,exit:undefined}});
const load=(...rows:unknown[])=>loadH48NativeShadowObservability({expectedSha:sha,maxAgeMs:2000,
  readCompleteOrderedLog:async()=>rows.map(x=>JSON.stringify(x))},()=>now);
const html=(observation:unknown,available=true)=>renderToStaticMarkup(React.createElement(H48NativeShadowPanel,{observation,available}));
test("HP Native panel displays actual server receiver report without claiming live permission",async()=>{
  const obs=await load(tick),v=h48NativeShadowView(obs,true);
  assert.equal(v.observing,true);assert.equal(v.protection,"受信時点の確認報告");
  const out=html(obs);
  for(const label of ["H48 Native SHADOW","観測報告","受信時点の確認報告","注文権限","なし","正式数量","正式累積DD","未確認"])
    assert.ok(out.includes(label),label);
});
test("HP Native panel does not preserve a successful STOP8 report after request failure",async()=>{
  const obs=await load(tick);
  const out=html(obs,false);
  assert.ok(out.includes("HOLD / 未確認"));assert.ok(!out.includes("受信時点の確認報告"));
});
test("HP Native panel treats missing legacy field or unconfigured source as HOLD",async()=>{
  for(const obs of [undefined,await loadH48NativeShadowObservability(undefined,()=>now)]){
    const out=html(obs);
    assert.ok(out.includes("HOLD / 未確認"));assert.ok(!out.includes("受信時点の確認報告"));
  }
});
test("HP Native panel consumes later HOLD instead of earlier successful report",async()=>{
  const obs=await load(tick,makeH48ShadowHoldTick(sha,now-500,"READ_FAILED"));
  assert.equal(h48NativeShadowView(obs,true).observing,false);
  assert.ok(!html(obs).includes("受信時点の確認報告"));
});
test("HP Native panel rejects contradictory permissions and invalid report time",async()=>{
  const obs=await load(tick);
  for(const bad of [{...obs,orderAuthority:true},{...obs,formalDdVerified:true},{...obs,formalSizingVerified:true},
    {...obs,tradingMutation:1},{...obs,transport:"NOT_CONFIGURED"},{...obs,asOf:null},
    {...obs,asOf:9e15},{...obs,protection:"INVALID"},{...obs,source:"LEGACY"}]){
    assert.equal(h48NativeShadowView(bad,true).observing,false);
    assert.ok(!html(bad).includes("受信時点の確認報告"));
  }
});