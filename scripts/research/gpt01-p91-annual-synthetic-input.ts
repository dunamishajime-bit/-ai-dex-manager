/** Offline PENGU checkpoint model with persistent slot and native cooldown. No venue I/O. */
import {writeFileSync,readFileSync,mkdirSync} from "node:fs";
import {gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {buildPenguDualLsV2EvaluationSeries,evaluatePenguDualLsV2PositionBar,cooldownHoursForPenguExit,type PenguDualLsV2Position,type PenguDualLsV2ExitDecision} from "../../lib/pengu-dual-ls-v2";
import {createPenguShortV20State} from "../../lib/pengu-short-v20";
import {advancePenguShortV20TimedStops} from "../../lib/pengu-short-v20-timed-stop";
import {closedRows} from "../../lib/stable4-public-market-reconstruction";
import {reviewAdoptedP91Offline} from "../../lib/stable4-adopted-offline-entry-review";
import {nativeBinanceTimes,type Raw} from "../../lib/stable4-public-market-reconstruction";
import type {Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
const H=3600000,M=300000,T=Date.UTC(2025,9,1)-56*24*H,N=(56+365)*24;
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
    if(sym==="PENGUUSDT")m5.push([t,x,hi,lo,y,v2,t+M-1]);
   }
   const t=T+h*H;
   bb.push([t,bo,bh,bl,bp,bv,t+H-1]);aa.push([t,ao,ah,al,ap,av,t+H-1]);
   qq.push({timestampMs:t,open:ao,high:ah,low:al,close:ap,baseVolume:av,quoteVolume:av*ap});
  }
  bin[sym]=bb;aster[sym]=aa;quality[sym]=qq;
 }
 return {bin,aster,quality,m5};
}



const [out]=process.argv.slice(2);assert.ok(out);mkdirSync(out,{recursive:true});
for(const [i,reg] of regimes.entries()){
 const x=generate(reg,2026112901+i),seed=2026112901+i;
 const data={asterPengu:x.aster.PENGUUSDT,asterBtc:x.aster.BTCUSDT,binancePengu:x.bin.PENGUUSDT,binanceBtc:x.bin.BTCUSDT,binanceEth:x.bin.ETHUSDT,asterM5:x.m5,funding:[],inputPins:{generatorSha256:createHash("sha256").update(readFileSync("scripts/research/gpt01-p91-annual-synthetic-input.ts")).digest("hex")},marketMode:"SYNTHETIC",scenario:{regime:reg[0],seed,warmupDays:56,studyDays:365,funding:"ABSENT_BY_SYNTHETIC_DESIGN"}};
 writeFileSync(out+"/"+reg[0]+".json.gz",gzipSync(JSON.stringify(data)));
}
