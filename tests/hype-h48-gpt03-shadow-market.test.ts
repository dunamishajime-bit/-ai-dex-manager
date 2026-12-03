import { strict as assert } from "node:assert";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import type {AsterKline} from "../lib/aster-v3-client";
import {observeH48ShadowMarket} from "../lib/hype-h48-shadow-market";
import {evaluateH48R4WsigEntry,H48_RESEARCH_HOUR_MS as H} from "../lib/hype-h48-research-entry";
const SHA="2f18e00f540c49173ab9330e1c69a6e7b32fe1f1";
const golden=JSON.parse(readFileSync(new URL("./fixtures/hype-h48-r4-wsig-h1-golden-20261114.json",import.meta.url),"utf8")) as {rows:{entryTs:number;entryOpen:number;hypeCloses:number[];btcCloses:number[]}[]};
function bars(e:number,closes:number[],open:number,currentClose:number):AsterKline[]{
  const row=(ts:number,o:number,c:number):AsterKline=>[ts,String(o),String(o),String(o),String(c),"0",ts+H-1,"0",0,"0","0","0"];
  return [...closes.map((c,i)=>row(e-(25-i)*H,c,c)),row(e,open,currentClose)];
}
test("ASTER H1 adapter reproduces 29 historical candidates without current H1 close",()=>{
  for(const r of golden.rows){
    const e=r.entryTs,now=e+1000;
    const hype=bars(e,r.hypeCloses,r.entryOpen,1),btc=bars(e,r.btcCloses,r.btcCloses[24],999999);
    const x=observeH48ShadowMarket({hype,btc,now,lastEvaluatedEntryTs:null});
    assert.equal(x.hypeClosed?.length,25);
    assert.equal(x.btcClosed?.length,25);
    assert.equal(x.hypeClosed?.at(-1)?.openTs,e-H);
    assert.equal(x.entry?.open,r.entryOpen);
    const candidate=evaluateH48R4WsigEntry({runtimeSha:SHA,now,entry:x.entry!,hypeClosed:x.hypeClosed!,btcClosed:x.btcClosed!,existingHypePosition:false});
    assert.equal(candidate.status,"CANDIDATE");
    assert.equal(observeH48ShadowMarket({hype,btc,now,lastEvaluatedEntryTs:e}).entry,undefined);
    assert.equal(observeH48ShadowMarket({hype,btc,now:e+120000,lastEvaluatedEntryTs:null}).entry,undefined);
    const bad=hype.slice();bad[0]=[...bad[0]] as AsterKline;bad[0][6]+=1;
    assert.throws(()=>observeH48ShadowMarket({hype:bad,btc,now,lastEvaluatedEntryTs:null}),/H1_BAR_INVALID/);
    assert.throws(()=>observeH48ShadowMarket({hype:hype.filter((_,i)=>i!==12),btc,now,lastEvaluatedEntryTs:null}),/H1_DATA_GAP/);
  }
});
