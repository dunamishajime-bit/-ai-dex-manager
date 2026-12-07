import { createHash, randomUUID } from "node:crypto";
import { setImmediate } from "node:timers/promises";
import { buildV4LiveDecisionBatch, type V4VenueH1Bar } from "../v12-v4-live-candidate-builder";
import { attachV4NativeCoreCandidates } from "../v12-v4-core-candidate";
import { appendV4ClosedExitBars } from "../v12-v4-live-exit-feed";
import { applyProductionEvent, createProductionState, nativeEvidenceForProductionRoute, planProductionEntry,
  productionExitSpec, productionGross, type Event, type Leg, type State } from "../v12-v4-production-lifecycle";
import { cooldownAfterV4ShortInitialFill, desiredV4FourRuleStop, V4_LONG_TIME_STOP_INITIAL } from "../v12-v4-four-rule-policy";
import { protectiveLevels } from "../v12-x1-all";
import { INTEGRATED_PRODUCTION_RISK_POLICY as risk } from "../../config/integratedProductionRiskPolicy";
import { V12_V4_V2_CAPS } from "../v12-v4-v2-shadow";
import { HOUR, V4_NATIVE_MODEL, V4_SYMBOLS, parseV4Run, resolveV4Window, type V4Params, type V4Run, type V4Trade } from "./v4-workspace";
import { publicV4History, syntheticV4History, V4_H1_WARMUP, V4_M5, type V4History, type V4Funding } from "./v4-native-market";

export const V4_BT_RUNNER_SHA = "c23a63e8e89c9869869c42de1df0a90d9261b23b";
const DISPLAY_JPY_PER_USDT = 150;
const caps = { recovery:Math.min(V12_V4_V2_CAPS.recoveryFamilyGross,risk.v12DynamicAggregateGrossCap),
  v4:risk.v12DynamicAggregateGrossCap, crypto:risk.cryptoGrossCap,total:risk.totalGrossCap };
const ADMISSION_HOLD = new Set(["COOLDOWN","OPPOSITE_SYMBOL_ACTIVE","PREEMPT_CLOSE_FILL_REQUIRED",
  "RECOVERY_ROUTE_SLOT_OCCUPIED","MIN_LIFT_BLOCKED","V12_GROSS_CAP","RECOVERY_FAMILY_GROSS_CAP","CRYPTO_GROSS_CAP","TOTAL_GROSS_CAP"]);
async function outsideBacktest(): Promise<never> {
  throw Error("V4_BT_LIVE_ADAPTER_DISABLED");
}
const quantityModel: Parameters<typeof planProductionEntry>[1]["quantityNormalizer"] = {
  getAccountSnapshot:outsideBacktest,getPositions:outsideBacktest,getOpenOrders:outsideBacktest,
  getMarketQuote:outsideBacktest,executeMarket:outsideBacktest,reconcileOrder:outsideBacktest,
  normalizeMarketQuantity:async(symbol,quantity,price)=>({symbol,quantity,quantityText:String(quantity),
    notional:quantity*price,stepSize:1e-12,minQuantity:1e-12,maxQuantity:Number.MAX_VALUE,minNotional:5}),
};

export type V4Progress = { stage: "market" | "replay"; done: number; total: number };

export function nativeV4SnapshotAt(input: Record<string,V4VenueH1Bar[]>, at: number, opened = new Map<string,number>()) {
  const windows=Object.fromEntries(Object.entries(input).map(([symbol,rows])=>[symbol,
    rows.filter(bar=>bar.openTs+HOUR<=at).slice(-V4_H1_WARMUP)]));
  const base=buildV4LiveDecisionBatch(windows,at);
  if(base.decisionTs!==at || base.errors.length) throw Error(`V4判定を照合できません ${new Date(at).toISOString()} ${base.errors.join(",")}`);
  return attachV4NativeCoreCandidates(base,windows,opened);
}

const sign = (side: Leg["candidate"]["effectiveSide"]) => side==="LONG"?1:-1;

function residentStop(leg: Leg) {
  const fill=leg.entryNotional/leg.qty, side=leg.candidate.effectiveSide;
  const spec=productionExitSpec(leg.candidate.route);
  const policy=leg.fourRuleState && desiredV4FourRuleStop({route:leg.candidate.route,side,fill,state:leg.fourRuleState});
  if(policy!==undefined) return policy;
  if(spec.kind==="TIME") return fill*(1-sign(side)*V4_LONG_TIME_STOP_INITIAL);
  if(spec.kind==="ATR") return fill-sign(side)*spec.sl*leg.entryAtr!;
  return protectiveLevels(fill,leg.entryAtr!,side).initialStop;
}

export async function runNativeV4Backtest(params: V4Params, source: V4Run["source"], sha: string,
  onProgress: (progress: V4Progress)=>void, signal=AbortSignal.timeout(12*60_000), supplied?: V4History): Promise<V4Run> {
  if(sha!==V4_BT_RUNNER_SHA) throw Error("本番V4のSHAが照合済みの版と一致しません。");
  const {startAt,endAt}=resolveV4Window(params.endDate,params.months);
  if(source==="historical"&&endAt>Date.now()) throw Error("確定済みのUTC日付を選んでください。");
  const market=supplied??(source==="historical"?publicV4History(startAt,endAt,signal):syntheticV4History(params,startAt,endAt));
  const calendar=new Map<string,Map<number,V4VenueH1Bar>>();
  const candles:V4Run["candles"]={};
  const marketHash=createHash("sha256");
  onProgress({stage:"market",done:0,total:V4_SYMBOLS.length});
  for(const symbol of V4_SYMBOLS) {
    const history=await market.hourly(symbol,startAt-V4_H1_WARMUP*HOUR,endAt);
    marketHash.update(JSON.stringify([symbol,history]));
    const bars=history.slice(V4_H1_WARMUP);
    if(bars.length!==(endAt-startAt)/HOUR) throw Error(`H1の期間が不足しています ${symbol}`);
    calendar.set(symbol,new Map(bars.map(x=>[x.openTs,x])));
    candles[symbol]=bars.map(x=>({at:x.openTs+HOUR,open:x.open,high:x.high,low:x.low,close:x.close}));
    onProgress({stage:"market",done:calendar.size,total:V4_SYMBOLS.length});
  }

  const initial=params.initialJpy/DISPLAY_JPY_PER_USDT, fee=params.feeBps/10000, slip=params.slippageBps/10000;
  let cash=initial, dayEquity=initial, day=Math.floor(startAt/(24*HOUR)), dailyTripped=false;
  let state=createProductionState({equityUsd:initial,foreign:[],holdProtected:false});
  const openTrades=new Map<string,V4Trade>(), trades:V4Trade[]=[];
  const equity:V4Run["equity"]=[{at:startAt,value:params.initialJpy}];

  const marks:Record<string,number>={};

  function apply(event:Event) {
    state=applyProductionEvent(state,event);
    // The simulation uses full fills. Keep this chronological cursor and all
    // active legs/cooldowns, without repeatedly copying a year of past events.
    state.journal=state.journal.slice(-1);
  }

  function mark(at:number) {
    const value=Object.values(state.legs).reduce((n,leg)=>n+sign(leg.candidate.effectiveSide)*
      (leg.qty*marks[leg.candidate.symbol]-leg.entryNotional),cash);
    if(value>0) apply({type:"ACCOUNT_MARK",ts:at,eventId:`bt-mark:${at}`,equityUsd:value,prices:marks});
    return value;
  }

  function exit(leg:Leg, at:number, raw:number, reason:string) {
    const price=raw*(1-sign(leg.candidate.effectiveSide)*slip), exitFee=leg.qty*price*fee;
    const cooldown=cooldownAfterV4ShortInitialFill({side:leg.candidate.effectiveSide,reason,actualFillTs:at});
    apply({type:"EXIT_REQUEST",ts:at,eventId:`bt-exit:${leg.id}`,id:leg.id,qty:leg.qty});
    apply({type:"EXIT_FILL",ts:at,eventId:`bt-close:${leg.id}`,id:leg.id,qty:leg.qty,price,feeUsd:exitFee,
      cooldownUntil:cooldown??at,cooldownKey:cooldown===undefined?undefined:`${leg.candidate.symbol}:SHORT`,actualFillTs:at});
    const closed=state.legs[leg.id], trade=openTrades.get(leg.id)!;
    trade.exitAt=at; trade.exitReason=reason;
    trade.feeJpy=closed.feesUsd*DISPLAY_JPY_PER_USDT;
    trade.netJpy=(closed.realizedUsd+closed.fundingUsd-closed.feesUsd)*DISPLAY_JPY_PER_USDT;
    cash+=closed.realizedUsd-exitFee;
    delete state.legs[leg.id];
    openTrades.delete(leg.id);
  }

  async function closeHour(at:number) {
    const from=at-HOUR, feeds=new Map<string,{trades:V4VenueH1Bar[]; marks:Map<number,V4VenueH1Bar>; funding:V4Funding[]}>();
    for(const id of openTrades.keys()) {
      const symbol=state.legs[id].candidate.symbol;
      if(feeds.has(symbol)) continue;
      const bars=await market.minutes(symbol,from,at);
      const prices=await market.marks(symbol,from,at);
      const funding=(await market.funding(symbol)).filter(row=>row.at>from&&row.at<=at);
      if(bars.length!==12||bars.some((bar,i)=>bar.openTs!==from+i*V4_M5)) {
        throw Error(`M5の保護決済に必要なデータ欠損 ${symbol} ${new Date(from).toISOString()}`);
      }
      marketHash.update(JSON.stringify([symbol,bars,prices,funding]));
      feeds.set(symbol,{trades:bars,marks:new Map(prices.map(bar=>[bar.openTs,bar])),funding});
    }
    for(let offset=0;offset<12;offset++){
      for(const id of openTrades.keys()) {
        const leg=state.legs[id], feed=feeds.get(leg.candidate.symbol)!;
        const bar=feed.trades[offset], trigger=feed.marks.get(bar.openTs);
        if(!trigger) throw Error(`市場データ欠損 ${leg.candidate.symbol} 5分マーク価格 ${new Date(bar.openTs).toISOString()}`);
        const long=leg.candidate.effectiveSide==="LONG", stop=residentStop(leg);
        const observedAt=bar.openTs+V4_M5;
        for(const row of feed.funding) {
          if(row.at<=bar.openTs||row.at>observedAt) continue;
          const amount=-sign(leg.candidate.effectiveSide)*leg.qty*trigger.close*row.rate;
          apply({type:"FUNDING",ts:observedAt,eventId:`bt-funding:${id}:${row.at}`,id,amountUsd:amount});
          cash+=amount;
        }
        if(long?trigger.low<=stop:trigger.high>=stop) {
          exit(leg,observedAt,long?Math.min(stop,bar.open):Math.max(stop,bar.open),"RESIDENT_STOP");
          continue;
        }
        apply({type:"M5_POLICY_BAR",ts:observedAt,eventId:`bt-m5:${id}:${bar.openTs}`,id,bar:{...bar,observedAt}});
        const planned=state.legs[id].plannedExit;
        if(planned) exit(state.legs[id],observedAt,planned.price,planned.reason);
      }
    }
    if(at===endAt) return;
    for(const id of openTrades.keys()) {
      const hours=calendar.get(state.legs[id].candidate.symbol)!;
      const next=hours.get(at), bar=hours.get(from)!;
      state=appendV4ClosedExitBars(state,id,{closed:[bar],nextOpen:next&&{ts:at,price:next.open}},at);
      const last=state.legs[id], planned=last.plannedExit;
      if(planned) exit(last,at,planned.price,planned.reason);
    }
  }
  async function considerEntries(at:number, value:number) {
    const opened=new Map(V4_SYMBOLS.map(symbol=>[`${symbol.slice(0,-4)}|${at}`,calendar.get(symbol)!.get(at)!.open]));
    const snapshot=nativeV4SnapshotAt(await market.decisionWindows(at),at,opened);
    // The live engine ranks candidates before attempting admission; a cap or
    // cooldown on the selected row does not silently select a lower one.
    const eligible=snapshot.candidates.filter(c=>c.eligibleEntryTs===at);
    for(const c of eligible) {
      const trade:V4Trade={id:`e${trades.length+1}`,symbol:c.symbol,side:c.effectiveSide,firedAt:at,
        filledAt:null,exitAt:null,reason:c.route,exitReason:null,feeJpy:null,netJpy:null};
      trades.push(trade);
      if(c!==eligible[0]) {trade.reason+=" / PRIORITY"; continue;}
      const scopedGross=productionGross(state), add=c.requestedGross;
      if(value<=0||dailyTripped||state.maxDrawdown>=.30) {trade.reason+=" / DD_OR_DAILY_RISK"; continue;}
      const worst=Math.max(add,5/value);
      if(scopedGross.v12+worst>caps.v4||scopedGross.crypto+worst>caps.crypto||scopedGross.total+worst>caps.total||
          c.family.startsWith("RECOVERY_")&&scopedGross.recovery+worst>caps.recovery) {trade.reason+=" / GROSS"; continue;}
      const key=[c.symbol,c.route,c.effectiveSide,c.eligibleEntryTs].join("|");
      const fill=calendar.get(c.symbol)!.get(at)!.open*(1+sign(c.effectiveSide)*slip);
      let plan;
      try {
        plan=await planProductionEntry(state,{candidate:c,ts:at,eventId:`bt-reserve:${trade.id}`,referencePrice:fill,
          minimumOrderNotionalUsd:5,entryAtr:snapshot.entryAtrByCandidate[key],
          nativeExitEvidence:nativeEvidenceForProductionRoute(c.route),
          quantityNormalizer:quantityModel});
      } catch(error) {
        if(!(error instanceof Error)||!ADMISSION_HOLD.has(error.message)) throw error;
        trade.reason+=" / "+error.message;
        continue;
      }
      const leg=plan.leg, size=leg.requestedQty, entryFee=size*fill*fee;
      apply(plan);
      apply({type:"ENTRY_FILL",ts:at,eventId:`bt-fill:${trade.id}`,id:leg.id,qty:size,price:fill,feeUsd:entryFee});
      apply({type:"ENTRY_TERMINAL",ts:at,eventId:`bt-terminal:${trade.id}`,id:leg.id});
      trade.filledAt=at;
      openTrades.set(leg.id,trade);
      cash-=entryFee;
    }
  }

  for(let at=startAt;at<=endAt;at+=HOUR) {
    signal.throwIfAborted();
    if(at>startAt) await closeHour(at);
    for(const symbol of V4_SYMBOLS) marks[symbol]=at===startAt ? calendar.get(symbol)!.get(at)!.open : calendar.get(symbol)!.get(at-HOUR)!.close;
    const value=mark(at);
    const today=Math.floor(at/(24*HOUR));
    if(today!==day){day=today;dayEquity=value;dailyTripped=false;}
    dailyTripped ||= value<=dayEquity*(1-risk.cryptoDailyLossPct/100);
    if(at>startAt) equity.push({at,value:value*DISPLAY_JPY_PER_USDT});
    if(at<endAt&&at%(2*HOUR)===0) await considerEntries(at,value);
    if((at-startAt)%(8*HOUR)===0){
      onProgress({stage:"replay",done:(at-startAt)/HOUR,total:(endAt-startAt)/HOUR});
      await setImmediate();
    }
  }

  const model={engine:V4_NATIVE_MODEL,sha,caps,params,dailyLimit:risk.cryptoDailyLossPct,drawdownLimit:.30,
    displayJpyPerUsdt:DISPLAY_JPY_PER_USDT,marketSha256:marketHash.digest("hex")};
  return parseV4Run({...params,startAt,endAt,id:randomUUID(),schema:"disdex-v4-bt-run/v1",source,version:sha,engine:V4_NATIVE_MODEL,
    dataRef:market.dataRef,configDigest:createHash("sha256").update(JSON.stringify(model)).digest("hex"),symbols:V4_SYMBOLS,candles,trades,equity});
}
