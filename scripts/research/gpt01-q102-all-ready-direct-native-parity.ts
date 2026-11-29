/** Offline real-source ready-clock parity audit; no missing data imputed. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync,existsSync} from "node:fs";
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

const coveragePath="docs/research/stable4-dd30-gpt01/q102/T05-annual-clock-candidates.json.gz";
const coverageRaw=readFileSync(coveragePath),coverage=JSON.parse(gunzipSync(coverageRaw).toString()).decisions;
const known=new Map<number,any>(ledger.observations.map((o:any)=>[o.decisionTs,o.signal]));
assert.equal(coverage.length,8760);
const ready=coverage.filter((o:any)=>o.status!=="BLOCKED_REQUIRED_225D_SOURCE");
assert.equal(ready.length,942);
assert.equal(known.size,96);
const original96Path="docs/research/stable4-dd30-gpt01/q102/T05-real-96-clock-rolling-parity.json";
const original96=JSON.parse(readFileSync(original96Path,"utf8"));
assert.equal(original96.parity.length,96);
assert.ok(original96.parity.every((r:any)=>known.has(r.decisionTs)&&r.originalEqualsCanonicalCache&&r.originalEqualsPriorCache&&r.archivedSignalEqualsOriginal));
function input(t:number){
 const candlesBySymbol=Object.fromEntries(ledger.symbols.map((sym:string)=>{
  const a=Array.from({length:N},(_,i)=>tapes.get(sym)!.get(t-(N-i)*H));assert.ok(a.every(Boolean),sym+":"+t);return [sym,a as Quality102Candle[]];
 }));
 const entryOpenBySymbol=Object.fromEntries(ledger.symbols.map((sym:string)=>{const b=tapes.get(sym)!.get(t);assert.ok(b);return [sym,{timestampMs:t,open:b.open}];}));
 return {decisionTs:t,history:{candlesBySymbol,entryOpenBySymbol},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}};
}
const opt={highVolSymbols:ledger.highVol};
const cacheRows:any[]=[];
const cacheFile=join(out,"T05-ready-clock-full-cached-selector.json");
if(existsSync(cacheFile)){
 const x=JSON.parse(readFileSync(cacheFile,"utf8"));
 assert.equal(x.coverageSha256,sha(coverageRaw));assert.equal(x.inputLedgerSha256,sha(raw));
 assert.deepEqual(x.sourcePins,sourcePins);cacheRows.push(...x.rows);
 assert.equal(cacheRows.length,ready.length);
}else{
 for(const [i,o] of ready.entries()){
  const t=o.t,x=input(t),a=cachedSignal(x,opt),b=priorCache(x,opt);
  assert.deepEqual(a,b,"CANONICAL_PRIOR_CACHE_DIVERGENCE:"+t);
  if(known.has(t))assert.deepEqual(a,known.get(t),"ARCHIVED_NATIVE_DIVERGENCE:"+t);
  else assert.equal(a.side,0,"NECESSARY_SCREEN_FALSE_NEGATIVE:"+t);
  cacheRows.push({decisionTs:t,signal:a,priorCacheEqual:true,archivedDirectNative:known.has(t),baselineStatus:o.status});
  if((i+1)%100===0)console.log("CACHE_FULL",i+1,ready.length);
 }
 assert.equal(cacheRows.filter(x=>x.signal.side!==0).length,38);
 writeFileSync(cacheFile,JSON.stringify({schema:"gpt01-q102-ready-clock-full-cached-selector/v1",sourceCommit:PIN,sourcePins,inputLedgerSha256:sha(raw),coverageSha256:sha(coverageRaw),readyClocks:942,blockedClocks:7818,screenedClocksNowEvaluated:846,candidates:38,rows:cacheRows,orderAuthority:false,fullAnnualReplay:false,limitations:["Both full selectors are research caches, not direct native calls on all clocks; prior direct 96 verified separately. Missing history remains blocked."]},null,2)+"\n",{flag:"wx"});
 console.log("CACHE_COMPLETE",cacheRows.length);
}
const pending=cacheRows.filter(x=>!x.archivedDirectNative);
const nativeDir=join(out,"direct-native-checkpoints");mkdirSync(nativeDir,{recursive:true});
const checked:any[]=[];
for(let offset=0;offset<pending.length;offset+=25){
 const batch=pending.slice(offset,offset+25),path=join(nativeDir,String(offset).padStart(4,"0")+".json");
 if(existsSync(path)){
  const x=JSON.parse(readFileSync(path,"utf8"));assert.deepEqual(x.sourcePins,sourcePins);assert.equal(x.cacheSha256,sha(readFileSync(cacheFile)));assert.deepEqual(x.rows.map((r:any)=>r.decisionTs),batch.map(r=>r.decisionTs));assert.ok(x.rows.every((r:any)=>r.equal));checked.push(...x.rows);continue;
 }
 const results=[];
 for(const r of batch){const a=originalSignal(input(r.decisionTs),opt);assert.deepEqual(a,r.signal,"DIRECT_NATIVE_DIVERGENCE:"+r.decisionTs);results.push({decisionTs:r.decisionTs,equal:true,side:a.side,reason:a.reason});}
 writeFileSync(path,JSON.stringify({sourcePins,cacheSha256:sha(readFileSync(cacheFile)),rows:results,orderAuthority:false})+"\n",{flag:"wx"});
 checked.push(...results);console.log("DIRECT_NATIVE_CHECKPOINT",checked.length,pending.length);
}
assert.equal(checked.length,846);
const result={schema:"gpt01-q102-all-ready-direct-native-parity/v1",sourceCommit:PIN,sourcePins,cacheSha256:sha(readFileSync(cacheFile)),direct96Sha256:sha(readFileSync(original96Path)),readyClocks:942,blockedClocks:7818,fullNativeSelectorClocks:942,newDirectNativeClocks:846,originalDirect96:96,allSignalsEqual:true,candidates:38,rows:checked,orderAuthority:false,venueFillCertified:false,fullAnnualReplay:false};
writeFileSync(join(out,"T05-all-ready-direct-native-parity.json"),JSON.stringify(result,null,2)+"\n",{flag:"wx"});
console.log("ALL_READY_DIRECT_NATIVE_COMPLETE",942);
