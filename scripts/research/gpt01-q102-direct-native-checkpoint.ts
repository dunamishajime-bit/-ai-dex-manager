/** Offline real-source ready-clock parity audit; no missing data imputed. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync,existsSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";

import {buildQuality102CausalV4Signal as originalSignal} from "../../lib/disdex-quality102-causal-v4-signal";


import type {Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
const H=3600000,N=225*24,PIN="41a7674285f6db85714d7030beac9c7c458655ff",PRE="e8a78bfc5d3d62ff16636c91c29a186473125dd6^",p="lib/disdex-quality102-causal-v4-signal.ts";
const [root,out,limitArg="8"]=process.argv.slice(2);assert.ok(root&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
function canonical(f:string,rev=PIN){const raw=execFileSync("git",["show",rev+":"+f]);if(rev===PIN)assert.equal(readFileSync(f,"utf8").replace(/\r\n/g,"\n"),raw.toString().replace(/\r\n/g,"\n"),f);return raw;}
const oldPath="docs/research/stable4-dd30-gpt01/q102/T05-d126-reconciled-screen.json",raw=readFileSync(oldPath),ledger=JSON.parse(raw.toString());
assert.equal(ledger.sourceCommit,PIN);
assert.equal(ledger.observations.length,96);
const sourcePins:Record<string,string>={};
for(const [f,d] of Object.entries(ledger.sourcePins)){const b=canonical(f);assert.equal(sha(b),d,f);sourcePins[f]=sha(b);}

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
const CORE="c5872860b09b2546f476ef734cd35ed073d9dd89";
const cacheFile="docs/research/stable4-dd30-gpt01/q102-all-ready-canonical/T05-ready-clock-canonical-selector.json";
const cacheRaw=execFileSync("git",["show",CORE+":"+cacheFile]),cache=JSON.parse(cacheRaw.toString());
assert.equal(cache.sourceCommit,PIN);
assert.equal(cache.coverageSha256,sha(coverageRaw));assert.equal(cache.inputLedgerSha256,sha(raw));
assert.deepEqual(cache.rows.map((r:any)=>r.decisionTs),ready.map((r:any)=>r.t));
assert.equal(cache.rows.filter((r:any)=>r.signal.side!==0).length,38);
for(const r of cache.rows){
 if(known.has(r.decisionTs))assert.deepEqual(r.signal,known.get(r.decisionTs));
 else assert.equal(r.signal.side,0);
}
const pending=cache.rows.filter((r:any)=>!known.has(r.decisionTs));
assert.equal(pending.length,846);
const limit=Number(limitArg);assert.ok(Number.isSafeInteger(limit)&&limit>=1&&limit<=846);
const script=process.argv[1];
const checkpoints=join(out,"checkpoints");mkdirSync(checkpoints,{recursive:true});
let added=0;
const checks:any[]=[];
const pin={sourceCommit:PIN,sourcePins,canonicalEvidenceCommit:CORE,canonicalSha256:sha(cacheRaw),inputLedgerSha256:sha(raw),coverageSha256:sha(coverageRaw),direct96Sha256:sha(readFileSync(original96Path)),scriptSha256:sha(readFileSync(script))};
for(const [index,r] of pending.entries()){
 const path=join(checkpoints,String(index).padStart(4,"0")+".json");
 if(existsSync(path)){
  const x=JSON.parse(readFileSync(path,"utf8"));assert.deepEqual(x.pin,pin);
  assert.equal(x.index,index);assert.equal(x.decisionTs,r.decisionTs);assert.deepEqual(x.signal,r.signal);
  assert.equal(x.equal,true);assert.equal(x.orderAuthority,false);
  checks.push(x);continue;
 }
 if(added>=limit)break;
 const a=originalSignal(input(r.decisionTs),opt);
 assert.deepEqual(a,r.signal,"DIRECT_NATIVE_DIVERGENCE:"+r.decisionTs);
 const x={pin,index,decisionTs:r.decisionTs,signal:a,equal:true,orderAuthority:false};
 writeFileSync(path,JSON.stringify(x,null,2)+"\n",{flag:"wx"});
 checks.push(x);added++;
 console.log("NATIVE_DIRECT_CHECK",index+1,pending.length,new Date(r.decisionTs).toISOString());
}
const report={schema:"gpt01-q102-direct-native-checkpoint-progress/v1",...pin,readyClocks:942,blockedClocks:7818,priorDirectNativeClocks:96,additionalDirectNativeClocks:checks.length,totalDirectNativeClocks:96+checks.length,remainingReadyClocks:846-checks.length,fullReadyNativeParity:checks.length===846,fullAnnualReplay:false,orderAuthority:false,venueFillCertified:false,checkpoints:checks.map(x=>({index:x.index,decisionTs:x.decisionTs,side:x.signal.side,sha256:sha(readFileSync(join(checkpoints,String(x.index).padStart(4,"0")+".json")))}))};
writeFileSync(join(out,"T05-direct-native-progress.json"),JSON.stringify(report,null,2)+"\n");
console.log("NATIVE_DIRECT_PROGRESS",report.totalDirectNativeClocks,report.remainingReadyClocks);
