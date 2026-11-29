/** Fixed-source synthetic candidates and prices, not production or venue evidence. */
import {writeFileSync,mkdirSync,readFileSync} from "node:fs";
import {join} from "node:path";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {computeIdlePriorityFeatures,evaluateIdlePriorityShort,evaluateIdleGenericCandidate,type IdleH1Candle} from "../../lib/idle-priority-short-signal";
import {evaluateIdleLatestFromClosedMarket} from "../../lib/stable4-idle-research-policy";
import {IDLE_PRIORITY_SHORT_POLICY as I,type IdlePrioritySymbol} from "../../config/idlePriorityShortPolicy";
import {applyIdleProfitTrailBar,type IdleTrailState} from "../../lib/disdex-exit-overlay-contract";
import {buildFetBrk48Signal} from "../../lib/fet-brk48-signal";
import {replayFetBrk48ModeledM5} from "../../lib/stable4-fet-offline-m5-exit";
import {createH48ResearchSequence,advanceH48ResearchSequence} from "../../lib/hype-h48-research-sequence";
import {stop8Price} from "../../lib/hype-h48-resident-stop8";
const SHA="41a7674285f6db85714d7030beac9c7c458655ff";
const M=300000,H=3600000,START=1759276800000,END=1790812800000,T=START-10*24*H;
const syms=["BTCUSDT",...Object.keys(I.routes),"FETUSDT","HYPEUSDT"];
const regimes=["BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL"] as const;
type B={ts:number;open:number;high:number;low:number;close:number;volume:number};
function model(reg:typeof regimes[number],seed:number,raw:any){
 assert(raw.start===START&&raw.end===END&&raw.origin===T&&raw.originalSymbolsExact===true&&raw.seed===seed&&raw.regime===reg);
 const m:Record<string,B[]>={},h:Record<string,IdleH1Candle[]>={};
 for(const sym of syms){
  m[sym]=raw.m[sym].map((a:number[],i:number)=>({ts:T+i*M,open:a[0],high:a[1],low:a[2],close:a[3],volume:a[4]}));
  h[sym]=raw.h[sym].map((a:number[],i:number)=>({ts:T+i*H,open:a[0],high:a[1],low:a[2],close:a[3],quoteVolume:a[4]*a[3],volume:a[4]}));
  assert(m[sym].length===(END-T)/M&&h[sym].length===(END-T)/H);
 }
 const candidates:any[]=[],observations:any[]=[];let seq=createH48ResearchSequence(SHA);
 const at=(s:string,t:number)=>m[s][(t-T)/M];
 function exit(s:string,t:number,hold:number,runner:string){
  const ep=at(s,t).open;
  if(runner==="FET"){try{const y=replayFetBrk48ModeledM5({entryTs:t,entryPrice:ep,barAt:u=>at(s,u)});return {entryPrice:ep,exitTs:y.ts,exitPrice:y.price,exitReason:y.reason};}catch(e){if(t+hold*H<END)throw e; if(!/FET_OFFLINE_(M5_GAP_OR_INVALID|TIME_EXIT_OPEN_UNAVAILABLE):1790812800000$/.test(String(e)))throw e;return {entryPrice:ep,exitTs:null,exitPrice:null,exitReason:"OPEN_AT_PERIOD_END"};}}
  let stop=runner==="HYPE"?stop8Price(ep,.001):ep*1.10;let trail:IdleTrailState|undefined;
  for(let u=t;u<Math.min(t+hold*H,END);u+=M){
   const b=at(s,u);assert(b);
   if(runner==="HYPE"&&b.low<=stop)return {entryPrice:ep,exitTs:u+M,exitPrice:Math.min(b.open,stop),exitReason:"STOP8"};
   if(runner==="IDLE"){
    if(b.high>=stop)return {entryPrice:ep,exitTs:u+M,exitPrice:Math.max(b.open,stop),exitReason:"STOP"};
    if(b.low<=ep*.75)return {entryPrice:ep,exitTs:u+M,exitPrice:Math.min(b.open,ep*.75),exitReason:"TP"};
    if(s==="DOTUSDT"||s==="RENDERUSDT"){
     const z=applyIdleProfitTrailBar({side:"SHORT",entryPrice:ep,state:trail,bar:{timestampMs:u,open:b.open,high:b.high,low:b.low,close:b.close}});
     if(z.stopHit)return {entryPrice:ep,exitTs:u+M,exitPrice:z.triggerPrice!,exitReason:"TRAIL"};
     trail=z.state;if(trail.stopPrice!==undefined)stop=Math.min(stop,trail.stopPrice);
    }
   }
  }
  if(t+hold*H>=END)return {entryPrice:ep,exitTs:null,exitPrice:null,exitReason:"OPEN_AT_PERIOD_END"};
  return {entryPrice:ep,exitTs:t+hold*H,exitPrice:at(s,t+hold*H).open,exitReason:"TIME"};
 }
 function add(runner:string,symbol:string,t:number,route:string,hold:number,requestedGross:number,entryFilter:string|null){
  const y=exit(symbol,t,hold,runner);const side=runner==="IDLE"?"SHORT":"LONG";
  const fundingEvents:any[]=[]; // identical GPT01 synthetic no-funding convention
  candidates.push({id:runner+":"+symbol+":"+t,runner,symbol,side,route,entryTs:t,requestedGross,entryFilter,fundingEvents,...y});
 }
 for(let t=START;t<END;t+=H){
  const i=(t-T)/H,btc=h.BTCUSDT.slice(i-90,i),tao=h.TAOUSDT.slice(i-90,i);
  for(const sym of Object.keys(I.routes) as IdlePrioritySymbol[]){
   const f=computeIdlePriorityFeatures(t,h[sym].slice(i-90,i),btc),g=evaluateIdleGenericCandidate(f),sig=evaluateIdlePriorityShort(sym,f,g);
   if(!sig.accepted){observations.push({runner:"IDLE",symbol:sym,atMs:t,reason:sig.reason});continue;}
   const gate=evaluateIdleLatestFromClosedMarket({decisionTs:t,btc,tao},sig);
   observations.push({runner:"IDLE",symbol:sym,atMs:t,reason:gate.reason});
   add("IDLE",sym,t,sig.route,sig.holdHours,I.routes[sym].gross,gate.retained?null:gate.reason);
  }
  const fs=buildFetBrk48Signal(h.FETUSDT.slice(i-80,i).map(x=>({openTs:x.ts,closeTs:x.ts+H-1,open:x.open,high:x.high,low:x.low,close:x.close,volume:x.volume})),t);
  observations.push({runner:"FET",symbol:"FETUSDT",atMs:t,reason:fs?"CANDIDATE":"NO_SIGNAL"});
  if(fs)add("FET","FETUSDT",t,fs.strategyId,24,1,null);
  if(t%(6*H)===0){
   const closed=(s:string)=>h[s].slice(i-25,i).map(x=>({openTs:x.ts,close:x.close}));
   const z=advanceH48ResearchSequence({state:seq,runtimeSha:SHA,now:t,entry:{openTs:t,open:at("HYPEUSDT",t).open,observedAt:t},hypeClosed:closed("HYPEUSDT"),btcClosed:closed("BTCUSDT"),existingHypePosition:false});seq=z.state;
   observations.push({runner:"HYPE",symbol:"HYPEUSDT",atMs:t,reason:z.decision.status});
   if(z.decision.status==="RESEARCH_CANDIDATE")add("HYPE","HYPEUSDT",t,z.decision.signal.route,48,1.5,null);
  }
 }
 const bars=Object.fromEntries(syms.filter(s=>s!=="BTCUSDT").map(s=>[s,m[s].map(b=>[b.ts,b.open,b.high,b.low,b.close])]));
 return {regime:reg,seed,start:START,end:END,sourceSha:SHA,candidates,observations,bars,orderAuthority:false};
}
const src=process.argv[2],out=process.argv[3];assert(src&&out);mkdirSync(out,{recursive:false});
const manifest:any[]=[];const sourceManifest=JSON.parse(readFileSync(join(src,"manifest.json"),"utf8"));
for(const reg of regimes){const input=readFileSync(join(src,reg+".json"));const row=sourceManifest.files.find((r:any)=>r.regime===reg);assert.equal(createHash("sha256").update(input).digest("hex"),row.sha256);const x=model(reg,202611272401,JSON.parse(input.toString("utf8"))),b=JSON.stringify(x),file=reg+".json";writeFileSync(join(out,file),b,{flag:"wx"});manifest.push({file,sha256:createHash("sha256").update(b).digest("hex"),marketSha256:row.sha256,btcM5ArraySha256:row.btcM5ArraySha256,candidates:x.candidates.length,observations:x.observations.length,byRunner:Object.fromEntries(["IDLE","FET","HYPE"].map(r=>[r,x.candidates.filter(c=>c.runner===r).length]))});console.log(reg,manifest.at(-1));}
writeFileSync(join(out,"manifest.json"),JSON.stringify({schema:"gpt02-gpt01-aligned-tapes/v1",orderAuthority:false,syntheticOnly:true,start:START,end:END,warmupDays:10,seed:202611272401,fundingPolicy:"SYNTHETIC_NO_FUNDING_BY_DESIGN",manifest},null,2),{flag:"wx"});
