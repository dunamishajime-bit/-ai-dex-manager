/** Offline adopted V4 candidate replay. No order or credential access. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync,readdirSync,existsSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {V12_X1_ALL} from "../../config/v12X1AllRuntime";
import {buildV4LiveDecisionBatch,type V4VenueH1Bar} from "../../lib/v12-v4-live-candidate-builder";
import {attachV4NativeCoreCandidates} from "../../lib/v12-v4-core-candidate";
import {attachAdoptedR21CandidateBatch,R21_REPLACED_SHORT} from "../../lib/v12-v4-adopted-r21";
import {PRODUCTION_EXIT_CATALOG,productionExitSpec} from "../../lib/v12-v4-production-lifecycle";
import type {Candidate} from "../../lib/stable4-research-decision-observation";
const H=3600000,START=Date.UTC(2025,9,1),END=Date.UTC(2026,9,1),PIN="41a7674285f6db85714d7030beac9c7c458655ff";
const [archive,r21path,out,mixedBtc]=process.argv.slice(2);assert.ok(archive&&r21path&&out&&mixedBtc);
mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const read=(p:string)=>gunzipSync(readFileSync(p)).toString("utf8");
const pins:Record<string,string>={};
const history:Record<string,Map<number,V4VenueH1Bar>>={};
const rejected:Record<string,{openTs:number;reason:string;file:string}[]>={};
for(const s of V12_X1_ALL.universe){
 const m=new Map<number,V4VenueH1Bar>();const bad=new Set<number>();rejected[s]=[];
 for(const dir of ["aster-public-v3-h1-early","aster-public-v3-h1"]){
  const folder=join(archive,dir),files=readdirSync(folder).filter(f=>f.startsWith(s+"USDT-")&&f.endsWith(".jsonl.gz"));assert.equal(files.length,1,dir+":"+s);
  const file=join(folder,files[0]),buf=readFileSync(file);pins[dir+"/"+files[0]]=sha(buf);
  for(const line of gunzipSync(buf).toString("utf8").trim().split(/\r?\n/)){
   const a=JSON.parse(line),openTs=Number(a[0]),[open,high,low,close,volume]=a.slice(1,6).map(Number),quoteVolume=Number(a[7]);
   assert.ok(Number.isSafeInteger(openTs)&&openTs%H===0,s+":UNINDEXABLE_CLOCK");
   if(!(Number(a[6])===openTs+H-1&&[open,high,low,close,volume,quoteVolume].every(Number.isFinite)&&low>0&&low<=Math.min(open,close)&&high>=Math.max(open,close)&&volume>=0&&quoteVolume>=0)){rejected[s].push({openTs,reason:"INVALID_H1_BAR",file:dir+"/"+files[0]});bad.add(openTs);m.delete(openTs);continue;}
   if(bad.has(openTs))continue;
   const bar={openTs,open,high,low,close,volume,quoteVolume},prior=m.get(openTs);
   if(prior&&JSON.stringify(prior)!==JSON.stringify(bar)){rejected[s].push({openTs,reason:"CONFLICTING_ARCHIVE_DUPLICATE",file:dir+"/"+files[0]});bad.add(openTs);m.delete(openTs);continue;}
   m.set(openTs,bar);
  }
 }
 history[s]=m;
}
const PRIOR="61315b8addcf7e228edf9338ceb9ffcce593c198",P="docs/research/stable4-dd30-gpt01/";
const prior=(p:string)=>execFileSync("git",["show",PRIOR+":"+P+p]);
const origRaw=prior("v4-entry/T03-entry-summary.json"),orig=JSON.parse(origRaw.toString());
const oldManifestRaw=prior("v4-entry/T03-entry-manifest.json"),oldManifest=JSON.parse(oldManifestRaw.toString());
assert.deepEqual(pins,oldManifest.inputPins);assert.deepEqual(rejected,oldManifest.rejected);
assert.equal(sha(readFileSync(r21path)),oldManifest.r21InputSha256);
const invalid=Object.entries(rejected).flatMap(([s,rr])=>rr.map(x=>({...x,s})));
assert.equal(invalid.length,1);assert.equal(invalid[0].s,"BTC");assert.equal(invalid[0].openTs,1757768400000);
const mixedManifestRaw=prior("q102/T05-aster-first-binance-gap-data.json"),mixedManifest=JSON.parse(mixedManifestRaw.toString());
const mm=mixedManifest.rows.find((x:any)=>x.symbol==="BTCUSDT"&&x.interval==="1h");
const mixedRaw=readFileSync(mixedBtc);assert.equal(sha(mixedRaw),mm.outputSha256);
const replacement=gunzipSync(mixedRaw).toString().trim().split("\n").map(x=>JSON.parse(x)).filter(x=>x[11]==="BINANCE");
assert.equal(replacement.length,1);const b=replacement[0];assert.equal(b[0],1757768400000);assert.equal(history.BTC.has(b[0]),false);
const [openTs,open,high,low,close,volume,ct,quoteVolume]=b;
assert.ok(ct===openTs+H-1&&low>0&&low<=Math.min(open,close)&&high>=Math.max(open,close)&&volume>=0&&quoteVolume>=0);
history.BTC.set(openTs,{openTs,open,high,low,close,volume,quoteVolume});
const blocked=orig.blockedClocks.filter((x:any)=>x.status==="BLOCKED_H1_GAP");
assert.equal(blocked.length,81);assert.ok(blocked.every((x:any)=>JSON.stringify(x.reason)==='["BTC"]'));
const wanted=new Set<number>(blocked.map((x:any)=>x.t));
const r21doc=JSON.parse(read(r21path));assert.equal(r21doc.orderAuthority,false);
const r21map=new Map<number,Candidate[]>();
for(const x of r21doc.models){const c=x.candidate as Candidate;r21map.set(c.ts,[...(r21map.get(c.ts)??[]),c]);}
const sources=Object.fromEntries(["config/v12X1AllRuntime.ts","lib/v12-v4-live-candidate-builder.ts","lib/v12-v4-native-source.ts","lib/v12-v4-native-core.ts","lib/v12-v4-core-candidate.ts","lib/v12-v4-production-features.ts","lib/v12-v4-production-lifecycle.ts","lib/v12-v4-adopted-r21.ts","lib/v12-multilogic-v4-shadow.ts","lib/v12-v4-v2-shadow.ts"].map(p=>{
 const b=execFileSync("git",["show",PIN+":"+p]);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"),p);return [p,sha(b)];
}));
const catalog=PRODUCTION_EXIT_CATALOG.map(x=>({...x,replacedShortOnly:x.route===R21_REPLACED_SHORT}));
const meta={sourceCommit:PIN,sourcePins:sources,inputPins:pins,r21InputSha256:sha(readFileSync(r21path)),periodUtc:[START,END],orderAuthority:false,venueFillCertified:false,fullNativeBt:false,rejected,closedH1Lookback:499,lookbackConvention:"500 requested H1 including current partial, 499 closed; exact historical API response unavailable",catalog,adoptedR21ExitCatalog:["R21_OLD24","R21_NEW48"].map(route=>({route,spec:productionExitSpec(route)}))};

const records:any[]=[];let pass=0,blockedCount=0;
for(const t of [...wanted].sort((a,b)=>a-b)){
  const bars:Record<string,V4VenueH1Bar[]>={},missing:string[]=[];
  for(const s of V12_X1_ALL.universe){
   const m=history[s],a:V4VenueH1Bar[]=[];
   for(let i=499;i>0;i--){const b=m.get(t-i*H);if(b)a.push(b);}
   if(a.length!==499)missing.push(s);
   bars[s]=a;
  }
  if(missing.length){blockedCount++;records.push({t,status:"BLOCKED_H1_GAP",missing});continue;}
  try{
   let base=buildV4LiveDecisionBatch(bars,t);
   if(base.nativeCoreEvents.length){
    const refs=new Map<string,number>();
    for(const e of base.nativeCoreEvents){const s=e.symbol.replace(/USDT$/,""),b=history[s]?.get(e.entry_ts_ms);if(!b||e.entry_ts_ms>t)throw Error("CORE_OPEN_UNAVAILABLE");refs.set(e.symbol+"|"+e.entry_ts_ms,b.open);}
    base=attachV4NativeCoreCandidates(base,bars,refs);
   }
   const selected=attachAdoptedR21CandidateBatch(base,{candidates:r21map.get(t)??[]},bars,t);
   assert.ok(selected.candidates.every(c=>!(c.route===R21_REPLACED_SHORT&&c.effectiveSide==="SHORT")));
   const status=selected.errors.length?"BLOCKED_NATIVE_ERRORS":"OBSERVED";
   if(selected.errors.length)blockedCount++;else pass++;
   records.push({t,decisionTs:selected.decisionTs,status,errors:selected.errors,sourceCount:selected.sourceCount,baseCandidateCount:base.candidates.length,candidates:selected.candidates,filtered:selected.filtered,entryAtrByCandidate:selected.entryAtrByCandidate,sourceFingerprint:selected.sourceFingerprint,btcRegime:selected.btcRegime,nativeCoreEvents:selected.nativeCoreEvents,sourceCutoffTs:t-H});
  }catch(e){blockedCount++;records.push({t,status:"BLOCKED_NATIVE_ERROR",reason:String(e)});}
 }

assert.equal(records.length,81);
const payload={schema:"gpt01-v4-single-btc-gap-recovery/v1",sourceCommit:PIN,priorCommit:PRIOR,priorSummarySha256:sha(origRaw),priorManifestSha256:sha(oldManifestRaw),mixedManifestSha256:sha(mixedManifestRaw),mixedBtcSha256:sha(mixedRaw),replacementTimestampMs:openTs,validAsterRowsChanged:0,sourcePins:sources,archivePins:pins,r21InputSha256:meta.r21InputSha256,recoveredClocks:pass,blockedClocks:blockedCount,records,orderAuthority:false,venueFillCertified:false,fullNativeBt:false,limits:["Only 81 prior BTC gap clocks re-evaluated, original annual records untouched. 34 prior native errors not rerun or claimed resolved. No actual polling, fills, or portfolio replay."]};
writeFileSync(join(out,"T03-gap-recovery.json.gz"),gzipSync(Buffer.from(JSON.stringify(payload)+"\n"),{level:9}),{flag:"wx"});
console.log("V4_GAP_RECOVERY",pass,blockedCount,records.reduce((n,x)=>n+(x.candidates?.length??0),0));
