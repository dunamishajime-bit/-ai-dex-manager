/** Offline adopted-source entry bridge. Does not price fills, execute, or grant authority. */
import {buildPenguDualLsV2Signal,type PenguDualLsV2History,type PenguDualLsV2SignalOptions} from "./pengu-dual-ls-v2";
import {selectAdoptedP91Candidate} from "./pengu-adopted-p91";
import {closedRows,nativeBinanceTimes,reconstructP91Inputs,type Raw,type P91Raw} from "./stable4-public-market-reconstruction";
import {buildQuality102CausalV4Signal} from "./disdex-quality102-causal-v4-signal";
import type {Quality102CausalV1SignalInput} from "./disdex-quality102-causal-v1-signal";
import type {Quality102Candle} from "./disdex-quality102-causal-pipeline";

const H=3600000,M=300000,W=1344;
const sha=/^[a-f0-9]{40}$/;
type Runner="PENGU"|"Q102";
type EntryReview={runner:Runner;status:"BLOCKED_SOURCE"|"NO_ENTRY"|"MODEL_ENTRY_CANDIDATE";reason:string;sourceReleaseSha:string;decisionTs:number;sourceCutoffTs:number|null;symbol:string|null;side:-1|0|1;gross:number;route:string|null;modelEntryEarliestTs:number|null;orderAuthority:false;venueFillCertified:false;portfolioReplayComplete:false};
const blocked=(runner:Runner,sourceReleaseSha:string,decisionTs:number,reason:string):EntryReview=>({runner,sourceReleaseSha,decisionTs,reason,status:"BLOCKED_SOURCE",sourceCutoffTs:null,symbol:null,side:0,gross:0,route:null,modelEntryEarliestTs:null,orderAuthority:false,venueFillCertified:false,portfolioReplayComplete:false});
function exactH1(raw:readonly Raw[],t:number){
 const rows=closedRows(raw,t);
 if(rows.length!==W||rows.some((r,i)=>r.openTime!==t-W*H+i*H))throw Error("P91_H1_GAP_OR_WRONG_WINDOW");
 return rows;
}
export function reviewAdoptedP91Offline(input:{sourceReleaseSha:string;asof:number;raw:P91Raw;funding:PenguDualLsV2History["penguFunding"];options:PenguDualLsV2SignalOptions;hasPosition:boolean;cooldownUntilTs:number}):EntryReview{
 const {sourceReleaseSha:pin,asof,raw}=input,t=Math.floor(asof/H)*H;
 const fail=(reason:string)=>blocked("PENGU",pin,asof,reason);
 if(!sha.test(pin)||!Number.isSafeInteger(asof)||t<=0||asof!==t+M)return fail("P91_REQUIRE_EXACT_CLOSED_M5_DECISION_CLOCK");
 if(typeof input.hasPosition!=="boolean"||!Number.isSafeInteger(input.cooldownUntilTs)||input.cooldownUntilTs<0||typeof input.options?.recoveryV8Enabled!=="boolean"||typeof input.options?.v64DynamicLongEnabled!=="boolean")return fail("P91_STATE_OR_MODE_UNVERIFIED");
 if(input.hasPosition)return fail("P91_EXISTING_POSITION_REQUIRES_NATIVE_EXIT_PATH");
 try{
  const ap=exactH1(raw.asterPengu,t),ab=exactH1(raw.asterBtc,t);
  exactH1(raw.binancePengu,t);exactH1(raw.binanceBtc,t);exactH1(raw.binanceEth,t);
  const bars=closedRows(raw.asterM5,asof,M);
  if(bars.length!==1||bars[0].openTime!==t)return fail("P91_CLOSED_M5_MISSING");
  if(!Array.isArray(input.funding)||input.funding.some(f=>!Number.isSafeInteger(f.fundingTime)||f.fundingTime>=t||!Number.isFinite(f.fundingRate)))return fail("P91_FUNDING_CLOCK_INVALID");
  const base=buildPenguDualLsV2Signal({pengu1h:ap,btc1h:ab,penguFunding:input.funding},undefined,asof,input.cooldownUntilTs,input.options);
  if(base.referenceTs!==t-H)return fail("P91_ASTER_BASE_CUTOFF_INVALID");
  const triggered=nativeBinanceTimes(raw.binancePengu,raw.binanceBtc,t).includes(t);
  const observation=triggered?reconstructP91Inputs(raw,[t],asof)[0]:undefined;
  const s=selectAdoptedP91Candidate(base,observation,asof,false,"SHADOW");
  if(s.side!==0&&(!s.entryVersion||!Number.isFinite(s.targetGross)||s.targetGross<=0))return fail("P91_NATIVE_ENTRY_INVALID");
  if(s.side!==0&&s.side!==1&&s.side!==-1)return fail("P91_SIDE_INVALID");
  // At +5m the confirmation bar is already closed; never fill at its prior open.
  return {...fail(s.reason),status:s.side===0?"NO_ENTRY":"MODEL_ENTRY_CANDIDATE",sourceCutoffTs:t-H,symbol:s.side===0?null:"PENGUUSDT",side:s.side,gross:s.targetGross,route:s.entryVersion??null,modelEntryEarliestTs:s.side===0?null:asof};
 }catch{return fail("P91_NATIVE_SOURCE_INPUT_OR_EVALUATION_FAILED");}
}
const validRows=(rows:readonly Quality102Candle[],t:number)=>Array.isArray(rows)&&rows.length>=181*24&&rows.every((b,i)=>Number.isSafeInteger(b.timestampMs)&&b.timestampMs===t-(rows.length-i)*H&&[b.open,b.high,b.low,b.close,b.quoteVolume,b.baseVolume].every(Number.isFinite)&&b.low>0&&b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close)&&b.quoteVolume>=0&&b.baseVolume>=0);
export function reviewAdoptedQ102Offline(input:Quality102CausalV1SignalInput&{sourceReleaseSha:string;requiredSymbols:readonly string[];highVolSymbols:readonly string[]}):EntryReview{
 const {sourceReleaseSha:pin,decisionTs:t,history,sleeveOccupancy:o}=input;
 const fail=(reason:string)=>blocked("Q102",pin,t,reason);
 if(!sha.test(pin)||!Number.isSafeInteger(t)||t<=0||t%H!==0)return fail("Q102_DECISION_CLOCK_INVALID");
 if(!o||[o.activePosition,o.unresolvedPendingEntry,o.basePositionActive].some(v=>typeof v!=="boolean"))return fail("Q102_OCCUPANCY_UNKNOWN");
 if(o.activePosition||o.unresolvedPendingEntry||o.basePositionActive)return {...fail("Q102_ONE_SLOT_OR_BASE_OCCUPIED"),status:"NO_ENTRY"};
 const required=input.requiredSymbols,highVol=input.highVolSymbols;
 if(!Array.isArray(required)||required.length<2||!required.includes("BTCUSDT")||new Set(required).size!==required.length||required.some(s=>! /^[A-Z0-9]+USDT$/.test(s))||!Array.isArray(highVol)||highVol.length===0||new Set(highVol).size!==highVol.length||highVol.some(s=>!required.includes(s)))return fail("Q102_UNIVERSE_INVALID");
 const names=Object.keys(history?.candlesBySymbol??{});
 const opens=history?.entryOpenBySymbol;
 if(names.length!==required.length||!required.every(s=>names.includes(s)&&validRows(history.candlesBySymbol[s],t))||!opens||Object.keys(opens).length!==required.length||!required.every(s=>opens[s]?.timestampMs===t&&Number.isFinite(opens[s].open)&&opens[s].open>0))return fail("Q102_CLOSED_HISTORY_OR_OPEN_UNAVAILABLE");
 try{
  const signal=buildQuality102CausalV4Signal({history,decisionTs:t,sleeveOccupancy:o},{highVolSymbols:highVol});
  if(signal.side===0)return {...fail(signal.reason),status:"NO_ENTRY",sourceCutoffTs:t-H};
  if(signal.referenceTs!==t||signal.dataCutoffTs!==t-H||!signal.symbol||!required.includes(signal.symbol)||!signal.family||!Number.isFinite(signal.requestedGross)||signal.requestedGross<=0)return fail("Q102_V4_SOURCE_IDENTITY_INVALID");
  return {...fail(signal.reason),status:"MODEL_ENTRY_CANDIDATE",sourceCutoffTs:t-H,symbol:signal.symbol,side:signal.side,gross:signal.requestedGross,route:signal.family+"|"+signal.symbol,modelEntryEarliestTs:t};
 }catch{return fail("Q102_V4_SOURCE_EVALUATION_FAILED");}
}
