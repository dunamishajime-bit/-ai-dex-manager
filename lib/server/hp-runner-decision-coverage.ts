import {loadReadOnlyRunnerPins} from "./read-only-runner-pin-telemetry";
import {observePinnedDisplay} from "./pinned-runtime-display";
import {classifyMonitorDecision,type DecisionCoverage} from "@/lib/hp-runner-decision-coverage";
import {RUNNERS} from "@/lib/hp-operation-summary";
import type {RunnerPinId} from "./runner-pin-manifest";
import type {CurrentProductionRuntime} from "./current-production-runtime";
const ids:Record<typeof RUNNERS[number][0],RunnerPinId>={v12:"V12_V4",v52:"V52",pengu:"PENGU_V8",quality102:"QUALITY102_CAUSAL_V1",idle:"IDLE_PRIORITY_SHORT",hype:"HYPE_TREND_LONG",fet:"FET_BRK48_RESIDUAL"};
export async function loadRunnerDecisionCoverage(rt:CurrentProductionRuntime|null,now=Date.now()):Promise<DecisionCoverage[]>{
 const pins=await loadReadOnlyRunnerPins().catch(()=>null);
 return Promise.all(RUNNERS.map(async ([key,name])=>{
  if(!pins)return classifyMonitorDecision(name,null,now);
  const observation=await observePinnedDisplay(ids[key],pins.runners[ids[key]],now).catch(()=>null);
  const coverage=classifyMonitorDecision(name,observation,now);
  const u=rt?.runtimeLineage.units[key];
  if(observation&&!observation.monitorOnly&&observation.processActive&&u?.matchesCurrent&&u.liveEnabled===true&&typeof u.updatedAt==="number"&&u.updatedAt<=now+60_000&&now-u.updatedAt<=300_000&&u.runtimeSha===pins.runners[ids[key]].sha)
   return {name,status:"LIVE_EVENT_FEED",at:new Date(u.updatedAt).toISOString(),note:"稼働照合済み。発火・見送りは実記録のみ",newOrdersAllowed:null};
  return coverage;
 }));
}
