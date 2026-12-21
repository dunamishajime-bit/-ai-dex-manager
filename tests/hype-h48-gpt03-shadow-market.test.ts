import { strict as assert } from "node:assert";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import type {AsterKline,AsterV3Client} from "../lib/aster-v3-client";
import {needsH48CurrentOpen,observeH48ShadowMarket,readH48NativeMarket,replayMissedH48ResearchGrids} from "../lib/hype-h48-shadow-market";
import {createH48ResearchSequence} from "../lib/hype-h48-research-sequence";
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

test("H48 shadow rejects malformed clock and non-numeric wire prices without changing research thresholds",()=>{
  const r=golden.rows[0],e=r.entryTs;
  const hype=bars(e,r.hypeCloses,r.entryOpen,1),btc=bars(e,r.btcCloses,r.btcCloses[24],1);
  const input={hype,btc,now:e+1000,lastEvaluatedEntryTs:null};
  for(const now of [NaN,Infinity,0,e+0.5])
    assert.throws(()=>observeH48ShadowMarket({...input,now}),/H1_CLOCK_INVALID/);
  for(const [index,value] of [[0,String(hype[0][0])],[6,String(hype[0][6])],[1,true],[4,true],[1,"0x10"],[4," 1 "],[4,null]] as const){
    const malformed=hype.map(x=>[...x]) as unknown as AsterKline[];
    (malformed[0] as unknown[])[index]=value;
    assert.throws(()=>observeH48ShadowMarket({...input,hype:malformed}),/H1_BAR_INVALID/);
  }
});
test("H48 shadow uses only the exact due-hour open within its existing observation window",()=>{
  const r=golden.rows[0],e=r.entryTs;
  const hype=bars(e,r.hypeCloses,r.entryOpen,99999),btc=bars(e,r.btcCloses,r.btcCloses[24],1);
  for(const offset of [0,119999]){
    const x=observeH48ShadowMarket({hype,btc,now:e+offset,lastEvaluatedEntryTs:e,dueTs:e});
    assert.equal(x.entry,undefined);
    assert.deepEqual(x.exitBoundary,{openTs:e,open:r.entryOpen,observedAt:e+offset});
  }
  assert.equal(observeH48ShadowMarket({hype,btc,now:e+120000,lastEvaluatedEntryTs:e,dueTs:e}).exitBoundary,undefined);
  assert.equal(observeH48ShadowMarket({hype:hype.slice(0,-1),btc:btc.slice(0,-1),now:e+1000,lastEvaluatedEntryTs:null,dueTs:e}).exitBoundary,undefined);
  const missingBtc=observeH48ShadowMarket({hype,now:e+1000,lastEvaluatedEntryTs:null,dueTs:e});
  assert.equal(missingBtc.entry,undefined);
  assert.equal(missingBtc.exitBoundary?.open,r.entryOpen);
});

test("H48 native live reads share only complete history while keeping the exact exit open direct",async()=>{
  const row=golden.rows[0],e=row.entryTs,now=e+1000;
  const hype=bars(e,row.hypeCloses,row.entryOpen,99999);
  const btc=bars(e,row.btcCloses,row.btcCloses[24],1).slice(0,-1);
  const calls: Parameters<AsterV3Client["getKlines"]>[]=[];
  const client:Pick<AsterV3Client,"getKlines">={getKlines:async(...args)=>{
    calls.push(args);
    return args[0]==="BTCUSDT"?btc:args[2]===1?hype.slice(-1):hype.slice(0,-1);
  }};
  const range={startTime:e-119*H,endTime:e-1};
  const data=await readH48NativeMarket(client,now,range);
  assert.deepEqual(calls,[
    ["HYPEUSDT","1h",120,range],["BTCUSDT","1h",120,range],["HYPEUSDT","1h",1,{startTime:e}],
  ]);
  assert.equal(data.hype.status,"fulfilled");
  assert.equal(data.btc.status,"fulfilled");
  if(data.hype.status==="fulfilled"&&data.btc.status==="fulfilled"){
    const observed=observeH48ShadowMarket({hype:data.hype.value,btc:data.btc.value,now,lastEvaluatedEntryTs:null,dueTs:e});
    assert.equal(observed.entry?.open,row.entryOpen);
    assert.equal(observed.exitBoundary?.open,row.entryOpen);
    assert.equal(observed.hypeClosed?.at(-1)?.openTs,e-H);
  }
});

test("H48 history failure blocks entry but an independent exact current open can still protect the exit",async()=>{
  const row=golden.rows[0],e=row.entryTs,now=e+1000;
  const opened=bars(e,row.hypeCloses,row.entryOpen,99999).slice(-1);
  const client:Pick<AsterV3Client,"getKlines">={getKlines:async(_symbol,_interval,limit)=>{
    if(limit===1)return opened;
    throw Error("market history unavailable");
  }};
  const data=await readH48NativeMarket(client,now,{startTime:e-119*H,endTime:e-1});
  assert.equal(data.btc.status,"rejected");
  assert.equal(data.hype.status,"fulfilled");
  if(data.hype.status==="fulfilled"){
    const observed=observeH48ShadowMarket({hype:data.hype.value,now,lastEvaluatedEntryTs:null,dueTs:e});
    assert.equal(observed.entry,undefined);
    assert.equal(observed.exitBoundary?.open,row.entryOpen);
  }
});

test("flat H48 drops only off-grid open queries and keeps both closed histories",async()=>{
  const row=golden.rows[0],grid=row.entryTs,now=grid+H+1000;
  const closed=bars(grid,row.hypeCloses,row.entryOpen,1);
  const range={startTime:grid-118*H,endTime:grid+H-1};
  const calls: Parameters<AsterV3Client["getKlines"]>[]=[];
  const client:Pick<AsterV3Client,"getKlines">={getKlines:async(...args)=>{
    calls.push(args);
    if(args[2]===1)throw Error("unexpected off-grid open query");
    return closed;
  }};
  const data=await readH48NativeMarket(client,now,range,needsH48CurrentOpen(now,"FLAT"));
  assert.deepEqual(calls,[["HYPEUSDT","1h",120,range],["BTCUSDT","1h",120,range]]);
  assert.deepEqual(data,{hype:{status:"fulfilled",value:closed},btc:{status:"fulfilled",value:closed}});
  assert.equal(observeH48ShadowMarket({hype:closed,btc:closed,now,lastEvaluatedEntryTs:grid}).entry,undefined);
  assert.equal(needsH48CurrentOpen(grid-1,"FLAT"),false);
  assert.equal(needsH48CurrentOpen(grid,"FLAT"),true,"a new grid boundary restores the exact open read");
  assert.equal(needsH48CurrentOpen(grid+120000,"FLAT"),true,"research catch-up still obtains the grid open");
  for(const mode of ["OPEN","ENTRY_PENDING","EXIT_PENDING","MANUAL_REVIEW"])
    assert.equal(needsH48CurrentOpen(now,mode),true,"non-flat lifecycle keeps its original reads");
});

test("restart catch-up preserves the BASE occupancy while suppressing retrospective entries",()=>{
  const row=golden.rows[0],e=row.entryTs;
  const state={...createH48ResearchSequence(SHA),lastEvaluatedEntryTs:e-6*H};
  const hype=bars(e,row.hypeCloses,row.entryOpen,1);
  const btc=bars(e,row.btcCloses,row.btcCloses[24],1);
  assert.deepEqual(replayMissedH48ResearchGrids({state,hype,btc,now:e+1000}),[]);
  const [missed]=replayMissedH48ResearchGrids({state,hype,btc,now:e+120000});
  assert.equal(missed.state.lastEvaluatedEntryTs,e);
  assert.equal(missed.state.nextBaseEligibleTs,e+48*H);
  assert.equal(missed.decision.status,"RESEARCH_CANDIDATE_POSITION_HELD");
  assert.throws(()=>replayMissedH48ResearchGrids({state,hype:hype.slice(0,-1),btc,now:e+120000}),
    /MISSED_GRID_MARKET_OPEN_MISSING/);
});
