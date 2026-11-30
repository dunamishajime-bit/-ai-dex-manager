import {test} from "node:test";
import assert from "node:assert/strict";
import {Qaon7Observer,qaon7Features,qaon7Predict,qaon7ClosedM5Exit,qaon7DeadlineOpen,QAON7_H as H,QAON7_M5 as M,type QaonBar} from "../lib/disdex-q102-qaon7-observation";
const T=Date.UTC(2026,0,1,1);
const bar=(ts:number,o=100,h=102,l=98,c=100):QaonBar=>({ts,open:o,high:h,low:l,close:c,volume:10});
test("H1 feature uses exactly completed causal windows and BTC close only",()=>{
 const a=new Map<number,QaonBar>(),b=new Map<number,{ts:number;close:number}>();
 for(let i=1;i<=170;i++){const t=T-i*H;a.set(t,bar(t));b.set(t,{ts:t,close:100});}
 const f=qaon7Features(a,b,T);assert(f);assert.equal(f.f.length,12);
 a.set(T,bar(T,100,1000000,1,500000));b.set(T,{ts:T,close:1});
 assert.deepEqual(qaon7Features(a,b,T),f);
 a.delete(T-24*H);assert.equal(qaon7Features(a,b,T),null);
});
test("KNN excludes labels before 24h maturity and enforces 40 samples",()=>{
 const f={entryTs:T,f:Array(12).fill(0)};
 const labels=Array.from({length:39},(_,i)=>({entryTs:T-(25+i*6)*H,exitTs:T-(1+i*6)*H,f:Array(12).fill(i+1),raw:.02}));
 const future={entryTs:T-23*H,exitTs:T+H,f:Array(12).fill(0),raw:-100};
 assert.equal(qaon7Predict(f,[...labels,future]),null);
 const mature={entryTs:T-24*H,exitTs:T,f:Array(12).fill(0),raw:.02};
 const p=qaon7Predict(f,[...labels,mature,future]);assert(p);assert.equal(p.trainingCount,40);assert.equal(p.side,"LONG");
 assert.deepEqual(p,qaon7Predict(f,[...labels,mature]));
});
test("observer blocks non-sequential clocks and unfinished AVAX or BTC bars",()=>{
 const o=new Qaon7Observer(T);
 assert.throws(()=>o.observe({now:T+H}),/CLOCK_SEQUENCE/);
 assert.throws(()=>o.observe({now:T,avaxClosed:bar(T)}),/INVALID_CLOSED_BAR/);
 assert.throws(()=>o.observe({now:T,btcClosed:{ts:T,close:100}}),/INVALID_BTC_CLOSE/);
 assert.equal(o.observe({now:T}).orderAuthority,false);
 assert.throws(()=>o.observe({now:T}),/CLOCK_SEQUENCE/);
});
test("STOP before TP on dual-touch M5 and gap-open adverse execution",()=>{
 const p={entryTs:T,entryPrice:100,side:"LONG" as const};
 assert.deepEqual(qaon7ClosedM5Exit(p,bar(T,90,104,89,99),T,T+M),{exitTs:T+M,exitPrice:90,reason:"STOP5",modelOnly:true});
 const short={...p,side:"SHORT" as const};
 assert.deepEqual(qaon7ClosedM5Exit(short,bar(T,110,111,95,100),T,T+M),{exitTs:T+M,exitPrice:110,reason:"STOP5",modelOnly:true});
});
test("TP gap price and deadline boundary, never use incomplete M5",()=>{
 const p={entryTs:T,entryPrice:100,side:"LONG" as const};
 assert.deepEqual(qaon7ClosedM5Exit(p,bar(T,104,105,103,104),T,T+M),{exitTs:T+M,exitPrice:104,reason:"TP3",modelOnly:true});
 assert.throws(()=>qaon7ClosedM5Exit(p,bar(T),T,T),/M5_EVIDENCE_INVALID/);
 assert.throws(()=>qaon7ClosedM5Exit(p,bar(T+M),T,T+2*M),/M5_EVIDENCE_INVALID/);
 assert.throws(()=>qaon7DeadlineOpen(p,{ts:T+24*H,open:101},T+24*H-1),/DEADLINE_OPEN_UNAVAILABLE/);
 assert.equal(qaon7DeadlineOpen(p,{ts:T+24*H,open:101},T+24*H).exitPrice,101);
});

