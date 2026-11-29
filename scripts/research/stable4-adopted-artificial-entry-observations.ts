/** Seeded artificial entry observations only: no order simulation or real venue I/O. */
import {writeFileSync} from "node:fs";
import {reviewAdoptedP91Offline,reviewAdoptedQ102Offline} from "../../lib/stable4-adopted-offline-entry-review";
import {nativeBinanceTimes,type Raw} from "../../lib/stable4-public-market-reconstruction";
import type {Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
const H=3600000,M=300000,T=Date.UTC(2025,0,1),N=280*24;
const regimes=[["BULL",.005,.035],["BEAR",-.006,.06],["RANGE",0,.04],["REVERSAL",.006,.06]] as const;
const syms=["BTCUSDT","PENGUUSDT","SOLUSDT","ETHUSDT"] as const;
type Sym=typeof syms[number];
function rng(seed:number){let s=seed>>>0;return()=>{s=(s+0x6D2B79F5)>>>0;let t=Math.imul(s^s>>>15,s|1);t^=t+Math.imul(t^t>>>7,t|61);return ((t^t>>>14)>>>0)/4294967296;};}
function generate(reg:typeof regimes[number],seed:number){
 const r=rng(seed),norm=()=>Math.sqrt(-2*Math.log(Math.max(1e-12,r())))*Math.cos(2*Math.PI*r());
 const shared=Array.from({length:N*12},norm),bin={} as Record<Sym,Raw[]>,aster={} as Record<Sym,Raw[]>,m5:Raw[]=[];
 const quality={} as Record<Sym,Quality102Candle[]>;
 for(const [idx,sym] of syms.entries()){
  const bb:Raw[]=[],aa:Raw[]=[],qq:Quality102Candle[]=[];
  let bp=100,ap=100;
  for(let h=0;h<N;h++){
   const bo=bp,ao=ap;let bh=bp,bl=bp,ah=ap,al=ap,bv=0,av=0;
   for(let j=0;j<12;j++){
    const k=h*12+j,t=T+h*H+j*M,drift=reg[0]==="REVERSAL"&&h>=N/2?-.009:reg[1];
    const vol=reg[2]*[.8,1.8,1.4,1.1][idx];
    const ret=drift/288+vol/Math.sqrt(288)*(.65*shared[k]+Math.sqrt(1-.65**2)*norm());
    const o=bp,c=o*Math.exp(ret),w=Math.abs(norm())*vol/Math.sqrt(288)*.4;
    const high=Math.max(o,c)*Math.exp(w),low=Math.min(o,c)*Math.exp(-w),v=Math.exp(7+.65*norm());
    bh=Math.max(bh,high);bl=Math.min(bl,low);bv+=v;bp=c;
    const x=ap,y=x*Math.exp(ret+.0006*norm()),z=w*.9,hi=Math.max(x,y)*Math.exp(z),lo=Math.min(x,y)*Math.exp(-z);
    const v2=v*Math.exp(.2*norm());
    ah=Math.max(ah,hi);al=Math.min(al,lo);av+=v2;ap=y;
    if(sym==="PENGUUSDT"&&j===0)m5.push([t,x,hi,lo,y,v2,t+M-1]);
   }
   const t=T+h*H;
   bb.push([t,bo,bh,bl,bp,bv,t+H-1]);aa.push([t,ao,ah,al,ap,av,t+H-1]);
   qq.push({timestampMs:t,open:ao,high:ah,low:al,close:ap,baseVolume:av,quoteVolume:av*ap});
  }
  bin[sym]=bb;aster[sym]=aa;quality[sym]=qq;
 }
 return {bin,aster,quality,m5};
}
const [output,pin]=process.argv.slice(2);
if(!output||!pin||!/^[a-f0-9]{40}$/.test(pin))throw Error("OUTPUT_AND_REVIEW_SHA_REQUIRED");
const rows=[];
for(const [i,reg] of regimes.entries()){
 const seed=2026112901+i,x=generate(reg,seed);
 // A predeclared 35-day tail: identify all source-native short checkpoints
 // from the closed series, then independently re-evaluate with exact past-only
 // windows. Counts are entry observations, not executable portfolio trades.
 const start=244*24,end=279*24;
 const shortlist=nativeBinanceTimes(x.bin.PENGUUSDT.slice(start-1344,end),x.bin.BTCUSDT.slice(start-1344,end),T+end*H)
    .filter(t=>t>=T+start*H&&t<T+end*H);
 const ks=[...new Set([...shortlist.map(t=>(t-T)/H),...Array.from({length:35},(_,j)=>start+j*24)])].sort((a,b)=>a-b);
 const pengu=[];const q102=[];
 for(const k of ks){
  const t=T+k*H,slice=(a:Raw[])=>a.slice(k-1344,k);
  const raw={asterPengu:slice(x.aster.PENGUUSDT),asterBtc:slice(x.aster.BTCUSDT),binancePengu:slice(x.bin.PENGUUSDT),binanceBtc:slice(x.bin.BTCUSDT),binanceEth:slice(x.bin.ETHUSDT),asterM5:[x.m5[k]]};
  const o=reviewAdoptedP91Offline({sourceReleaseSha:pin,asof:t+M,raw,funding:[],options:{recoveryV8Enabled:true,v64DynamicLongEnabled:true},hasPosition:false,cooldownUntilTs:0});
  if(o.orderAuthority||o.venueFillCertified||o.portfolioReplayComplete)throw Error("FALSE_AUTHORITY");
  if(o.status==="MODEL_ENTRY_CANDIDATE"&&o.modelEntryEarliestTs!==t+M)throw Error("CAUSAL_TIME");
  pengu.push({checkpoint:t,shortlist:shortlist.includes(t),...o});
 }
 for(const k of [244,249,254,259,264,269,274,279].map(d=>d*24)){
  const t=T+k*H,required=["BTCUSDT","SOLUSDT","PENGUUSDT"] as const;
  const o=reviewAdoptedQ102Offline({sourceReleaseSha:pin,decisionTs:t,requiredSymbols:required,highVolSymbols:["SOLUSDT","PENGUUSDT"],history:{candlesBySymbol:Object.fromEntries(required.map(s=>[s,x.quality[s].slice(0,k)])),entryOpenBySymbol:Object.fromEntries(required.map(s=>[s,{timestampMs:t,open:x.quality[s][k].open}]))},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}});
  if(o.orderAuthority||o.venueFillCertified||o.portfolioReplayComplete)throw Error("FALSE_AUTHORITY");
  if(o.status==="MODEL_ENTRY_CANDIDATE"&&o.modelEntryEarliestTs!==t)throw Error("CAUSAL_TIME");
  q102.push(o);
 }
 const count=(a:typeof q102)=>({checked:a.length,entries:a.filter(o=>o.status==="MODEL_ENTRY_CANDIDATE").length,blocked:a.filter(o=>o.status==="BLOCKED_SOURCE").length,short:a.filter(o=>o.status==="MODEL_ENTRY_CANDIDATE"&&o.side===-1).length,p91:a.filter(o=>o.status==="MODEL_ENTRY_CANDIDATE"&&o.reason==="P91_BINANCE_H1_ASTER_CLOSED_M5_SHADOW_CANDIDATE").length});
 const summary={nativeBinanceShortlist:shortlist.length,pengu:count(pengu),q102:count(q102)};
 rows.push({regime:reg[0],seed,summary,pengu,q102});console.log(reg[0],JSON.stringify(summary));
}
writeFileSync(output,JSON.stringify({schema:"stable4-adopted-artificial-entry-observations/v1",status:"PARTIAL_NATIVE_ENTRY_OBSERVATIONS_ONLY",sourceCommit:pin,days:280,rows,limitations:["Four seeded mathematical markets; distinct correlated venue paths; PENGU H1 source shortlist plus 35 daily checkpoints, Q102 eight checkpoints","No full universe, signed funding, stateful occupancy, exits, allocation or modeled fills; PENGU flags true/true are a research scenario, not runtime attestation","H1/M5 generated jointly; shortlist is a diagnostic coverage tool, not a trading tape"],fullNativeBt:false,orderAuthority:false,venueFillCertified:false},null,2)+"\n",{flag:"wx"});
