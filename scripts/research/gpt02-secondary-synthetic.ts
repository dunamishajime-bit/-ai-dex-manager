/** Fixed-source synthetic candidates and prices, not production or venue evidence. */
import {writeFileSync,mkdirSync} from "node:fs";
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
const M=300000,H=3600000,T=Date.UTC(2025,2,1),N=48*288,START=T+8*24*H,END=T+(N-1)*M;
const syms=["BTCUSDT",...Object.keys(I.routes),"FETUSDT","HYPEUSDT"];
const regimes=[["BULL",.004,.025],["BEAR",-.004,.04],["RANGE",0,.035],["SQUEEZE",.001,.055],["REVERSAL",.005,.045],["PULLBACK",.003,.045]] as const;
type B={ts:number;open:number;high:number;low:number;close:number;volume:number};
function rng(seed:number){let s=seed>>>0;return()=>{s=(s+0x6D2B79F5)>>>0;let t=Math.imul(s^s>>>15,s|1);t^=t+Math.imul(t^t>>>7,t|61);return ((t^t>>>14)>>>0)/4294967296;};}
function market(reg:typeof regimes[number],seed:number){
 const r=rng(seed),normal=()=>Math.sqrt(-2*Math.log(Math.max(1e-12,r())))*Math.cos(2*Math.PI*r());
 const common=Array.from({length:N},normal),m:Record<string,B[]>={},h:Record<string,IdleH1Candle[]>={};
 for(const sym of syms){
  let price=100;const bars:B[]=[],hours:IdleH1Candle[]=[];
  for(let k=0;k<N;k++){
   const d=k/288,drift=reg[0]==="REVERSAL"&&d>=24?-.007:reg[1];
   const shock=reg[0]==="SQUEEZE"&&k%997===0?(k%2===0?.04:-.04):0;
   const cyc=reg[0]==="PULLBACK"?.006*Math.sin(d*2*Math.PI/9)/288:0;
   const ret=drift/288+cyc+reg[2]/Math.sqrt(288)*(.65*common[k]+.76*normal())+shock;
   const o=price,c=o*Math.exp(ret),w=reg[2]/Math.sqrt(288)*Math.abs(normal())*.45;
   const v=Math.exp(7+.7*normal()+Math.min(2,Math.abs(ret)*70));
   bars.push({ts:T+k*M,open:o,high:Math.max(o,c)*Math.exp(w),low:Math.min(o,c)*Math.exp(-w),close:c,volume:v});price=c;
   if(k%12===11){const a=bars.slice(-12);hours.push({ts:a[0].ts,open:a[0].open,high:Math.max(...a.map(z=>z.high)),low:Math.min(...a.map(z=>z.low)),close:c,quoteVolume:a.reduce((s,z)=>s+z.volume*z.close,0),volume:a.reduce((s,z)=>s+z.volume,0)});}
  }
  m[sym]=bars;h[sym]=hours;
 }
 return {m,h};
}
function model(reg:typeof regimes[number],seed:number){
 const {m,h}=market(reg,seed),candidates:any[]=[],observations:any[]=[];let seq=createH48ResearchSequence(SHA);
 const at=(s:string,t:number)=>m[s][(t-T)/M];
 function exit(s:string,t:number,hold:number,runner:string){
  const ep=at(s,t).open;
  if(runner==="FET"){const y=replayFetBrk48ModeledM5({entryTs:t,entryPrice:ep,barAt:u=>at(s,u)});return {entryPrice:ep,exitTs:y.ts,exitPrice:y.price,exitReason:y.reason};}
  let stop=runner==="HYPE"?stop8Price(ep,.001):ep*1.10;let trail:IdleTrailState|undefined;
  for(let u=t;u<t+hold*H;u+=M){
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
  return {entryPrice:ep,exitTs:t+hold*H,exitPrice:at(s,t+hold*H).open,exitReason:"TIME"};
 }
 function add(runner:string,symbol:string,t:number,route:string,hold:number,requestedGross:number,entryFilter:string|null){
  const y=exit(symbol,t,hold,runner);const side=runner==="IDLE"?"SHORT":"LONG";
  // Deterministic synthetic funding rate, not market or signed payment evidence.
  const fundingEvents:any[]=[];
  for(let u=Math.floor(t/(8*H))*8*H+8*H;u<y.exitTs;u+=8*H){
   const rate=(Math.floor(u/(8*H))%3-1)*.0001,mark=at(symbol,u-M).close;
   fundingEvents.push({atMs:u,rate,markProxy:mark,cashflowPerUnit:(side==="SHORT"?1:-1)*rate*mark});
  }
  candidates.push({id:runner+":"+symbol+":"+t,runner,symbol,side,route,entryTs:t,requestedGross,entryFilter,fundingEvents,...y});
 }
 for(let t=START;t<=END-48*H;t+=H){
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
 return {regime:reg[0],seed,start:START,end:END,sourceSha:SHA,candidates,observations,bars,orderAuthority:false};
}
const out=process.argv[2];assert(out);mkdirSync(out,{recursive:false});
const manifest:any[]=[];
for(const reg of regimes){const x=model(reg,2026112801),b=JSON.stringify(x),file=reg[0]+".json";writeFileSync(join(out,file),b,{flag:"wx"});manifest.push({file,sha256:createHash("sha256").update(b).digest("hex"),candidates:x.candidates.length,observations:x.observations.length,byRunner:Object.fromEntries(["IDLE","FET","HYPE"].map(r=>[r,x.candidates.filter(c=>c.runner===r).length]))});}
writeFileSync(join(out,"manifest.json"),JSON.stringify({schema:"gpt02-native-synthetic-tapes/v1",orderAuthority:false,syntheticOnly:true,manifest},null,2),{flag:"wx"});console.log(JSON.stringify(manifest));
