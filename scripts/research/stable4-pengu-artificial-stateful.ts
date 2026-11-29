/** Offline PENGU checkpoint model with persistent slot and native cooldown. No venue I/O. */
import {writeFileSync,readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {buildPenguDualLsV2EvaluationSeries,evaluatePenguDualLsV2PositionBar,cooldownHoursForPenguExit,type PenguDualLsV2Position,type PenguDualLsV2ExitDecision} from "../../lib/pengu-dual-ls-v2";
import {createPenguShortV20State} from "../../lib/pengu-short-v20";
import {advancePenguShortV20TimedStops} from "../../lib/pengu-short-v20-timed-stop";
import {closedRows} from "../../lib/stable4-public-market-reconstruction";
import {reviewAdoptedP91Offline} from "../../lib/stable4-adopted-offline-entry-review";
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


const [output,pin]=process.argv.slice(2);
assert.ok(output&&pin&&/^[a-f0-9]{40}$/.test(pin));
const original=readFileSync("docs/research/STABLE4_ADOPTED_ARTIFICIAL_ENTRY_OBSERVATIONS_20261129.json");
assert.equal(createHash("sha256").update(original).digest("hex"),"006123f5a42ce9fe8eab0c4d092487dd6326560d739ea4e1e7b4662b0438d2ab");
const receipt=JSON.parse(original.toString("utf8"));
assert.equal(receipt.fullNativeBt,false);assert.equal(receipt.orderAuthority,false);
const results=[];
for(const [i,reg] of regimes.entries()){
 const x=generate(reg,2026112901+i);
 const old=receipt.rows[i];assert.equal(old.regime,reg[0]);
 let activeUntil=0,cooldownUntilTs=0,latch=false;
 const rows=[];
 for(const previous of old.pengu){
  const k=(previous.checkpoint-T)/H,t=T+k*H,entryTs=t+M;
  if(latch||entryTs<activeUntil){rows.push({checkpoint:t,status:"BLOCKED_OCCUPIED_MODEL_SLOT",priorStatus:previous.status});continue;}
  const slice=(a:Raw[])=>a.slice(k-1344,k);
  const raw={asterPengu:slice(x.aster.PENGUUSDT),asterBtc:slice(x.aster.BTCUSDT),binancePengu:slice(x.bin.PENGUUSDT),binanceBtc:slice(x.bin.BTCUSDT),binanceEth:slice(x.bin.ETHUSDT),asterM5:[x.m5[k*12]]};
  const o=reviewAdoptedP91Offline({sourceReleaseSha:pin,asof:entryTs,raw,funding:[],options:{recoveryV8Enabled:true,v64DynamicLongEnabled:true},hasPosition:false,cooldownUntilTs});
  assert.equal(o.orderAuthority,false);
  if(o.status!=="MODEL_ENTRY_CANDIDATE"){rows.push({checkpoint:t,status:o.status,reason:o.reason,cooldownUntilTs,priorStatus:previous.status});continue;}
  assert.ok(o.side===1||o.side===-1);assert.ok(o.route==="SHORT_V20"||o.route==="LONG_V2_FINAL");
  assert.equal(o.modelEntryEarliestTs,entryTs);
  const next=x.m5[k*12+1];assert.equal(Number(next[0]),entryTs);const price=Number(next[1]);
  const historyAt=(h:number,clock:number)=>({pengu1h:closedRows(x.aster.PENGUUSDT.slice(h-1344,h),clock),btc1h:closedRows(x.aster.BTCUSDT.slice(h-1344,h),clock),penguFunding:[]});
  const seed=buildPenguDualLsV2EvaluationSeries(historyAt(k,entryTs),entryTs).at(-1)?.features;
  assert.ok(seed);assert.equal(seed.referenceTs,t-H);
  let state:PenguDualLsV2Position={side:o.side,entryTs,entryPrice:price,quantity:1,gross:o.gross,highWaterMark:price,lowWaterMark:price,entryVersion:o.route};
  if(o.route==="SHORT_V20")state.shortV20=createPenguShortV20State({entryPrice:price,requestedGross:o.gross,entryAtr24Ratio:seed.atr24Ratio,btcEma168Distance:seed.btcEma168Distance,btcReturn24h:seed.btcReturn24h});
  let exit:undefined|{reason:PenguDualLsV2ExitDecision["reason"];referenceTs:number;observedAt:number;priceProxy:number;cooldownUntilTs:number};
  let m5Checks=0,h1Checks=0;
  for(let at=entryTs+M;at<=entryTs+132*H&&at<T+N*H;at+=M){
   const j=(at-T)/M-1,b=x.m5[j];assert.ok(b);assert.equal(Number(b[0])+M,at);
   const [ts,open,high,low,close]=b.map(Number);
   let timedReason:PenguDualLsV2ExitDecision["reason"]|undefined;
   if(state.shortV20){
    const a=advancePenguShortV20TimedStops({position:state,state:state.shortV20,bars:[{timestampMs:ts,open,high,low,close}]});
    state={...state,shortV20:a.state};m5Checks++;
    if(a.action)timedReason=a.action.kind==="TIMED_NEGATIVE_3H_EXIT"?"SHORT_V20_TIMED_NEGATIVE_3H_EXIT":"SHORT_V20_TIMED_NEGATIVE_8H_EXIT";
   }
   let reason:PenguDualLsV2ExitDecision["reason"]|undefined;
   const referenceTs=Math.floor(at/H)*H-H;
   if(at%H===0&&at>=t+2*H){
    const h=(at-T)/H,f=buildPenguDualLsV2EvaluationSeries(historyAt(h,at),at).at(-1)?.features;
    assert.ok(f);assert.equal(f.referenceTs,referenceTs);assert.ok(f.referenceTs>=entryTs);h1Checks++;
    const e=evaluatePenguDualLsV2PositionBar(state,f);state=e.updatedPosition;reason=e.exit?.reason;
   }
   // Native H1 exit takes precedence over simultaneous timed action; the pending
   // reference is the last closed H1 open, not the M5 threshold reference.
   reason=reason??timedReason;
   if(reason){
    const b2=x.m5[j+1];assert.equal(Number(b2[0]),at);
    cooldownUntilTs=referenceTs+cooldownHoursForPenguExit(reason)*H;
    exit={reason,referenceTs,observedAt:at,priceProxy:Number(b2[1]),cooldownUntilTs};
    activeUntil=at;break;
   }
  }
  if(!exit)latch=true;
  rows.push({checkpoint:t,status:exit?"MODELED_SOURCE_EXIT_NOT_FILL":"MODEL_POSITION_UNRESOLVED",entryTs,entryPriceProxy:price,route:o.route,side:o.side,gross:o.gross,exit,m5Checks,h1Checks,residentStopVerified:false,venueFillCertified:false,orderAuthority:false});
 }
 const counts:Record<string,number>={};for(const r of rows)counts[r.status]=(counts[r.status]??0)+1;
 results.push({regime:reg[0],counts,rows});
 console.log(reg[0],JSON.stringify(counts));
}
const pins=Object.fromEntries(["scripts/research/stable4-pengu-artificial-stateful.ts","scripts/research/stable4-p91-artificial-exit-intent-review.ts","lib/pengu-dual-ls-v2.ts","lib/pengu-adopted-p91.ts","lib/pengu-short-v20-timed-stop.ts","lib/pengu-dual-ls-v2-portfolio-runner.ts"].map(p=>[p,createHash("sha256").update(readFileSync(p)).digest("hex")]));
writeFileSync(output,JSON.stringify({schema:"stable4-pengu-artificial-stateful/v1",sourceCommit:pin,sourcePins:pins,inputSha256:createHash("sha256").update(original).digest("hex"),results,fullNativeBt:false,orderAuthority:false,venueFillCertified:false,limitations:["Previous fixed checkpoints only; not all-hour PENGU scan. Both observed LONG_V2_FINAL and P91 SHORT_V20 candidates are considered in chronological order.","Model slot stays occupied until first native exit intent with next M5 open price proxy. Source exit reference clock drives cooldown; unresolved positions latch. No actual resident stop, partial-hour H1 exit, funding or venue fill. No shared wallet admission."]},null,2)+"\n",{flag:"wx"});
