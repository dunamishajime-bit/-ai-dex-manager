import type { LivePortfolioSnapshot } from "@/hooks/useLivePortfolio";
import type { DecisionCoverage } from "./hp-runner-decision-coverage";
import type { OrderAvailability } from "./hp-order-availability";
export const RUNNERS = [
  ["v12", "V4"], ["v52", "V52"], ["pengu", "PENGU"], ["quality102", "Q102"],
  ["idle", "IDLE"], ["hype", "HYPE"], ["fet", "FET"],
] as const;
export type RunnerLabel = typeof RUNNERS[number][1];
export type RunnerHealth = "LIVE" | "MONITOR" | "STOPPED" | "UNKNOWN";
export type FlowEvent = { id: string; logic: RunnerLabel | "V12" | "手動決済" | "UNATTRIBUTED"; symbol: string; kind: "ENTRY_FILL" | "EXIT_FILL" | "SIGNAL" | "SKIPPED"; at: string; pnl: number | null; side: string | null; signalAt: string | null; reason: string | null; executionPriceUsd?: number | null };
export type PositionExitSchedule = { at: string; basis: "TIME_LIMIT" | "TRIGGERED" };
export type OwnerPosition = {logic:RunnerLabel;symbol:string;side:"LONG"|"SHORT";quantity:number;entryPrice:number;signalAt:string|null;entryAt:string|null;fillAt:string|null;exitSchedule?:PositionExitSchedule|null};
export type OperationSummary = {
  ok: true; checkedAt: string; historyAt: string | null;
  historyFresh: boolean;
  decisionCoverage: DecisionCoverage[];
  owners: OwnerPosition[];
  sharedHold: boolean | null;
  orderAvailability?: OrderAvailability;
  runners: { name: RunnerLabel; status: RunnerHealth }[];
  grossLimit: { total: number; crypto: number; stock: number } | null;
  todayPnl: number | null; todayProfit: number | null; todayLoss: number | null;
  todayWins: number | null; todayLosses: number | null;
  totals: { pnl: number; wins: number; losses: number; exitCount: number; funding: number; fees: number } | null;
  assetSeries: { at: string; value: number }[];
  seriesBasis: string | null;
  events: FlowEvent[];
  /** Mixed home feed; keep unowned fills out of the runner activity/flow projection. */
  homeEvents?: FlowEvent[];
  slots: { name: RunnerLabel; used: number | null; max: number | null }[];
};
export function jstTime(at: string | number | null | undefined) {
  if (at == null || !Number.isFinite(new Date(at).getTime())) return "未取得";
  return new Intl.DateTimeFormat("ja-JP",{timeZone:"Asia/Tokyo",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(new Date(at));
}
export function jstDay(at: string | number) {
  if (!Number.isFinite(new Date(at).getTime())) return "";
  return new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Tokyo",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(at));
}
export function runnerLabel(id: string, logic: string): FlowEvent["logic"] {
  // Do not relabel legacy V12 history as V4.
  const upper=id.toUpperCase();
  if (/^V12_V4(?:$|[_-])|^V4(?:$|[_-])/.test(upper)) return "V4";
  if (/^IDLE(?:$|[_-])/.test(upper)) return "IDLE";
  if (/^HYPE(?:$|[_-])/.test(upper)) return "HYPE";
  if (logic==="V12") return "V12";
  return RUNNERS.find(([,name])=>name===logic)?.[1] ?? "UNATTRIBUTED";
}

export function matchPositionOwner(owners:OwnerPosition[],position:{symbol:string;side:string;quantity:number;entryPrice:number}):OwnerPosition|null{
  if(!Number.isFinite(position.quantity)||position.quantity<=0||!Number.isFinite(position.entryPrice)||position.entryPrice<=0)return null;
  const possible=owners.filter(p=>p.symbol===position.symbol&&p.side===position.side);
  if(possible.length!==1)return null;
  const p=possible[0];
  return Math.abs(p.quantity-position.quantity)<=Math.max(1e-8,position.quantity*1e-7)&&Math.abs(p.entryPrice-position.entryPrice)<=position.entryPrice*1e-5?p:null;
}

export function confirmedSlotUsage(
  name: RunnerLabel,
  ledgerUsage: number | null | undefined,
  matches: readonly (OwnerPosition | null)[] | null,
  positionSource: LivePortfolioSnapshot["positionSource"] | undefined,
): number | null {
  if (name === "V4" && positionSource !== "POSITION_RISK" && positionSource !== "ACCOUNT_SNAPSHOT") return null;
  if (ledgerUsage == null || !matches || matches.some(owner => owner === null)) return null;
  return matches.filter(owner => owner?.logic === name).length === ledgerUsage ? ledgerUsage : null;
}

export function mergeRecentOperationEvents(history: readonly FlowEvent[], observations: readonly FlowEvent[]) {
  const events = new Map(history.map(event => [event.id, event]));
  for (const event of observations) {
    if (!events.has(event.id)) events.set(event.id, event);
  }
  return [...events.values()].sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, 40);
}

/** Exchange order side and position direction differ on a close. Local V4 fallback already has position direction. */
export function confirmedFillDirection(event: Pick<FlowEvent, "kind" | "side">): "LONG" | "SHORT" | null {
  if (event.kind !== "ENTRY_FILL" && event.kind !== "EXIT_FILL") return null;
  if (event.side === "LONG" || event.side === "SHORT") return event.side;
  if (event.side !== "BUY" && event.side !== "SELL") return null;
  return (event.side === "BUY") === (event.kind === "ENTRY_FILL") ? "LONG" : "SHORT";
}

export function operationMotion(kind:FlowEvent["kind"],logic:FlowEvent["logic"],pnl:number|null){
 const idx=RUNNERS.findIndex(([,name])=>name===logic);
 const y=idx<0?132:30+idx*34;
 const dy=Math.abs(y-132);
 const afterFilter=`M 112 132 H 165 V ${y} H 296 H 333 V 132 H 447`;
 const branched=(kind==="SIGNAL"||kind==="SKIPPED")&&idx>=0;
 let path="",distance=0,tagAfter=0;
 if(branched){
  path=afterFilter+(kind==="SKIPPED"?" V 282":"");
  distance=335+2*dy+(kind==="SKIPPED"?150:0);
  tagAfter=184+dy;
 } else if(kind==="ENTRY_FILL"){path="M 494 132 H 635 V 282";distance=291;}
 else if(kind==="EXIT_FILL"&&pnl!==null){const exitY=pnl>=0?83:181;path=`M 635 282 V 132 H 746 V ${exitY} H 856`;distance=371+Math.abs(exitY-132);}
 return {path,seconds:distance/100,tagFraction:distance?tagAfter/distance:0};
}
