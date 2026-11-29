/** Reconcile only the verified D126 source delta; do not relabel pre-D126 evidence. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {evaluateQ102HighVolD126} from "../../lib/disdex-quality102-highvol-d126";
import {buildQuality102CausalV4Signal as originalSignal} from "../../lib/disdex-quality102-causal-v4-signal";
import {buildQuality102CausalV4Signal as cachedSignal} from "./gpt01-q102-rolling-cache/v4";
import {buildQuality102CausalV4Signal as priorCache} from "./stable4-q102-offline-cache-generated/v4";
import type {Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
const H=3600000,N=225*24,PIN="41a7674285f6db85714d7030beac9c7c458655ff",PRE="e8a78bfc5d3d62ff16636c91c29a186473125dd6^",p="lib/disdex-quality102-causal-v4-signal.ts";
const [root,out]=process.argv.slice(2);assert.ok(root&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
function canonical(f:string,rev=PIN){const raw=execFileSync("git",["show",rev+":"+f]);if(rev===PIN)assert.equal(readFileSync(f,"utf8").replace(/\r\n/g,"\n"),raw.toString().replace(/\r\n/g,"\n"),f);return raw;}
const oldPath="docs/research/stable4-dd30-gpt01/q102/T05-d126-reconciled-screen.json",raw=readFileSync(oldPath),ledger=JSON.parse(raw.toString());
assert.equal(ledger.sourceCommit,PIN);
assert.equal(ledger.observations.length,96);
const sourcePins:Record<string,string>={};
for(const [f,d] of Object.entries(ledger.sourcePins)){const b=canonical(f);assert.equal(sha(b),d,f);sourcePins[f]=sha(b);}
for(const f of ["scripts/research/gpt01-q102-rolling-cache/v1.ts","scripts/research/gpt01-q102-rolling-cache/v4.ts"]){sourcePins[f]=sha(readFileSync(f));}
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
const parity:any[]=[];
for(const o of ledger.observations){
 const s=o.signal,t=o.decisionTs;
 const candlesBySymbol=Object.fromEntries(ledger.symbols.map((sym:string)=>{
  const a=Array.from({length:N},(_,i)=>tapes.get(sym)!.get(t-(N-i)*H));assert.ok(a.every(Boolean),sym+":"+t);return [sym,a as Quality102Candle[]];
 }));
 const entryOpenBySymbol=Object.fromEntries(ledger.symbols.map((sym:string)=>{const b=tapes.get(sym)!.get(t);assert.ok(b);return [sym,{timestampMs:t,open:b.open}];}));
 const input={decisionTs:t,history:{candlesBySymbol,entryOpenBySymbol},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}},opt={highVolSymbols:ledger.highVol};
 const a=originalSignal(input,opt),b=cachedSignal(input,opt),c=priorCache(input,opt);
 assert.deepEqual(a,b,"CANONICAL_CACHE_ORIGINAL_DIVERGENCE");assert.deepEqual(a,c,"OLD_CACHE_ORIGINAL_DIVERGENCE");
 assert.deepEqual(a,s,"ARCHIVED_NATIVE_DECISION_DIVERGENCE");
 parity.push({decisionTs:t,side:a.side,symbol:a.symbol??null,family:a.family??null,originalEqualsCanonicalCache:true,originalEqualsPriorCache:true,archivedSignalEqualsOriginal:true});
 console.log("PARITY",parity.length,new Date(t).toISOString(),a.side);
}
assert.equal(parity.length,96);
const result={schema:"gpt01-q102-96-real-clock-rolling-parity/v1",sourceCommit:PIN,sourcePins,inputLedgerSha256:sha(raw),historyHours:N,fullNativeSelectorClocks:parity.length,parity,readyClocks:942,blockedClocks:7818,orderAuthority:false,venueFillCertified:false,fullAnnualReplay:false};
writeFileSync(join(out,"T05-real-96-clock-rolling-parity.json"),JSON.stringify(result,null,2)+"\n",{flag:"wx"});
console.log("PARITY_COMPLETE",parity.length);
