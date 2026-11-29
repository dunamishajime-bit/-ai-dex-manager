/** Offline synthetic Q102 continuous one-slot replay, not execution or full portfolio BT. */
import {writeFileSync,readFileSync,existsSync,mkdirSync} from "node:fs";
import {gzipSync,gunzipSync} from "node:zlib";
import {join} from "node:path";
import {generateQuality102CausalV4S34Candidates} from "../../lib/disdex-quality102-causal-v4-s34";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {buildQuality102CausalV4Signal as originalSignal} from "../../lib/disdex-quality102-causal-v4-signal";
import {buildQuality102CausalV4Signal} from "./gpt03-peer-q102-cache/v4";
import type {Raw} from "../../lib/stable4-public-market-reconstruction";
import {applyQ102ProfitFloorBar,type Q102ProfitFloorState} from "../../lib/disdex-exit-overlay-contract";
import {advanceQ102HighVolShortProfitFloor,evaluateQ102HighVolLongH1Loss,evaluateQ102PbLongInitialAdverse,favorableGainPct,type Q102ProfitFloorStageState} from "../../lib/disdex-quality102-adopted-exit-policy";
import {QUALITY102_HIGH_VOL_TRAIL_TRIGGER,QUALITY102_HIGH_VOL_TRAIL_DISTANCE,computeQuality102HighVolFeatures,matchQuality102HighVolGrid,type Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
import type {Quality102CausalV1Signal} from "../../lib/disdex-quality102-causal-v1-signal";
const H=3600000,M=300000,START=Date.UTC(2025,9,1),T=START-225*24*H,N=(225+365)*24;
const regimes=[["BULL"],["BULL_PULLBACK"],["BEAR"],["RANGE"],["SQUEEZE"],["REVERSAL"]] as const;
const scope=JSON.parse(readFileSync("docs/research/STABLE4_Q102_FULL_UNIVERSE_ALL_READY_CLOCK_SCREEN_20261128.json","utf8"));
const syms=["BTCUSDT","SOLUSDT",...scope.symbols.filter((s:string)=>s!=="BTCUSDT"&&s!=="SOLUSDT")] as string[];
assert.equal(syms.length,20);
type Sym=typeof syms[number];
function generate(reg:typeof regimes[number],seed:number){
 const common=process.env.GPT03_COMMON_TAPE,addon=process.env.GPT03_COMMON_ADDON;
 assert.ok(common&&addon,"COMMON_MARKET_AND_PREHISTORY_REQUIRED");
 const manifestBytes=readFileSync(join(common,"aligned-manifest.json"));
 const manifest=JSON.parse(manifestBytes.toString("utf8"));
 const pre=JSON.parse(readFileSync(join(addon,"prehistory-manifest.json"),"utf8"));
 const hash=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
 assert.equal(hash(manifestBytes),pre.commonManifestSha256);
 assert.equal(manifest.seed,202611272401);assert.equal(seed,manifest.seed);
 assert.equal(manifest.start,START);assert.equal(manifest.end,END);
 assert.equal(pre.prefixStart,T);assert.equal(pre.start,START);assert.equal(pre.end,END);
 assert.equal(pre.fundingPolicy,"SYNTHETIC_NO_FUNDING_BY_DESIGN");
 const c=pre.cases.find((x:any)=>x.regime===reg[0]);assert.ok(c);
 const quality={} as Record<Sym,Quality102Candle[]>,m5={} as Record<Sym,Float64Array>;
 for(const sym of syms){
  const a=c.q102.find((x:any)=>x.symbol===sym),b=manifest.results.find((x:any)=>x.symbol===sym&&x.case===reg[0]);
  assert.ok(a&&b);assert.equal(a.commonSha256,b.sha256);
  const qb=readFileSync(join(addon,a.path)),mb=readFileSync(join(common,b.path));
  assert.equal(hash(qb),a.sha256);assert.equal(hash(mb),b.sha256);
  const h=gunzipSync(qb).toString("utf8").trim().split("\n").map(l=>JSON.parse(l) as number[]);
  const m=JSON.parse(gunzipSync(mb).toString("utf8"));assert.equal(m.startM,manifest.dataStart);assert.equal(h.length,N);
  const off=(START-m.startM)/M;assert.equal(m.m.length-off,365*288);
  const mm=new Float64Array(365*288*5);
  for(let i=0;i<365*288;i++){const r=m.m[i+off];assert.ok(r.length===5&&r.every(Number.isFinite));mm.set(r,5*i);}
  for(let i=0;i<h.length;i++){const r=h[i];assert.equal(r[0],T+i*H);assert.equal(r[6],r[0]+H-1);assert.ok(r.every(Number.isFinite));}
  quality[sym]=h.map(r=>({timestampMs:r[0],open:r[1],high:r[2],low:r[3],close:r[4],baseVolume:r[5],quoteVolume:r[7]}));m5[sym]=mm;
 }
 return {quality,m5};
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
 for(let k=modelEntryTs;k<until&&k<END;k+=M){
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
  if(now>=until)return result(now,b.close,"TIME");
  const pb=evaluateQ102PbLongInitialAdverse({family:s.family,side,entryPrice,entryTs:modelEntryTs,now,markPrice:b.close,maxFavorablePct:mfe()});
  if(pb)return result(now,b.close,pb);
  const hv=evaluateQ102HighVolLongH1Loss({family:s.family,side,entryPrice,entryTs:modelEntryTs,now,candles:closedH1});
  if(hv.reason)return result(now,b.close,hv.reason);
 }
 return unresolved(until>=END?"STUDY_END_OPEN_POSITION":"TIME_EXIT_PRICE_UNAVAILABLE",Math.min(until,END));
}

const [output,pin]=process.argv.slice(2);
assert.ok(output&&pin&&/^[a-f0-9]{40}$/.test(pin),"OUTPUT_AND_PIN");
const END=T+N*H;
type Bar={timestampMs:number;open:number;high:number;low:number;close:number;volume:number};
const tapes=new Map<string,{get:(t:number)=>Bar|undefined}>(),h1=new Map<string,Map<number,Quality102Candle|null>>();
const required=syms;
const highVol=scope.highVol as string[];assert.equal(highVol.length,9);
const rows=[];
for(const [i,reg] of regimes.entries()){
 if(process.argv[4]&&process.argv[4]!==reg[0])continue;
 const x=generate(reg,202611272401);
 tapes.clear();h1.clear();
 for(const sym of required){
  const a=x.m5[sym];
  tapes.set(sym,{get:(timestampMs:number)=>{const j=(timestampMs-START)/M*5;if(!Number.isInteger(j)||j<0||j>=a.length)return;return {timestampMs,open:a[j],high:a[j+1],low:a[j+2],close:a[j+3],volume:a[j+4]};}});h1.set(sym,new Map(x.quality[sym].map(b=>[b.timestampMs,b])));
 }
 const start=225*24,end=N;
 let parityChecks=0;
 let occupiedUntil=0,slotUnresolved=false;
 const decisions:any[]=[];
 const counts:Record<string,number>={};
 const identity=createHash("sha256").update(readFileSync(join(process.env.GPT03_COMMON_TAPE!,"aligned-manifest.json"))).update(readFileSync(join(process.env.GPT03_COMMON_ADDON!,"prehistory-manifest.json"))).digest("hex");
 const checkpoint=output+"."+reg[0]+"."+identity+".monthly";
 mkdirSync(checkpoint,{recursive:true});
 for(let month=0;month<12;month++){
 const begin=Date.UTC(2025,9+month,1),finish=Date.UTC(2025,10+month,1),path=checkpoint+"/"+new Date(begin).toISOString().slice(0,7)+".json";
 if(existsSync(path)){const prev=JSON.parse(readFileSync(path,"utf8"));assert.equal(prev.begin,begin);assert.equal(prev.finish,finish);assert.equal(prev.records.length,(finish-begin)/H);decisions.push(...prev.records);Object.assign(counts,prev.counts);occupiedUntil=prev.occupiedUntil;slotUnresolved=prev.slotUnresolved;parityChecks=prev.parityChecks;continue;}
 const beginIndex=decisions.length;
 for(let k=(begin-T)/H;k<(finish-T)/H;k++){
  const t=T+k*H,occupied=slotUnresolved||t<occupiedUntil;
  const parity=k===start||k===start+1||k===start+24||k===start+168||k===end-1||new Date(t-H).getUTCDate()===1&&new Date(t-H).getUTCHours()===0;
  const hv=highVol.filter(sym=>{const a=x.quality[sym].slice(k-337,k);return matchQuality102HighVolGrid(computeQuality102HighVolFeatures(a,a.length-1)).length>0;});
  const s34=required.filter(sym=>sym!=="BTCUSDT"&&new Date(t).getUTCHours()%4===1).flatMap(sym=>generateQuality102CausalV4S34Candidates({symbol:sym,rows:x.quality[sym].slice(k-336,k),entryOpen:{timestampMs:t,open:x.quality[sym][k].open}}).map(c=>c.id));
  if(!hv.length&&!s34.length&&!parity){const reason="NATIVE_NECESSARY_CONDITION_NO_MATCH";counts[reason]=(counts[reason]??0)+1;decisions.push({decisionTs:t,status:"NO_ENTRY_SCREEN_ONLY",reason,occupied,highVolRawGridSymbols:hv,s34CandidateIds:s34});continue;}
  const input={decisionTs:t,history:{candlesBySymbol:Object.fromEntries(required.map(s=>[s,x.quality[s].slice(k-225*24,k)])),entryOpenBySymbol:Object.fromEntries(required.map(s=>[s,{timestampMs:t,open:x.quality[s][k].open}]))},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}};
  
  const signal=buildQuality102CausalV4Signal(input,{highVolSymbols:highVol});
  // Same full input, independently compare the untouched source at fixed clocks
  // and UTC month boundaries. Cache changes only monthly training reuse.
  if(parity){
   assert.deepEqual(signal,originalSignal(input,{highVolSymbols:highVol}),"ROLLING_CACHE_NATIVE_PARITY");
   const growing={...input,history:{...input.history,candlesBySymbol:Object.fromEntries(required.map(s=>[s,x.quality[s].slice(0,k)]))}};
   assert.deepEqual(signal,originalSignal(growing,{highVolSymbols:highVol}),"ROLLING_GROWING_NATIVE_PARITY");
   parityChecks++;
  }
  if(!hv.length&&!s34.length)assert.equal(signal.side,0,"RAW_SCREEN_MISSED_NATIVE_CANDIDATE");
  if(signal.side===0){counts[signal.reason]=(counts[signal.reason]??0)+1;decisions.push({decisionTs:t,status:"NO_ENTRY",reason:signal.reason,occupied});continue;}
  assert.equal(signal.referenceTs,t);assert.equal(signal.dataCutoffTs,t-H);
  assert.ok(required.includes(signal.symbol as typeof required[number]));
  const exit=model({decisionTs:t,signal});
  const isFilledModel=exit.status==="MODELED_EXIT_NOT_FILL";
  if(!occupied){if(isFilledModel){assert.ok(exit.exitTs!>exit.modelEntryTs!);occupiedUntil=exit.exitTs!;}else if(exit.entryPrice!==undefined){slotUnresolved=true;}}
  counts[exit.status]=(counts[exit.status]??0)+1;
  decisions.push({decisionTs:t,status:exit.status,signal,exit,admission:occupied?"OCCUPIED":"MODEL_CANDIDATE_WHEN_IDLE"});
 }
 const records=decisions.slice(beginIndex);assert.equal(records.length,(finish-begin)/H);
 writeFileSync(path,JSON.stringify({begin,finish,records,counts,occupiedUntil,slotUnresolved,parityChecks,orderAuthority:false,fullNativeBt:false})+"\n",{flag:"wx"});
 console.log("MONTH_COMPLETE",reg[0],new Date(begin).toISOString(),records.length,parityChecks,JSON.stringify(counts));
 }
 assert.equal(decisions.length,8760);
 rows.push({regime:reg[0],seed:202611272401,counts,decisions,parityChecks});
 writeFileSync(output+"."+reg[0]+".checkpoint.json",JSON.stringify(rows.at(-1),null,2)+"\n",{flag:"wx"});
 console.log(reg[0],JSON.stringify(counts));
}
const pins=Object.fromEntries(["scripts/research/gpt03-q102-common-model.ts","scripts/research/stable4-q102-artificial-continuous.ts","scripts/research/stable4-adopted-artificial-entry-observations.ts","scripts/stable4-q102-selected-native-exit-model-v2.ts","lib/disdex-quality102-causal-v4-signal.ts","lib/disdex-quality102-causal-v1-signal.ts","scripts/research/stable4-q102-offline-cache-build.py","scripts/research/stable4-q102-offline-cache-generated/v1.ts","scripts/research/stable4-q102-offline-cache-generated/v4.ts","scripts/research/gpt03-peer-q102-cache/v1.ts","scripts/research/gpt03-peer-q102-cache/v4.ts","lib/disdex-quality102-adopted-exit-policy.ts","lib/disdex-exit-overlay-contract.ts"].map(p=>[p,createHash("sha256").update(readFileSync(p)).digest("hex")]));
writeFileSync(output,JSON.stringify({schema:"stable4-q102-artificial-continuous/v1",sourceCommit:pin,status:"Q102_COMMON_MARKET_ROLLING_225D_ANNUAL_SYNTHETIC_NECESSARY_SCREEN_MODEL",sourcePins:pins,rows,fullNativeBt:false,venueFillCertified:false,orderAuthority:false,limitations:["GPT03 SHA-pinned common evaluation tape and independent RANGE synthetic prehistory, exact configured 20-symbol universe and six common regimes, seed 202611272401; no evaluated OHLCV generated by this runner. Every selector receives exactly 5400 closed hourly bars. Cache canonicalizes the mathematically required 180d training+336h feature prefix; original rolling and growing native source compared on fixed monthly clocks. Native raw grid/S34 necessary-condition screen follows the pinned historical screening contract; full selector called on raw matches and parity clocks. Month checkpoints preserve continuous occupied state. No future bars enter decisions.","Research-only mechanically derived V4/V1 copy: exact monthly training prefix memoized by SHA256, untouched native source compared at selected clocks; existing delayed M5 exit model; the next M5 open is only a model price, not a venue fill. No signal backfill or same-slot overlaps. Unresolved model positions block subsequent entries.","No base sleeve or other runner occupancy, synthetic funding absent by design, no shared-wallet admission, liquidation or account MTM yet. End-of-study unresolved positions remain unresolved. Candidates saved independently from occupancy."]},null,2)+"\n",{flag:"wx"});
