import { strict as assert } from "node:assert";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { evaluateH48R4WsigEntry, H48_RESEARCH_HOUR_MS as H } from "../lib/hype-h48-research-entry";
import { evaluateHypeH48TimeOnlyExit } from "../lib/hype-stable4-time-only-contract";
const SHA="2f18e00f540c49173ab9330e1c69a6e7b32fe1f1";
type Row={split:string;entryTs:number;entryOpen:number;hypeCloses:number[];btcCloses:number[];expected:{h12:number;h24:number;rel24:number};exitOpen:number;expectedRaw:number};
const fixture=JSON.parse(readFileSync(new URL("./fixtures/hype-h48-r4-wsig-h1-golden-20261114.json",import.meta.url),"utf8")) as {schema:string;rows:Row[]};
test("frozen H48 R4 WSIG research: 27 TARGET + 2 FORWARD historical H1 golden candidates",()=>{
  assert.equal(fixture.schema,"disdex-h48r4-wsig-h1-golden/v1");
  assert.equal(fixture.rows.filter(r=>r.split==="TARGET").length,27);
  assert.equal(fixture.rows.filter(r=>r.split==="FORWARD").length,2);
  for(const r of fixture.rows){
    const e=r.entryTs;
    const bars=(closes:number[])=>closes.map((close,i)=>({openTs:e-(25-i)*H,close}));
    const s=evaluateH48R4WsigEntry({runtimeSha:SHA,now:e+1000,entry:{openTs:e,open:r.entryOpen,observedAt:e+500},hypeClosed:bars(r.hypeCloses),btcClosed:bars(r.btcCloses),existingHypePosition:false});
    assert.equal(s.status,"CANDIDATE",String(e));
    if(s.status!=="CANDIDATE")throw Error("candidate missing");
    assert.ok(Math.abs(s.hype12-r.expected.h12)<1e-12);
    assert.ok(Math.abs(s.hype24-r.expected.h24)<1e-12);
    assert.ok(Math.abs(s.relative24-r.expected.rel24)<1e-12);
    assert.equal(s.logicalExitTs,e+48*H);
    const exit=evaluateHypeH48TimeOnlyExit(s.contract,e+48*H+1000,{openTs:e+48*H,open:r.exitOpen,observedAt:e+48*H+500});
    assert.equal(exit.due,true);
    if(!exit.due)throw Error("exit missing");
    assert.ok(Math.abs(exit.referenceOpen/s.entryReferenceOpen-1-r.expectedRaw)<1e-12);
  }
});
