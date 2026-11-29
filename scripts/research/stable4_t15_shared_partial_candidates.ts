/** T15 shared GPT03 synthetic data candidate adapter. Offline, four partial sleeves. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {observationAt,quality,R21_SYMBOLS,type R21Series} from "../../lib/stable4-r21-market-observation";
import {adoptedR21M5Exit,adoptedR21HoldHours} from "../../lib/v12-v4-adopted-r21";
import {computeIdlePriorityFeatures,evaluateIdlePriorityShort,evaluateIdleGenericCandidate,type IdleH1Candle} from "../../lib/idle-priority-short-signal";
import {evaluateIdleLatestFromClosedMarket} from "../../lib/stable4-idle-research-policy";
import {IDLE_PRIORITY_SHORT_POLICY as I,type IdlePrioritySymbol} from "../../config/idlePriorityShortPolicy";
import {applyIdleProfitTrailBar,type IdleTrailState} from "../../lib/disdex-exit-overlay-contract";
import {buildFetBrk48Signal} from "../../lib/fet-brk48-signal";
import {replayFetBrk48ModeledM5} from "../../lib/stable4-fet-offline-m5-exit";
import {createH48ResearchSequence,advanceH48ResearchSequence} from "../../lib/hype-h48-research-sequence";
import {stop8Price} from "../../lib/hype-h48-resident-stop8";
const PIN="41a7674285f6db85714d7030beac9c7c458655ff",DATA_PIN="dd030d0ccb2285607ae3e757c987638ed4425c38";
const H=3600000,M=300000;
const [root,out,regime]=process.argv.slice(2);assert(root&&out&&["BULL","BEAR","RANGE","REVERSAL"].includes(regime));
const sha=(x:Buffer)=>createHash("sha256").update(x).digest("hex");
const manifestBytes=readFileSync(join(root,"synthetic-manifest.json"));
assert.equal(sha(manifestBytes),sha(execFileSync("git",["show",DATA_PIN+":docs/research/gpt03-data-infrastructure/synthetic-manifest.json"],{maxBuffer:20e6})));
const manifest=JSON.parse(manifestBytes.toString("utf8"));assert.equal(manifest.orderAuthority,false);
const [T,END]=manifest.period;const START=T+8*24*H,LAST_ENTRY=END-48*H;
const syms=[...new Set(["BTCUSDT",...R21_SYMBOLS.map(s=>s+"USDT"),...Object.keys(I.routes),"FETUSDT","HYPEUSDT"])];
const inputHashes:Record<string,string>={};
const entries=new Map<string,any>();
for(const r of manifest.results)if(r.regime===regime){for(const a of r.series)entries.set(a.path,a);if(r.funding)entries.set(r.funding.path,r.funding);}
function readNpy(path:string,cols:number){
 const p=entries.get(path);assert(p,path);const b=readFileSync(join(root,path));assert.equal(sha(b),p.sha256,path);inputHashes[path]=p.sha256;
 assert.equal(b.subarray(0,6).toString("hex"),"934e554d5059");const ver=b[6];assert(ver===1||ver===2);const start=ver===1?10+b.readUInt16LE(8):12+b.readUInt32LE(8);
 const header=b.subarray(ver===1?10:12,start).toString("ascii");assert(header.includes("'<f8'")&&header.includes("False"),header);assert.equal((b.length-start)/8,p.rows*cols);
 const array=new Float64Array(p.rows*cols);for(let i=0;i<array.length;i++)array[i]=b.readDoubleLE(start+i*8);
 return {a:array,rows:p.rows,cols};
}
type B={ts:number;open:number;high:number;low:number;close:number;volume:number};
const m:Record<string,B[]>={},h:Record<string,IdleH1Candle[]>={},r21:Record<string,R21Series>={},funding:Record<string,{ts:number;rate:number}[]>={};
for(const sym of syms){
 const load=(venue:string,tf:string,width:number)=>{
  const d=readNpy([regime,venue,sym,tf+".npy"].join("/"),12);
  return Array.from({length:d.rows},(_,i)=>{const a=d.a.subarray(i*12,i*12+12);assert.equal(a[0],T+i*width);assert.equal(a[6],a[0]+width-1);assert.equal(a[11],1);assert(a[3]>0&&a[3]<=Math.min(a[1],a[4])&&a[2]>=Math.max(a[1],a[4])&&a[5]>=0);return [...a];});
 };
 const mm=load("ASTER","5m",M),hh=load("ASTER","1h",H);
 m[sym]=mm.map(a=>({ts:a[0],open:a[1],high:a[2],low:a[3],close:a[4],volume:a[5]}));
 h[sym]=hh.map(a=>({ts:a[0],open:a[1],high:a[2],low:a[3],close:a[4],volume:a[5],quoteVolume:a[7]}));
 if(sym==="BTCUSDT"||R21_SYMBOLS.includes(sym.replace(/USDT$/,"") as any)){
  const bb=load("BINANCE","1h",H),pack=(a:number[])=>[...a.slice(1,6),a[9]];
  r21[sym.replace(/USDT$/,"")]={startH:T,startM:T,h:hh.map(pack),m:mm.map(pack),bin:bb.map(pack)};
 }
 const f=readNpy([regime,"ASTER",sym,"funding.npy"].join("/"),2);funding[sym]=Array.from({length:f.rows},(_,i)=>({ts:f.a[2*i],rate:f.a[2*i+1]}));assert(funding[sym].every(x=>Number.isFinite(x.rate)));
}
const at=(s:string,t:number)=>m[s][(t-T)/M];
const candidates:any[]=[],observations:Record<string,Record<string,number>>={};let seq=createH48ResearchSequence(PIN);
const count=(s:string,why:string)=>{const o=observations[s]??={};o[why]=(o[why]??0)+1;};
function add(runner:string,symbol:string,t:number,route:string,hold:number,gross:number,entryFilter:string|null,id?:string){
 const side=(runner==="IDLE"||runner==="V4")?"SHORT":"LONG",ep=at(symbol,t).open;let exitTs=t+hold*H,exitPrice=at(symbol,exitTs).open,exitReason="TIME";
 if(runner==="FET"){const y=replayFetBrk48ModeledM5({entryTs:t,entryPrice:ep,barAt:u=>at(symbol,u)});exitTs=y.ts;exitPrice=y.price;exitReason=y.reason;}
 else {
  let stop=runner==="HYPE"?stop8Price(ep,.001):ep*1.10,trail:IdleTrailState|undefined;
  for(let u=t;u<t+hold*H;u+=M){
   const b=at(symbol,u);assert(b);
   if(runner==="V4"){
    const e=adoptedR21M5Exit(route as any,t,ep,{openTs:u,open:b.open,high:b.high,low:b.low,close:b.close,observedAt:u+M},u,u+M);
    if(e){exitTs=e.exitTs;exitPrice=e.price;exitReason=e.reason;break;}
   }else if(runner==="HYPE"){if(b.low<=stop){exitTs=u+M;exitPrice=Math.min(b.open,stop);exitReason="STOP8";break;}}
   else{
    if(b.high>=stop){exitTs=u+M;exitPrice=Math.max(b.open,stop);exitReason="STOP";break;}
    if(b.low<=ep*.75){exitTs=u+M;exitPrice=Math.min(b.open,ep*.75);exitReason="TP";break;}
    if(symbol==="DOTUSDT"||symbol==="RENDERUSDT"){
     const z=applyIdleProfitTrailBar({side:"SHORT",entryPrice:ep,state:trail,bar:{timestampMs:u,open:b.open,high:b.high,low:b.low,close:b.close}});
     if(z.stopHit){exitTs=u+M;exitPrice=z.triggerPrice!;exitReason="TRAIL";break;}
     trail=z.state;if(trail.stopPrice!==undefined)stop=Math.min(stop,trail.stopPrice);
    }
   }
  }
 }
 const fundingEvents=funding[symbol].filter(x=>x.ts>t&&x.ts<exitTs).map(x=>{const mark=at(symbol,x.ts-M).close;return {atMs:x.ts,rate:x.rate,markProxy:mark,cashflowPerUnit:(side==="SHORT"?1:-1)*x.rate*mark};});
 candidates.push({id:id??runner+":"+symbol+":"+t,runner,symbol,side,route,entryTs:t,requestedGross:gross,entryFilter,entryPrice:ep,exitTs,exitPrice,exitReason,fundingEvents});
}
for(let t=START;t<LAST_ENTRY;t+=H){
 const i=(t-T)/H,btc=h.BTCUSDT.slice(i-90,i),tao=h.TAOUSDT.slice(i-90,i);
 const r=observationAt(r21,t);count("V4",r.length?"CANDIDATE_CLOCK":"NO_CANDIDATE_CLOCK");for(const c of r)add("V4",c.symbol,t,c.route,adoptedR21HoldHours(c.route),c.gross,null,c.id);
 for(const sym of Object.keys(I.routes) as IdlePrioritySymbol[]){
  const f=computeIdlePriorityFeatures(t,h[sym].slice(i-90,i),btc),g=evaluateIdleGenericCandidate(f),sig=evaluateIdlePriorityShort(sym,f,g);
  if(!sig.accepted){count("IDLE",sig.reason);continue;}
  const gate=evaluateIdleLatestFromClosedMarket({decisionTs:t,btc,tao},sig);count("IDLE",gate.reason);
  add("IDLE",sym,t,sig.route,sig.holdHours,I.routes[sym].gross,gate.retained?null:gate.reason);
 }
 const fs=buildFetBrk48Signal(h.FETUSDT.slice(i-80,i).map(x=>({openTs:x.ts,closeTs:x.ts+H-1,open:x.open,high:x.high,low:x.low,close:x.close,volume:x.volume})),t);
 count("FET",fs?"CANDIDATE":"NO_SIGNAL");if(fs)add("FET","FETUSDT",t,fs.strategyId,24,1,null);
 if(t%(6*H)===0){
  const closed=(s:string)=>h[s].slice(i-25,i).map(x=>({openTs:x.ts,close:x.close}));
  const z=advanceH48ResearchSequence({state:seq,runtimeSha:PIN,now:t,entry:{openTs:t,open:at("HYPEUSDT",t).open,observedAt:t},hypeClosed:closed("HYPEUSDT"),btcClosed:closed("BTCUSDT"),existingHypePosition:false});seq=z.state;
  count("HYPE",z.decision.status);if(z.decision.status==="RESEARCH_CANDIDATE")add("HYPE","HYPEUSDT",t,z.decision.signal.route,48,1.5,null);
 }
}
assert.equal(new Set(candidates.map(x=>x.id)).size,candidates.length);
mkdirSync(out,{recursive:true});const result={schema:"stable4-t15-shared-partial-candidates/v1",regime,sourceSha:PIN,dataSha:DATA_PIN,manifestSha256:sha(manifestBytes),inputHashes,period:[START,LAST_ENTRY,END],scope:["V4_R21_ONLY","FET","HYPE","IDLE"],observations,candidates,orderAuthority:false,fullSevenRunnerBt:false,limitations:["Common 280 day market, 8 day warmup, 270 day entry period, 2 day exit tail. R21 only for V4.","HYPE tick .001 and maximum gross 1.5 modeled, FET frozen 24h hold. No L2 or official fills.","All candidates before shared allocation; no peer state imposed during candidate generation."]};
writeFileSync(join(out,regime+".json"),JSON.stringify(result)+"\n",{flag:"wx"});console.log(JSON.stringify({regime,candidates:candidates.length,byRunner:Object.fromEntries(["V4","FET","HYPE","IDLE"].map(r=>[r,candidates.filter(x=>x.runner===r).length])),observations}));
