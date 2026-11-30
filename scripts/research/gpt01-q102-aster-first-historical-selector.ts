/** Offline synthetic Q102 continuous one-slot replay, not execution or full portfolio BT. */
import {writeFileSync,readFileSync,existsSync,mkdirSync} from "node:fs";
import {gunzipSync,gzipSync} from "node:zlib";
import {generateQuality102CausalV4S34Candidates} from "../../lib/disdex-quality102-causal-v4-s34";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {buildQuality102CausalV4Signal as originalSignal} from "../../lib/disdex-quality102-causal-v4-signal";
import {buildQuality102CausalV4Signal} from "./gpt01-q102-rolling-cache/v4";



import {computeQuality102HighVolFeatures,matchQuality102HighVolGrid,type Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";

import {join} from "node:path";
import {execFileSync} from "node:child_process";

const [inputDir,out,monthLimit="1"]=process.argv.slice(2);
assert.ok(inputDir&&out);
const H=3600000,M=300000,START=1759276800000,END=1790812800000,T=START-5400*H;
const BASE="41a7674285f6db85714d7030beac9c7c458655ff",INPUT="4411545f223d1d0ae8851dae0bd7da517d309685";
const P="docs/research/stable4-dd30-gpt01/";
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const blob=(r:string,p:string)=>execFileSync("git",["show",r+":"+p]);
const manRaw=blob(INPUT,P+"q102/T05-aster-first-binance-gap-data.json"),man=JSON.parse(manRaw.toString());
assert.equal(man.allUniverseHistoryReadyClocks,8760);assert.equal(man.missingClocks,0);
const baselineRaw=blob(INPUT,P+"q102/T05-d126-reconciled-screen.json"),baseline=JSON.parse(baselineRaw.toString());
const referenceRaw=blob(INPUT,P+"q102-all-ready-canonical/T05-ready-clock-canonical-selector.json");
const reference=new Map<number,any>(JSON.parse(referenceRaw.toString()).rows.map((x:any)=>[x.decisionTs,x.signal]));
assert.equal(reference.size,942);
const symbols=baseline.symbols as string[],highVol=baseline.highVol as string[];
assert.equal(symbols.length,20);assert.equal(highVol.length,9);
const paths=["lib/disdex-quality102-causal-v4-signal.ts","lib/disdex-quality102-causal-v1-signal.ts","lib/disdex-quality102-causal-v4-s34.ts","lib/disdex-quality102-causal-pipeline.ts","lib/disdex-quality102-causal-selector.ts","lib/disdex-quality102-highvol-d126.ts","config/disdexQuality102CausalV4Model.ts"];
const sourcePins:Record<string,string>={};
for(const p of paths){const b=blob(BASE,p);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"));sourcePins[p]=sha(b);}
for(const p of ["scripts/research/gpt01-q102-rolling-cache/v1.ts","scripts/research/gpt01-q102-rolling-cache/v4.ts"]){const b=blob(INPUT,p);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"));sourcePins[p]=sha(b);}
const data:Record<string,Quality102Candle[]>={},venues:Record<string,string[]>={},prefix:Record<string,number[]>={};
for(const s of symbols){
 const m=man.rows.find((x:any)=>x.symbol===s&&x.interval==="1h"),raw=readFileSync(join(inputDir,m.outputFile));assert.equal(sha(raw),m.outputSha256);
 const rr=gunzipSync(raw).toString().trimEnd().split("\n").map(x=>JSON.parse(x));
 assert.equal(rr.length,14160);
 data[s]=rr.map((r,i)=>{const [timestampMs,open,high,low,close,baseVolume,ct,quoteVolume]=r;assert.equal(timestampMs,T+i*H);assert.equal(ct,timestampMs+H-1);return {timestampMs,open,high,low,close,baseVolume,quoteVolume};});
 venues[s]=rr.map(r=>{assert.ok(["ASTER","BINANCE"].includes(r[11]));return r[11];});
 const a=[0];for(const v of venues[s])a.push(a.at(-1)!+(v==="BINANCE"?1:0));prefix[s]=a;
}
const pin={baseCommit:BASE,inputCommit:INPUT,inputManifestSha256:sha(manRaw),baselineSha256:sha(baselineRaw),referenceSha256:sha(referenceRaw),sourcePins,scriptSha256:sha(readFileSync(process.argv[1]))};
const monthDir=join(out,"monthly");mkdirSync(monthDir,{recursive:true});
let monthsAdded=0;const records:any[]=[],checkpoints:any[]=[];
const limit=Number(monthLimit);assert.ok(Number.isInteger(limit)&&limit>=1&&limit<=12);
for(let m=0;m<12;m++){
 const begin=Date.UTC(2025,9+m,1),finish=Date.UTC(2025,10+m,1),name=new Date(begin).toISOString().slice(0,7)+".json.gz",path=join(monthDir,name);
 if(existsSync(path)){
  const raw=readFileSync(path),d=JSON.parse(gunzipSync(raw).toString());assert.deepEqual(d.pin,pin);assert.equal(d.begin,begin);assert.equal(d.finish,finish);assert.equal(d.records.length,(finish-begin)/H);for(const [i,r] of d.records.entries())assert.equal(r.decisionTs,begin+i*H);records.push(...d.records);checkpoints.push({name,sha256:sha(raw),rows:d.records.length});continue;
 }
 if(monthsAdded>=limit)break;
 const rows:any[]=[];
 for(let t=begin;t<finish;t+=H){
  const k=(t-T)/H;
  const sourceFallbackHours=symbols.reduce((n,s)=>n+prefix[s][k]-prefix[s][k-5400],0);
  const entryOpenFallbackSymbols=symbols.filter(s=>venues[s][k]==="BINANCE");
  const hv=highVol.filter(s=>{const a=data[s].slice(k-337,k);return matchQuality102HighVolGrid(computeQuality102HighVolFeatures(a,a.length-1)).length>0;});
  const s34=symbols.filter(s=>s!=="BTCUSDT"&&new Date(t).getUTCHours()%4===1).flatMap(s=>generateQuality102CausalV4S34Candidates({symbol:s,rows:data[s].slice(k-336,k),entryOpen:{timestampMs:t,open:data[s][k].open}}).map(c=>c.id));
  // Exact full native-source evaluation on every necessary-condition match, and
  // at predetermined monthly boundaries; no screen-only row is a certified native call.
  const sample=t===begin||t===begin+H;
  const rawMatch=hv.length>0||s34.length>0;
  const evaluate=rawMatch||sample||reference.has(t);
  let signal:any=null,directParity:null|boolean=null;
  if(evaluate){
   const input={decisionTs:t,history:{candlesBySymbol:Object.fromEntries(symbols.map(s=>[s,data[s].slice(k-5400,k)])),entryOpenBySymbol:Object.fromEntries(symbols.map(s=>[s,{timestampMs:t,open:data[s][k].open}]))},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}};
   signal=buildQuality102CausalV4Signal(input,{highVolSymbols:highVol});
   assert.equal(signal.dataCutoffTs,t-H);
   if(!rawMatch)assert.equal(signal.side,0,"NECESSARY_SCREEN_MISS");
   if(sample){assert.deepEqual(signal,originalSignal(input,{highVolSymbols:highVol}));directParity=true;}
  }
  let referenceEqual:null|boolean=null;
  if(reference.has(t)){referenceEqual=JSON.stringify(signal)===JSON.stringify(reference.get(t));}
  rows.push({decisionTs:t,sourceFallbackHours,entryOpenFallbackSymbols,highVolRawGridSymbols:hv,s34CandidateIds:s34,status:evaluate?"SELECTOR_EVALUATED":"NECESSARY_SCREEN_NO_MATCH",signal,directParity,referenceEqual,selectedEntryOpenVenue:signal?.symbol?venues[signal.symbol][k]:null});
 }
 const raw=gzipSync(Buffer.from(JSON.stringify({pin,begin,finish,records:rows,orderAuthority:false,venueFillCertified:false})+"\n"));
 writeFileSync(path,raw,{flag:"wx"});records.push(...rows);checkpoints.push({name,sha256:sha(raw),rows:rows.length});monthsAdded++;
 console.log("MONTH_COMPLETE",name,rows.length,rows.filter(x=>x.signal?.side).length);
}
const counts={clocks:records.length,fullMemoizedCalls:records.filter(r=>r.status==="SELECTOR_EVALUATED").length,screenOnly:records.filter(r=>r.status==="NECESSARY_SCREEN_NO_MATCH").length,directNativeParityChecks:records.filter(r=>r.directParity).length,positiveCandidates:records.filter(r=>r.signal?.side).length,asterOpenCandidates:records.filter(r=>r.signal?.side&&r.selectedEntryOpenVenue==="ASTER").length,binanceOpenCandidates:records.filter(r=>r.signal?.side&&r.selectedEntryOpenVenue==="BINANCE").length,commonReferenceEqual:records.filter(r=>r.referenceEqual===true).length,commonReferenceDifferent:records.filter(r=>r.referenceEqual===false).length,clocksWithFallbackHistory:records.filter(r=>r.sourceFallbackHours>0).length};
const report={schema:"gpt01-q102-aster-first-historical-selector-progress/v1",pin,periodUtc:[START,END],observedThrough:records.length?records.at(-1).decisionTs+H:START,counts,checkpoints,completeAnnualCandidateModel:records.length===8760,modelBtExecuted:false,orderAuthority:false,venueFillCertified:false,fullNativeBt:false,limits:["Offline mixed-source candidate model only, no orders or position admission. Necessary-condition screen rows separately labeled; direct native parity sampled at month start and next hour.","Source changes can change price and volume features. No adjustment to original thresholds. No ASTER fill claim for Binance open.","Do not use candidate counts as PnL, actual orders, or realized BT results."]};
writeFileSync(join(out,"T05-mixed-selector-progress.json"),JSON.stringify(report,null,2)+"\n");console.log("MIXED_SELECTOR_PROGRESS",JSON.stringify(counts));
