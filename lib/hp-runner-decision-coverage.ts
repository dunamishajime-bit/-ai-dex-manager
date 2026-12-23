import type { RunnerLabel } from "./hp-operation-summary";
import { runnerDecisionLabel, type RunnerOrderObservation } from "./hp-order-availability";
export type DecisionCoverageStatus = "POSITION_HELD"|"HOLDING_UNVERIFIED"|"NO_SIGNAL"|"CANDIDATE"|"BLOCKED_CANDIDATE"|"PRECHECK_ONLY"|"BLOCKED_PRECHECK"|"STALE"|"LIVE_EVENT_FEED"|"UNAVAILABLE";
export type DecisionCoverage = { name:RunnerLabel; status:DecisionCoverageStatus; at:string|null; note:string; newOrdersAllowed:false|null };
export type MonitorDecisionEvidence = { matchesCurrent:boolean; monitorOnly:boolean; processActive:boolean; updatedAt?:number; monitorState?:Record<string,unknown>; };
export function classifyCurrentRunnerDecision(row: RunnerOrderObservation): DecisionCoverage {
  const status: DecisionCoverageStatus = row.decision === "NO_SIGNAL" ? "NO_SIGNAL"
    : row.decision === "POSITION_HELD" || row.decision === "HOLDING_UNVERIFIED" ? row.decision
    : row.decision === "MARKET_CLOSED" ? "PRECHECK_ONLY"
    : row.decision === "BLOCKED" ? "BLOCKED_PRECHECK"
    : row.decision === "STALE" ? "STALE"
    : row.decision === "REPORTED" ? "LIVE_EVENT_FEED" : "UNAVAILABLE";
  return { name: row.name, status, note: runnerDecisionLabel(row),
    at: row.tickAt === null ? null : new Date(row.tickAt).toISOString(), newOrdersAllowed: null };
}
const record=(x:unknown):Record<string,unknown>|null=>x&&typeof x==="object"&&!Array.isArray(x)?x as Record<string,unknown>:null;
export function classifyMonitorDecision(name:RunnerLabel,obs:MonitorDecisionEvidence|null,now=Date.now()):DecisionCoverage{
 const base={name,at:null,newOrdersAllowed:obs?.monitorOnly?false as const:null};
 const out=(status:DecisionCoverageStatus,note:string,at:string|null=null):DecisionCoverage=>({...base,status,note,at});
 if(!obs||!obs.processActive)return out("UNAVAILABLE","実Runner未照合");
 if(!obs.monitorOnly)return out("UNAVAILABLE","判定記録未照合");
 if(!obs.matchesCurrent||typeof obs.updatedAt!=="number"||obs.updatedAt>now+60_000||now-obs.updatedAt>300_000)return out("STALE","現行の判定証跡が古いか未取得");
 const at=new Date(obs.updatedAt).toISOString(),d=obs.monitorState;
 if(!d)return out("UNAVAILABLE","判定証跡未取得",at);
 if(name==="V52"||name==="Q102")return out("PRECHECK_ONLY","接続・建玉確認のみ。発火判定未実施",at);
 if(name==="V4"){
  if(d.status==="blocked")return out("BLOCKED_PRECHECK","安全条件またはデータ取得で判定停止",at);
  return out("PRECHECK_ONLY","通貨別の発火・見送り記録未照合",at);
 }
 if(name==="PENGU"){
  const signal=record(d.signal);
  if(signal?.side===0)return out("NO_SIGNAL","発火条件不成立",at);
  if(signal&&(signal.side===1||signal.side===-1)&&typeof signal.referenceTs==="number")return out("CANDIDATE","監視候補あり・実発注なし",at);
  if(d.status==="shadow"&&d.message==="PENGU V8 base Long/Short conditions are not active.")return out("NO_SIGNAL","発火条件不成立",at);
  return out("PRECHECK_ONLY","監視稼働中・通貨別候補記録未取得",at);
 }
 if(name==="FET"){
  const signal=record(d.signal);
  if(d.signal===null&&d.blockReason==="NO_SIGNAL"&&d.eligible===false)return out("NO_SIGNAL","発火条件不成立",at);
  if(signal?.symbol==="FETUSDT"&&signal.side==="LONG"&&typeof signal.referenceTs==="number"){
   if(d.eligible===true)return out("CANDIDATE","監視候補あり・実発注なし",at);
   if(d.eligible===false)return out("BLOCKED_CANDIDATE","監視候補あり・注文条件不成立",at);
  }
  return out("UNAVAILABLE","監視判定の形式未照合",at);
 }
 // A shadow lastDecision is not a verified entry or fill. Only explicit native
 // decision evidence is allowed to assert that no candidate existed.
 const last=record(d.lastDecision);
 if(name==="IDLE"&&last?.accepted===false&&last.reason==="NO_GENERIC_IDLE_CANDIDATE")return out("NO_SIGNAL","発火条件不成立",at);
 if(name==="HYPE"&&last?.strategy==="HYPE_LONG"&&last.accepted===false&&last.reason==="TREND_ALIGNMENT_NOT_MET")return out("NO_SIGNAL","発火条件不成立",at);
 return out("PRECHECK_ONLY","監視判定の結果未照合",at);
}
