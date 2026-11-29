/** Reconcile only the verified D126 source delta; do not relabel pre-D126 evidence. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {evaluateQ102HighVolD126} from "../../lib/disdex-quality102-highvol-d126";
import {buildQuality102CausalV4Signal as originalSignal} from "../../lib/disdex-quality102-causal-v4-signal";
import {buildQuality102CausalV4Signal as cachedSignal} from "./stable4-q102-offline-cache-generated/v4";
import type {Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
const H=3600000,N=225*24,PIN="41a7674285f6db85714d7030beac9c7c458655ff",PRE="e8a78bfc5d3d62ff16636c91c29a186473125dd6^",p="lib/disdex-quality102-causal-v4-signal.ts";
const [root,out]=process.argv.slice(2);assert.ok(root&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
function canonical(f:string,rev=PIN){const raw=execFileSync("git",["show",rev+":"+f]);if(rev===PIN)assert.equal(readFileSync(f,"utf8").replace(/\r\n/g,"\n"),raw.toString().replace(/\r\n/g,"\n"),f);return raw;}
const oldPath="docs/research/STABLE4_Q102_FULL_UNIVERSE_ALL_READY_CLOCK_SCREEN_20261128.json",raw=canonical(oldPath),ledger=JSON.parse(raw.toString());
assert.equal(sha(raw),"8bcaa800393b4cd920c3524f0ba242bc482c54fa05564ed4c8b53276a49864f0");
const before=canonical(p,PRE),after=canonical(p),oldHash=sha(before),newHash=sha(after);
assert.equal(oldHash,ledger.sourcePins[p]);
assert.equal(newHash,"5fdc2d6bda0ddaf880be60c6a331bb0c4e6aa418529431582980b4d410e22f2a");
const sourcePins:Record<string,string>={};
for(const [f,d] of Object.entries(ledger.sourcePins)){const b=canonical(f);if(f!==p)assert.equal(sha(b),d,f);sourcePins[f]=sha(b);}
sourcePins["lib/disdex-quality102-highvol-d126.ts"]=sha(canonical("lib/disdex-quality102-highvol-d126.ts"));
for(const f of ["scripts/research/stable4-q102-offline-cache-generated/v4.ts","scripts/research/stable4-q102-offline-cache-generated/v1.ts"])sourcePins[f]=sha(canonical(f));
const tapes=new Map<string,Map<number,Quality102Candle|null>>();
for(const s of ledger.symbols){
 const map=new Map<number,Quality102Candle|null>();tapes.set(s,map);
 for(const f of ledger.files.filter((x:any)=>x.symbol===s)){
  const b=readFileSync(join(root,f.folder,f.file));assert.equal(sha(b),f.sha256);
  for(const l of gunzipSync(b).toString().split(/\r?\n/).filter(Boolean)){
   const [timestampMs,open,high,low,close,baseVolume,ct,quoteVolume]=JSON.parse(l).slice(0,8).map(Number);
   const ok=Number.isSafeInteger(timestampMs)&&timestampMs%H===0&&ct===timestampMs+H-1&&[open,high,low,close,baseVolume,quoteVolume].every(Number.isFinite)&&low>0&&low<=Math.min(open,close)&&high>=Math.max(open,close)&&baseVolume>=0&&quoteVolume>=0;
   map.set(timestampMs,map.has(timestampMs)||!ok?null:{timestampMs,open,high,low,close,baseVolume,quoteVolume});
  }
 }
}
const changes:any[]=[],parity:any[]=[];
for(const o of ledger.observations){
 const s=o.signal,t=o.decisionTs;
 if(s.family!=="HIGH_VOL"||s.side!==-1)continue;
 const candlesBySymbol=Object.fromEntries(ledger.symbols.map((sym:string)=>{
  const a=Array.from({length:N},(_,i)=>tapes.get(sym)!.get(t-(N-i)*H));assert.ok(a.every(Boolean),sym+":"+t);return [sym,a as Quality102Candle[]];
 }));
 const entryOpenBySymbol=Object.fromEntries(ledger.symbols.map((sym:string)=>{const b=tapes.get(sym)!.get(t);assert.ok(b);return [sym,{timestampMs:t,open:b.open}];}));
 const d=evaluateQ102HighVolD126(candlesBySymbol[s.symbol],t);
 const expected=d.status==="DATA_INVALID"?{strategyId:s.strategyId,referenceTs:t,side:0,requestedGross:0,reason:"QUALITY102_HIGH_VOL_D126_DATA_INVALID",dataCutoffTs:t-H,brkEnabled:true}:d.status==="LONG_OVERRIDE"?{...s,side:1,reason:"QUALITY102_HIGH_VOL_D126_CONFIRMED_LONG"}:s;
 const input={decisionTs:t,history:{candlesBySymbol,entryOpenBySymbol},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}},opt={highVolSymbols:ledger.highVol};
 const a=originalSignal(input,opt),b=cachedSignal(input,opt);
 assert.deepEqual(a,b,"CACHE_ORIGINAL_DIVERGENCE");assert.deepEqual(a,expected,"DELTA_REPLAY_DIVERGENCE");
 changes.push({decisionTs:t,symbol:s.symbol,oldSignal:s,newSignal:a,d126:d});parity.push({decisionTs:t,originalEqualsCache:true});o.signal=a;o.verification="RERUN_CURRENT_NATIVE_D126_AND_CACHE_PARITY";
 console.log("D126",new Date(t).toISOString(),s.symbol,d.status,a.side);
}
assert.equal(changes.length,7);
const result={...ledger,schema:"gpt01-q102-d126-reconciled-screen/v1",status:"PARTIAL_ANNUAL_READY_SCREEN_D126_RECONCILED",sourceCommit:PIN,sourcePins,preD126SourceSha256:oldHash,adoptedD126SourceSha256:newHash,previousScreenSha256:sha(raw),changes,parity,orderAuthority:false,fullQ102AnnualReplay:false};
writeFileSync(join(out,"T05-d126-reconciled-screen.json"),JSON.stringify(result,null,2)+"\n",{flag:"wx"});
console.log("D126_DONE",changes.length,changes.filter(x=>x.oldSignal.side!==x.newSignal.side).length);

