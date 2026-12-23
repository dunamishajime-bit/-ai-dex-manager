import { lstat, readFile } from "node:fs/promises";
import { isAbsolute } from "node:path";
import type { CurrentProductionRuntime } from "@/lib/server/current-production-runtime";
import type { FlowEvent, OwnerPosition, PositionExitSchedule, RunnerLabel } from "@/lib/hp-operation-summary";
import { RUNNERS } from "@/lib/hp-operation-summary";
import { HOUR, productionExitSpec } from "@/lib/v12-v4-production-lifecycle";
import type { OfficialHistoryFill } from "@/lib/aster-official-history-snapshot";
import type { RunnerOrderObservation } from "@/lib/hp-order-availability";
import { loadPinnedDisplayObservation } from "./pinned-runtime-display";
import { V4_HP_TICK_MAX_AGE_MS } from "./hp-runner-order-observation";
type Obj=Record<string,unknown>;
const obj=(x:unknown):Obj|null=>x&&typeof x==="object"&&!Array.isArray(x)?x as Obj:null;
const arr=(x:unknown):Obj[]|null=>Array.isArray(x)&&x.every(v=>obj(v)!==null)?x as Obj[]:null;
const positive=(x:unknown):x is number=>typeof x==="number"&&Number.isFinite(x)&&x>0;
const date=(x:unknown,now:number)=>positive(x)&&x<=now+60_000&&x>=Date.UTC(2020,0,1)?new Date(x).toISOString():null;
const side=(x:unknown):OwnerPosition["side"]|null=>x===1||x==="LONG"||x==="BUY"?"LONG":x===-1||x==="SHORT"||x==="SELL"?"SHORT":null;
const symbol=(x:unknown)=>typeof x==="string"&&/^[A-Z0-9_]{2,32}$/.test(x)?x.endsWith("USDT")?x:x+"USDT":null;
const source=(configured:string|undefined,defaultPath:string)=>configured?.trim()||defaultPath;
const sources={
 v12:()=>source(process.env.V12_V4_EXECUTION_STORE_PATH,"/var/lib/disdex/v12-v4/orders.json"),
 v52:()=>source(process.env.V52_ASTER_ONLY_STATE_PATH||process.env.DISDEX_V52_ASTER_ONLY_STATE_PATH,"/var/lib/disdex/v52-aster-only/runner-live.json"),
 pengu:()=>source(process.env.PENGU_DUAL_LS_V2_STATE_PATH,"/var/lib/disdex/pengu-dual-ls-v2/runner-live.json"),
 quality102:()=>source(process.env.QUALITY102_CAUSAL_V1_STATE_PATH,"/var/lib/disdex/quality102-causal-v1/state.json"),
 idle:()=>source(process.env.DISDEX_IDLE_PRIORITY_STATE_PATH,"/var/lib/disdex/idle-priority/state.json"),
 hype:()=>source(process.env.DISDEX_HYPE_ZEC_STATE_PATH,"/var/lib/disdex/hype-zec-long/runner.json"),
 fet:()=>source(process.env.FET_BRK48_RESIDUAL_STATE_PATH||process.env.FET_BRK48_STATE_PATH,"/var/lib/disdex/fet-brk48-residual/state.json"),
};
async function read(path:string){
 if(!isAbsolute(path))return null;
 try{const st=await lstat(path);if(!st.isFile()||st.isSymbolicLink()||st.size>8*1024*1024)return null;
 return obj(JSON.parse(await readFile(path,"utf8")));}catch{return null;}
}
function v4ExitSchedule(leg: Obj, route: unknown, now: number): PositionExitSchedule | null {
  if (!positive(leg.entryTs) || leg.entryTs % HOUR !== 0 || !date(leg.entryTs, now)) return null;
  if (leg.plannedExit != null) {
    const exitTs = obj(leg.plannedExit)?.exitTs;
    if (!positive(exitTs) || exitTs <= leg.entryTs || exitTs > now) return null;
    return { at: new Date(exitTs).toISOString(), basis: "TRIGGERED" };
  }
  if (leg.status !== "OPEN" || typeof route !== "string") return null;
  try {
    const { hours } = productionExitSpec(route);
    if (!positive(hours)) return null;
    return { at: new Date(leg.entryTs + hours * HOUR).toISOString(), basis: "TIME_LIMIT" };
  } catch {
    return null;
  }
}
function position(name:RunnerLabel,p:Obj,now:number):OwnerPosition|null{
 const s=symbol(name==="PENGU"?"PENGUUSDT":p.symbol),d=side(p.asterOpenSide??p.side);
 const q=p.asterQty??p.quantity,price=p.asterEntryPrice??p.entryPrice;
 if(!s||!d||!positive(q)||!positive(price))return null;
 return {logic:name,symbol:s,side:d,quantity:q,entryPrice:price,signalAt:date(p.signalTs,now),entryAt:date(p.openedAt??p.entryTs,now),fillAt:null};
}
function event(logic:RunnerLabel,s:unknown,d:unknown,at:unknown,ref:unknown,kind:"SIGNAL"|"SKIPPED",reason:string|null,now:number):FlowEvent|null{
 const sym=symbol(s),time=date(at,now),signalAt=date(ref,now);
 if(!sym||!time||now-Date.parse(time)>24*3600_000)return null;
 return {id:[logic,sym,kind,signalAt??time].join(":"),logic,symbol:sym,kind,at:time,pnl:null,side:side(d),signalAt,reason};
}
function reasonCategory(x:unknown):string|null{
 if(typeof x!=="string")return null;
 if(/MARGIN|RISK|KILL_SWITCH|DRAWDOWN|DD/.test(x))return "リスク制限";
 if(/CAPACITY|GROSS|BASELINE_OPEN_OR_PENDING|BASELINE_ADMISSION_BLOCKED|SLOT/.test(x))return "保有枠・資金制限";
 if(/QUANTITY|NOTIONAL|LOT/.test(x))return "注文数量・取引所制限";
 if(/LOCK|COOLDOWN/.test(x))return "待機制限";
 return null;
}
function venueId(value: unknown): string | null {
  if (typeof value === "number" && Number.isSafeInteger(value) && value > 0) return String(value);
  return typeof value === "string" && /^[1-9]\d*$/.test(value) ? value : null;
}

function confirmedV4Entries(legs: Obj, journal: Obj[], intents: Obj, fills: readonly OfficialHistoryFill[]) {
  const ordersByLeg = new Map<string, Set<string>>();
  function rememberOrder(legId: unknown, orderId: unknown) {
    const id = venueId(orderId);
    if (typeof legId !== "string" || !Object.hasOwn(legs, legId) || !id) return;
    const orders = ordersByLeg.get(legId) ?? new Set<string>();
    orders.add(id);
    ordersByLeg.set(legId, orders);
  }

  for (const raw of Object.values(intents)) {
    const intent = obj(raw);
    if (intent?.action === "ENTRY" && (intent.stage === "ACKNOWLEDGED" || intent.stage === "TERMINAL")) {
      rememberOrder(intent.legId, intent.venueOrderId);
    }
  }
  const entriesByFill = new Map<string, Obj | null>();
  const entryCounts = new Map<string, number>();
  for (const entry of journal) {
    if (typeof entry.id !== "string" || typeof entry.eventId !== "string") continue;
    if (entry.type === "ENTRY_TERMINAL") {
      const candidate = obj(obj(legs[entry.id])?.candidate);
      if (typeof candidate?.symbol === "string") {
        const prefix = "venue-terminal:" + candidate.symbol + ":";
        if (entry.eventId.startsWith(prefix)) rememberOrder(entry.id, entry.eventId.slice(prefix.length));
      }
    }
    if (entry.type === "ENTRY_FILL" && entry.eventId.startsWith("venue-trade:")) {
      const key = entry.eventId.slice("venue-trade:".length);
      entriesByFill.set(key, entriesByFill.has(key) ? null : entry);
      entryCounts.set(entry.id, (entryCounts.get(entry.id) ?? 0) + 1);
    }
  }
  const legsByOrder = new Map<string, number>();
  for (const [legId, orders] of ordersByLeg) {
    const candidate = obj(obj(legs[legId])?.candidate);
    if (typeof candidate?.symbol !== "string") continue;
    for (const id of orders) {
      const key = candidate.symbol + ":" + id;
      legsByOrder.set(key, (legsByOrder.get(key) ?? 0) + 1);
    }
  }
  const events: FlowEvent[] = [];
  const timesByLeg = new Map<string, string[]>();
  const seen = new Set<string>();
  for (const fill of fills) {
    const key = fill.symbol + ":" + fill.id;
    const entry = entriesByFill.get(key);
    const legId = entry?.id;
    if (!entry || typeof legId !== "string" || seen.has(key)) continue;
    const candidate = obj(obj(legs[legId])?.candidate);
    const direction = candidate?.effectiveSide;
    if (candidate?.symbol !== fill.symbol || (direction !== "LONG" && direction !== "SHORT")
      || fill.side !== (direction === "LONG" ? "BUY" : "SELL")
      || (fill.positionSide !== "BOTH" && fill.positionSide !== direction)
      || !fill.orderId || ordersByLeg.get(legId)?.size !== 1 || !ordersByLeg.get(legId)?.has(fill.orderId)
      || legsByOrder.get(fill.symbol + ":" + fill.orderId) !== 1
      || !positive(entry.qty) || entry.qty !== fill.quantity) continue;
    seen.add(key);
    const times = timesByLeg.get(legId) ?? [];
    times.push(fill.executedAt);
    timesByLeg.set(legId, times);
    events.push({
      id: key, logic: "V4", symbol: fill.symbol, side: direction, kind: "ENTRY_FILL",
      at: fill.executedAt, pnl: null, signalAt: null, reason: null, executionPriceUsd: fill.price,
    });
  }
  return { events, timesByLeg, entryCounts };
}

export async function loadOperationOwners(
  rt: CurrentProductionRuntime | null,
  options: { now?: number; v4Observation?: RunnerOrderObservation; officialFills?: readonly OfficialHistoryFill[] } = {},
) {
 const { now = Date.now(), v4Observation, officialFills = [] } = options;
 const owners:OwnerPosition[]=[],events:FlowEvent[]=[];
 const slots:{name:RunnerLabel;used:number|null;max:number|null}[]=RUNNERS.map(([,name])=>({name,used:null,max:null}));
 if(!rt)return {owners,events,slots};
 await Promise.all(RUNNERS.map(async ([key,name],i)=>{
  const u=rt.runtimeLineage.units[key];
  if (key==="quality102" && u?.safetyState==="POSITION_HELD") {
   // Recheck the same pinned assessment. Never promote the old state timestamp
   // to a heartbeat or depend on entry permission while its single slot is full.
   const current=await loadPinnedDisplayObservation("QUALITY102_CAUSAL_V1",now).catch(()=>null);
   if (!current?.matchesCurrent || current.safetyState!=="POSITION_HELD" || !current.monitorState
     || current.runtimeSha!==rt.productionReleaseShas.quality102 || current.mainPid!==u.mainPid
     || current.updatedAt!==u.updatedAt) return;
   const holding=position(name,current.monitorState,now);
   if (holding) { owners.push(holding); slots[i]={name,used:1,max:1}; }
   return;
  }
  // Owner state must match its independently pinned runner. Shadow evidence never proves a real holding.
  if(key!=="v12"&&(!u?.matchesCurrent||!u.processActive||u.monitorOnly||u.liveEnabled!==true||!positive(u.updatedAt)||now-u.updatedAt>6*3600_000||u.updatedAt>now+60_000))return;
  const raw=await read(sources[key]());if(!raw)return;
  const sha=key==="v12"?raw.releaseSha:raw.runtimeCommitSha??raw.runtimeSha??raw.releaseSha;
  if(sha!==rt.productionReleaseShas[key])return;
  if(key!=="v12"&&(!positive(raw.updatedAt)||now-raw.updatedAt>6*3600_000||raw.updatedAt>now+60_000))return;
  let rows:Obj[]|null=null,max:number|null=null;
  if(key==="v12"){
   const state=obj(raw.state),legs=obj(state?.legs),journal=arr(state?.journal),intents=obj(raw.intents);
   if(raw.schema!==2||!legs||!journal||!intents)return;
   const verified = confirmedV4Entries(legs, journal, intents, officialFills);
   events.push(...verified.events);

   // The HP observer already checks the pinned unit and its cgroup. The Node
   // child writing diagnostics can legitimately differ from systemd's MainPID.
   const tickAt = v4Observation?.tickAt;
   if (!u?.processActive || u.monitorOnly || v4Observation?.name !== "V4"
     || v4Observation.process !== "RUNNING" || v4Observation.sourceSha !== sha
     || v4Observation.decision === "UNKNOWN" || v4Observation.decision === "STALE"
     || !positive(tickAt) || tickAt > now || now - tickAt > V4_HP_TICK_MAX_AGE_MS) return;

   const holdings: OwnerPosition[] = [];
   for (const [legId, value] of Object.entries(legs)) {
    const leg = obj(value);
    if (!leg || leg.id !== legId) return;
    if (leg.status === "CLOSED" || leg.status === "CANCELLED" || (leg.status === "PENDING_ENTRY" && leg.qty === 0)) continue;
    if (!["OPEN", "PENDING_EXIT", "PENDING_ENTRY"].includes(String(leg.status)) || !positive(leg.qty) || !positive(leg.entryNotional)) return;
    const candidate = obj(leg.candidate);
    const sym = symbol(candidate?.symbol), direction = side(candidate?.effectiveSide);
    if (!candidate || !sym || !direction) return;
    const times = verified.timesByLeg.get(legId);
    holdings.push({
      logic: name, symbol: sym, side: direction, quantity: leg.qty, entryPrice: leg.entryNotional / leg.qty,
      signalAt: date(candidate.eligibleEntryTs, now), entryAt: date(leg.entryTs, now),
      fillAt: times?.length && times.length === verified.entryCounts.get(legId) ? times.sort()[0] : null,
      exitSchedule: v4ExitSchedule(leg, candidate.route, now),
    });
   }
   owners.push(...holdings);
   const distinct = new Set(holdings.map(p => p.symbol + ":" + p.side));
   if (distinct.size === holdings.length) slots[i].used = holdings.length;
   for(const v of Object.values(intents)){
    const intent=obj(v),leg=obj(intent?legs[String(intent.legId)]:null),c=obj(leg?.candidate);
    if(intent?.action!=="ENTRY"||!c)continue;
    const e=event(name,c.symbol,c.effectiveSide,intent.createdAt,c.eligibleEntryTs,"SIGNAL",null,now);if(e)events.push(e);
   }
   return;
  }
  if(key==="pengu"&&raw.version===2&&raw.strategyId==="PENGU_DUAL_LS_V2_FINAL"&&raw.mode==="LIVE"){rows=raw.position==null?[]:arr([raw.position]);max=1;}
  if(key==="quality102"&&raw.version===1&&raw.strategyId==="QUALITY102_CAUSAL_V1"&&raw.mode==="LIVE"){rows=raw.position==null?[]:arr([raw.position]);max=1;}
  if(key==="fet"&&raw.schema==="fet-brk48-residual-state/v1"&&raw.strategyId==="FET_BRK48_RESIDUAL"){rows=raw.position==null?[]:arr([raw.position]);max=1;}
  if(key==="idle"&&raw.schema==="disdex-idle-priority-state/v2")rows=arr(raw.positions);
  if(key==="hype"&&raw.schema==="disdex-hype-zec-long/v1"&&raw.mode==="LIVE"){rows=raw.positions==null?[]:arr(raw.positions);if(rows)rows=rows.filter(p=>p.strategy==="HYPE_LONG");max=1;}
  if(key==="v52"&&raw.mode==="LIVE"){const positions=obj(raw.positions);if(positions)rows=arr(Object.values(positions));}
  if(!rows)return;
  const normalized=rows.map(p=>position(name,p,now));
  if(normalized.some(p=>!p))return;
  owners.push(...normalized.filter((p):p is OwnerPosition=>p!==null));
  slots[i]={name,used:rows.length,max};
  const pending=obj(raw.pending);
  let e:FlowEvent|null=null;
  if(pending&&((key==="pengu"||key==="quality102")&&pending.reduceOnly===false||key==="fet"&&pending.action==="ENTRY"||key==="idle"&&pending.action==="ENTRY"||key==="hype"&&pending.action==="ENTRY"&&pending.strategy==="HYPE_LONG")){
   e=event(name,key==="pengu"?"PENGUUSDT":pending.symbol,pending.side??(key==="idle"?"SHORT":null),pending.createdAt,pending.signalTs??pending.referenceTs,"SIGNAL",null,now);
   if(e)events.push(e);
  }
  const decision=obj(raw.lastDecision);
  if(key==="hype"&&decision?.strategy==="HYPE_LONG"&&positive(decision.signalTs)&&!String(decision.reason).startsWith("EXIT:")){
   const category=reasonCategory(decision.reason);
   if(decision.accepted===true&&/SIGNAL_ACCEPTED|SIGNAL_READY/.test(String(decision.reason))||decision.accepted===false&&category){
    e=event(name,"HYPEUSDT","LONG",raw.lastDecisionTs,decision.signalTs,decision.accepted===true?"SIGNAL":"SKIPPED",decision.accepted===true?null:category,now);
    if(e)events.push(e);
   }
  }
  if(key==="idle"&&decision?.symbol&&decision.route&&decision.accepted===false&&!String(decision.reason).includes("UNPROTECTED_ENTRY")){
   const category=reasonCategory(decision.reason);
   if(category){e=event(name,decision.symbol,"SHORT",decision.decisionTs,null,"SKIPPED",category,now);if(e)events.push(e);}
  }
 }));
 return {owners,events,slots};
}
