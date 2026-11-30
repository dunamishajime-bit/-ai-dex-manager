/** Isolated delayed-confirmation M5 price model for selected Q102 source signals. No venue or order authority. */
import {readFileSync,writeFileSync,readdirSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {applyQ102ProfitFloorBar,type Q102ProfitFloorState} from "../../lib/disdex-exit-overlay-contract";
import {advanceQ102HighVolShortProfitFloor,evaluateQ102HighVolLongH1Loss,evaluateQ102PbLongInitialAdverse,favorableGainPct,type Q102ProfitFloorStageState} from "../../lib/disdex-quality102-adopted-exit-policy";
import {QUALITY102_HIGH_VOL_TRAIL_TRIGGER,QUALITY102_HIGH_VOL_TRAIL_DISTANCE,type Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
import type {Quality102CausalV1Signal} from "../../lib/disdex-quality102-causal-v1-signal";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";

const H=3600000,M=300000,START=1759276800000,END=1790812800000,T=START-5400*H;
const BASE="41a7674285f6db85714d7030beac9c7c458655ff",INPUT="4411545f223d1d0ae8851dae0bd7da517d309685";
const P="docs/research/stable4-dd30-gpt01/";
const [inputDir,selectorDir,shared,out]=process.argv.slice(2);assert.ok(inputDir&&selectorDir&&shared&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const blob=(rev:string,p:string)=>execFileSync("git",["show",rev+":"+p]);
const manRaw=blob(INPUT,P+"q102/T05-aster-first-binance-gap-data.json"),man=JSON.parse(manRaw.toString());
const sourcePins:Record<string,string>={};
for(const p of ["lib/disdex-quality102-adopted-exit-policy.ts","lib/disdex-exit-overlay-contract.ts","lib/disdex-quality102-causal-pipeline.ts","lib/disdex-quality102-causal-v4-signal.ts","lib/disdex-quality102-causal-v1-signal.ts"]){const b=blob(BASE,p);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"));sourcePins[p]=sha(b);}
const selRaw=readFileSync(join(selectorDir,"T05-mixed-selector-progress.json")),sel=JSON.parse(selRaw.toString());
assert.equal(sel.pin.inputManifestSha256,sha(manRaw));assert.equal(sel.completeAnnualCandidateModel,true);assert.equal(sel.counts.clocks,8760);
const decisions:any[]=[];
for(const x of sel.checkpoints){const raw=readFileSync(join(selectorDir,"monthly",x.name));assert.equal(sha(raw),x.sha256);const z=JSON.parse(gunzipSync(raw).toString());assert.deepEqual(z.pin,sel.pin);decisions.push(...z.records);}
assert.equal(decisions.length,8760);assert.ok(decisions.every((x,i)=>x.decisionTs===START+i*H));
const events=decisions.filter(x=>x.signal?.side);assert.equal(events.length,sel.counts.positiveCandidates);
type Bar={timestampMs:number;open:number;high:number;low:number;close:number;volume:number;venue:string};
const tapes=new Map<string,Map<number,Bar>>(),h1=new Map<string,Map<number,Quality102Candle>>();
const m5Source=new Map<string,Map<number,string>>();
for(const sym of [...new Set<string>(events.map(x=>x.signal.symbol))]){
 const a=man.rows.find((x:any)=>x.symbol===sym&&x.interval==="5m"),b=man.rows.find((x:any)=>x.symbol===sym&&x.interval==="1h");
 const raw=readFileSync(join(inputDir,a.outputFile));assert.equal(sha(raw),a.outputSha256);
 const tape=new Map<number,Bar>();tapes.set(sym,tape);
 const v=new Map<number,string>();m5Source.set(sym,v);
 for(const [i,r] of gunzipSync(raw).toString().trimEnd().split("\n").map(x=>JSON.parse(x)).entries()){
  const [timestampMs,open,high,low,close,volume,ct]=r;
  assert.equal(timestampMs,START+i*M);assert.equal(ct,timestampMs+M-1);assert.ok(["ASTER","BINANCE"].includes(r[11]));
  tape.set(timestampMs,{timestampMs,open,high,low,close,volume,venue:r[11]});v.set(timestampMs,r[11]);
 }
 assert.equal(tape.size,105120);
 const hr=readFileSync(join(inputDir,b.outputFile));assert.equal(sha(hr),b.outputSha256);
 const hh=new Map<number,Quality102Candle>();h1.set(sym,hh);
 for(const [i,r] of gunzipSync(hr).toString().trimEnd().split("\n").map(x=>JSON.parse(x)).entries()){
  const [timestampMs,open,high,low,close,baseVolume,ct,quoteVolume]=r;assert.equal(timestampMs,T+i*H);assert.equal(ct,timestampMs+H-1);hh.set(timestampMs,{timestampMs,open,high,low,close,baseVolume,quoteVolume});
 }
 assert.equal(hh.size,14160);
}
const fundingRoot=join(shared,"public-funding-reference"),suppRoot=join(shared,"aster-funding-supplement");
const fr=readFileSync(join(fundingRoot,"reference-manifest.json")),sr=readFileSync(join(suppRoot,"supplement-manifest.json"));
assert.equal(sha(fr),"12e901357a9332547192dcc100bdc3528c4b818f8e8b242108b28a4ef2f3de7b");
assert.equal(sha(sr),"63ffafc465015070be8d26e3445805ce53675cfc78f0fe2d753ea0c7881abf45");
const fm=JSON.parse(fr.toString()),sm=JSON.parse(sr.toString()),fund=new Map<string,any[]>(),fundPins:Record<string,string>={};
for(const sym of tapes.keys())for(const venue of ["ASTER","BINANCE"]){
 const sup=venue==="ASTER"?sm.funding.find((x:any)=>x.symbol===sym):undefined;
 const meta=sup??fm.fundingSeries.find((x:any)=>x.symbol===sym&&x.venue===venue);
 assert.ok(meta,sym+":"+venue);const b=readFileSync(join(sup?suppRoot:fundingRoot,meta.path));assert.equal(sha(b),meta.sha256);fundPins[venue+"/"+sym]=sha(b);
 const rows=gunzipSync(b).toString().trimEnd().split("\n").map(x=>JSON.parse(x));assert.equal(rows.length,meta.rows);
 let prev=-Infinity;for(const r of rows){assert.ok(Number.isSafeInteger(r[0])&&r[0]>prev&&Number.isFinite(Number(r[1])));prev=r[0];}
 fund.set(venue+"/"+sym,rows);
}
type Outcome={status:string;entryPrice?:number;exitPrice?:number;exitTs?:number;reason?:string;zeroVolumeBars?:number;floorStage?:number;maxFavorablePct?:number;observedThrough?:number;modelEntryTs?:number;followingM5VolumePositiveExPost?:boolean};
function model(e:{decisionTs:number;signal:Quality102CausalV1Signal}):Outcome{
 const s=e.signal,t=e.decisionTs,side=s.side===1?"LONG":"SHORT",long=s.side===1;
 if(!s.symbol||s.dataCutoffTs!==t-H||s.referenceTs!==t||![1,-1].includes(s.side)||!(s.hardStop!>0&&s.hardStop!<1)||!(s.maxHoldHours!>0)||!["FIXED_HOLD_STOP","HIGH_VOL_TRAIL72"].includes(s.exitPolicy!))throw Error("SIGNAL_CONTRACT");
 const tape=tapes.get(s.symbol)!,first=tape.get(t),modelEntryTs=t+M,following=tape.get(modelEntryTs),until=modelEntryTs+s.maxHoldHours!*H;
 // The t M5 candle's complete OHLCV is only known at t+5m. Never use
 // its volume for a t-time fill or next-bar volume for the t+5m decision.
 if(!first)return {status:"FIRST_CONFIRMED_M5_MISSING_OR_INVALID"};
 if(first.volume===0)return {status:"FIRST_CONFIRMED_M5_ZERO_VOLUME"};
 if(!following)return {status:"FOLLOWING_M5_OPEN_PRICE_UNAVAILABLE"};
 const entryPrice=following.open,followingM5VolumePositiveExPost=following.volume>0;
 const base=entryPrice*(1-s.side*s.hardStop!);
 let ordinary:Q102ProfitFloorState|undefined,staged:Q102ProfitFloorStageState|undefined,best=entryPrice,zero=0,trail=false;
 const closedH1:Quality102Candle[]=[];
 const mfe=()=>favorableGainPct(side,entryPrice,best);
 const result=(exitTs:number,exitPrice:number,reason:string):Outcome=>({status:"MODELED_EXIT_NOT_FILL",entryPrice,exitPrice,exitTs,reason,zeroVolumeBars:zero,floorStage:staged?.stage??(ordinary?.armed?1:0),maxFavorablePct:mfe(),modelEntryTs,followingM5VolumePositiveExPost});
 const unresolved=(status:string,k:number):Outcome=>({status,entryPrice,zeroVolumeBars:zero,observedThrough:k,floorStage:staged?.stage??(ordinary?.armed?1:0),maxFavorablePct:mfe(),modelEntryTs,followingM5VolumePositiveExPost});
 for(let k=modelEntryTs;k<Math.min(until+24*H,END);k+=M){
  const b=tape.get(k);if(!b)return unresolved("HOLD_M5_MISSING_OR_INVALID",k);
  if(!b.volume)zero++;
  const activeFloor=staged?.stopPrice??ordinary?.stopPrice;
  const stop=activeFloor===undefined?base:long?Math.max(base,activeFloor):Math.min(base,activeFloor);
  if(long?b.low<=stop:b.high>=stop){
   if(!b.volume)return unresolved("ZERO_VOLUME_STOP_TOUCH_UNPROVEN",k);
   return result(k+M,long?Math.min(b.open,stop):Math.max(b.open,stop),stop===base?"HARD_STOP":staged?.stage===2?"PROFIT_FLOOR_1P0":"PROFIT_FLOOR_0P5");
  }
  // A confirmed close arms protection only for subsequent bars.
  if(s.family==="HIGH_VOL"&&!long){
   const a=advanceQ102HighVolShortProfitFloor({family:s.family,side,entryPrice,state:staged,bar:{...b,timestampMs:k+M}});
   if(a.stopHit){if(!b.volume)return unresolved("ZERO_VOLUME_STOP_TOUCH_UNPROVEN",k);return result(k+M,a.triggerPrice!,a.state.stage===2?"PROFIT_FLOOR_1P0":"PROFIT_FLOOR_0P5");}staged=a.state;
  }else{
   const a=applyQ102ProfitFloorBar({side,entryPrice,state:ordinary,bar:{...b,timestampMs:k+M}});
   if(a.stopHit){if(!b.volume)return unresolved("ZERO_VOLUME_STOP_TOUCH_UNPROVEN",k);return result(k+M,a.triggerPrice!,"PROFIT_FLOOR_0P5");}ordinary=a.state;
  }
  const now=k+M;
  if(s.family==="HIGH_VOL"&&long&&now%H===0&&now>=t+2*H){
   const h=h1.get(s.symbol)?.get(now-H);if(!h)return unresolved("H1_ADOPTED_EXIT_HISTORY_UNAVAILABLE",now);closedH1.push(h);
  }
  if(!b.volume)continue;
  // Model observed mid quote by positive-volume M5 close only, not intrabar best.
  best=long?Math.max(best,b.close):Math.min(best,b.close);
  if(s.exitPolicy==="HIGH_VOL_TRAIL72"){
   trail=trail||mfe()>=QUALITY102_HIGH_VOL_TRAIL_TRIGGER-1e-15;
   const trailPx=long?best*(1-QUALITY102_HIGH_VOL_TRAIL_DISTANCE):best*(1+QUALITY102_HIGH_VOL_TRAIL_DISTANCE);
   if(trail&&(long?b.close<=trailPx:b.close>=trailPx))return result(now,b.close,"TRAIL_5P_AFTER_12P");
  }
  if(now>=until)return result(now,b.close,now===until?"TIME":"TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE");
  const pb=evaluateQ102PbLongInitialAdverse({family:s.family,side,entryPrice,entryTs:modelEntryTs,now,markPrice:b.close,maxFavorablePct:mfe()});
  if(pb)return result(now,b.close,pb);
  const hv=evaluateQ102HighVolLongH1Loss({family:s.family,side,entryPrice,entryTs:modelEntryTs,now,candles:closedH1});
  if(hv.reason)return result(now,b.close,hv.reason);
 }
 return unresolved(until>=END?"STUDY_END_OPEN_POSITION":"TIME_EXIT_PRICE_UNAVAILABLE",Math.min(until+24*H,END));
}

const rows=events.map(e=>{
 const result=model(e),tape=tapes.get(e.signal.symbol)!;
 const entry=result.modelEntryTs??e.decisionTs+M,stop=result.exitTs??result.observedThrough??entry;
 const entryVenue=result.entryPrice!==undefined?tape.get(entry)?.venue??null:null;
 const endVenue=result.exitTs!==undefined?tape.get(result.exitTs-M)?.venue??null:null;
 const confirmationVenue=tape.get(e.decisionTs)?.venue??null;
 const used=new Set<string>();let switches=0,prior:string|null=null;
 if(result.entryPrice!==undefined)for(let t=entry;t<stop;t+=M){
  const v=tape.get(t)?.venue;if(!v)continue;used.add(v);if(prior&&prior!==v)switches++;prior=v;
 }
 const fundEvents:any[]=[];
 if(result.entryPrice!==undefined)for(const venue of ["ASTER","BINANCE"])for(const f of fund.get(venue+"/"+e.signal.symbol)??[]){
  const ft=Number(f[0]);if(!(entry<ft&&ft<stop))continue;
  const markTs=Math.floor(ft/M)*M-M,b=tape.get(markTs);if(!b||b.venue!==venue)continue;
  fundEvents.push({sourceTs:ft,atMs:Math.ceil(ft/M)*M,venue,rate:Number(f[1]),markProxy:b.close,markTs,cashflowPerUnit:-e.signal.side*Number(f[1])*b.close});
 }
 fundEvents.sort((a,b)=>a.sourceTs-b.sourceTs);
 return {...e,exit:result,confirmationVenue,entryVenue,exitVenue:endVenue,holdingVenues:[...used].sort(),holdingSourceSwitches:switches,fundingEvents:fundEvents,modelOnly:true};
});
const counts={candidates:rows.length,status:Object.fromEntries([...new Set(rows.map(x=>x.exit.status))].sort().map(k=>[k,rows.filter(x=>x.exit.status===k).length])),entryPriceModels:rows.filter(x=>x.exit.entryPrice!==undefined).length,asterEntryModels:rows.filter(x=>x.entryVenue==="ASTER").length,binanceEntryModels:rows.filter(x=>x.entryVenue==="BINANCE").length,mixedHoldingModels:rows.filter(x=>x.holdingSourceSwitches>0).length,fundingEvents:rows.reduce((n,x)=>n+x.fundingEvents.length,0)};
const tape=gzipSync(Buffer.from(JSON.stringify({schema:"gpt01-q102-mixed-overdue-exit-model/v1",rows,orderAuthority:false,venueFillCertified:false})+"\n"));writeFileSync(join(out,"T05-independent-exits.json.gz"),tape,{flag:"wx"});
const report={schema:"gpt01-q102-mixed-overdue-exit-summary/v1",baseCommit:BASE,inputCommit:INPUT,inputManifestSha256:sha(manRaw),selectorSha256:sha(selRaw),sourcePins,scriptSha256:sha(readFileSync(process.argv[1])),fundingManifestSha256:sha(fr),fundingSupplementSha256:sha(sr),fundPins,tapeSha256:sha(tape),counts,orderAuthority:false,venueFillCertified:false,fullNativeBt:false,limits:["Separate overdue-exit sensitivity: retain the original deadline, observe up to 24 hours after it for the first positive-volume M5 close, preserving stop and floor checks. No actual fills or portfolio admission.","Funding is observed public rate with previous completed M5 close of matching source venue. Mixed venue hold is hypothetical, not transferable account exposure. Rates at entry and exit boundaries excluded; completeness not claimed.","Zero-volume ASTER bars retained and zero-volume stop touches unresolved. Reference execution on Binance fallback is not ASTER execution."]};
writeFileSync(join(out,"T05-independent-exit-summary.json"),JSON.stringify(report,null,2)+"\n",{flag:"wx"});console.log("MIXED_EXIT_MODELS",JSON.stringify(counts));
