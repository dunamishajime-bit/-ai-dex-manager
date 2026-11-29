/** Seeded artificial entry observations only: no order simulation or real venue I/O. */
import {writeFileSync,readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {buildPenguDualLsV2EvaluationSeries,evaluatePenguDualLsV2PositionBar,type PenguDualLsV2Position} from "../../lib/pengu-dual-ls-v2";
import {createPenguShortV20State} from "../../lib/pengu-short-v20";
import {advancePenguShortV20TimedStops} from "../../lib/pengu-short-v20-timed-stop";
import {closedRows} from "../../lib/stable4-public-market-reconstruction";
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
if(!output||!pin||!/^[a-f0-9]{40}$/.test(pin))throw Error("OUTPUT_AND_REVIEW_SHA_REQUIRED");
const original=readFileSync("docs/research/STABLE4_ADOPTED_ARTIFICIAL_ENTRY_OBSERVATIONS_20261129.json");
assert.equal(createHash("sha256").update(original).digest("hex"),"006123f5a42ce9fe8eab0c4d092487dd6326560d739ea4e1e7b4662b0438d2ab");
const receipt=JSON.parse(original.toString("utf8"));
assert.equal(receipt.fullNativeBt,false);assert.equal(receipt.orderAuthority,false);
const out=[];
for(const [i,reg] of regimes.entries()){
 const x=generate(reg,2026112901+i);
 const originalRow=receipt.rows[i];assert.equal(originalRow.regime,reg[0]);
 const signals=originalRow.pengu.filter((z:any)=>z.reason==="P91_BINANCE_H1_ASTER_CLOSED_M5_SHADOW_CANDIDATE"&&z.status==="MODEL_ENTRY_CANDIDATE");
 for(const old of signals){
  const k=(old.checkpoint-T)/H,t=T+k*H,entryTs=t+M;
  const slice=(a:Raw[])=>a.slice(k-1344,k);
  const raw={asterPengu:slice(x.aster.PENGUUSDT),asterBtc:slice(x.aster.BTCUSDT),binancePengu:slice(x.bin.PENGUUSDT),binanceBtc:slice(x.bin.BTCUSDT),binanceEth:slice(x.bin.ETHUSDT),asterM5:[x.m5[k*12]]};
  const o=reviewAdoptedP91Offline({sourceReleaseSha:pin,asof:entryTs,raw,funding:[],options:{recoveryV8Enabled:true,v64DynamicLongEnabled:true},hasPosition:false,cooldownUntilTs:0});
  assert.equal(o.reason,old.reason);assert.equal(o.side,old.side);assert.equal(o.gross,old.gross);assert.equal(o.modelEntryEarliestTs,entryTs);
  assert.equal(o.orderAuthority,false);assert.equal(o.venueFillCertified,false);
  // Synthetic following M5 open is an explicit observation proxy. Do not use
  // its high/low/close/volume until that interval has closed.
  const next=x.m5[k*12+1];assert.equal(Number(next[0]),entryTs);
  const price=Number(next[1]);assert.ok(price>0);
  const historyAt=(h:number,clock:number)=>({pengu1h:closedRows(x.aster.PENGUUSDT.slice(h-1344,h),clock),btc1h:closedRows(x.aster.BTCUSDT.slice(h-1344,h),clock),penguFunding:[]});
  const seed=buildPenguDualLsV2EvaluationSeries(historyAt(k,entryTs),entryTs).at(-1)?.features;
  assert.ok(seed);assert.equal(seed.referenceTs,t-H);
  let state:PenguDualLsV2Position={side:-1,entryTs,entryPrice:price,quantity:1,gross:o.gross,highWaterMark:price,lowWaterMark:price,entryVersion:"SHORT_V20",shortV20:createPenguShortV20State({entryPrice:price,requestedGross:o.gross,entryAtr24Ratio:seed.atr24Ratio,btcEma168Distance:seed.btcEma168Distance,btcReturn24h:seed.btcReturn24h})};
  let h1Checks=0,m5Checks=0;
  const intents:any[]=[];
  let firstHourHardStopTouched=false;
  const end=entryTs+74*H;
  for(let at=entryTs+M;at<=end;at+=M){
   const j=(at-T)/M-1,b=x.m5[j];assert.ok(b);assert.equal(Number(b[0])+M,at);
   const [ts,open,high,low,close]=b.map(Number);
   // Record partial-hour STOP touch as a separate diagnostic. No resident
   // stop fill can be inferred from a candle or the native H1 helper.
   if(at<=t+H&&high>=price*1.08)firstHourHardStopTouched=true;
   const timed=advancePenguShortV20TimedStops({position:state,state:state.shortV20!,bars:[{timestampMs:ts,open,high,low,close}]});
   state={...state,shortV20:timed.state};m5Checks++;
   if(timed.action)intents.push({source:"M5_TIMED_STOP",observedAt:at,reason:timed.action.kind,referenceTs:timed.action.referenceTs});
   // Skip the H1 candle straddling the modeled entry. Every later evaluation
   // receives only fully completed ASTER H1 ending at this clock.
   if(at%H===0&&at>=t+2*H){
    const h=(at-T)/H,features=buildPenguDualLsV2EvaluationSeries(historyAt(h,at),at).at(-1)?.features;
    assert.ok(features);assert.equal(features.referenceTs,at-H);
    assert.ok(features.referenceTs>=entryTs);h1Checks++;
    const e=evaluatePenguDualLsV2PositionBar(state,features);state=e.updatedPosition;
    if(e.exit)intents.push({source:"H1_POSITION_HELPER",observedAt:at,reason:e.exit.reason,referenceTs:features.referenceTs});
   }
   // Stop observation at first exit-intent clock; no fill price, no earlier
   // retroactive execution, and no invented priority for simultaneous intents.
   if(intents.length)break;
  }
  out.push({regime:reg[0],entryTs,gross:o.gross,h1Checks,m5Checks,firstHourHardStopTouched,intents,status:intents.length?"SOURCE_EXIT_INTENT_OBSERVED":"SOURCE_EXIT_INTENT_UNRESOLVED",residentStopVerified:false,venueFillCertified:false,orderAuthority:false});
 }
}
assert.equal(out.length,9);
const counts:Record<string,number>={};for(const row of out){for(const e of row.intents)counts[e.reason]=(counts[e.reason]??0)+1;}
const result={schema:"stable4-p91-synthetic-exit-intent-review/v1",sourceCommit:pin,status:"P91_PRICE_DRIVEN_EXIT_INTENTS_ONLY",count:out.length,withExitIntent:out.filter(r=>r.intents.length>0).length,counts,rows:out,fullNativeBt:false,venueFillCertified:false,orderAuthority:false,limitations:["The nine known synthetic P91 candidate clocks are re-evaluated from closed data; no all-hour search or independent full portfolio admission.","Each candidate is isolated; no one-slot/cooldown across candidates. Quantity=1, zero synthetic funding, and following M5 open as entry price proxy.","Native V20 state seeded from completed ASTER H1. M5 timed checks and H1 position helper use only completed bars. First partial H1 omitted; resident stops and exact runtime order precedence not established.","Output is first exit intent observation, not trade closure, execution price, signed evidence, profit, or DD."]};
writeFileSync(output,JSON.stringify(result,null,2)+"\n",{flag:"wx"});console.log(JSON.stringify({count:result.count,withExitIntent:result.withExitIntent,counts,firstHourHardStopTouched:out.filter(x=>x.firstHourHardStopTouched).length}));
