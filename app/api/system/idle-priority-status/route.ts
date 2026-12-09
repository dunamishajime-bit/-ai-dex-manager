import { loadPinnedDisplayObservation } from "@/lib/server/pinned-runtime-display";
import { readFile } from "node:fs/promises";
import { NextRequest, NextResponse } from "next/server";
import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";
import { loadCurrentProductionRuntime } from "@/lib/server/current-production-runtime";
import { buildIdleRuntimeDisplay, currentIdleSnapshot } from "@/lib/server/idle-runtime-display";
import { IDLE_DECISION_DETAILS_SCHEMA } from "@/lib/idle-priority-decision-diagnostics";
import { IDLE_STATE_SCHEMA } from "@/lib/idle-priority-short-state";
import { IDLE_RESIDUAL_LONG_STATE_SCHEMA, IDLE_RESIDUAL_LONG_STATE_MAX_AGE_MS } from "@/lib/idle-residual-long-state";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

async function jsonFile(path: string) {
  try { return JSON.parse(await readFile(path, "utf8")); }
  catch { return null; }
}
function authorized(req: NextRequest) {
  return requestHasSignedOwnerSession(req);
}

export async function GET(req: NextRequest) {
  if (!authorized(req)) return NextResponse.json({ ok: false, error: "UNAUTHORIZED" }, { status: 401 });

  const detailsPath = process.env.DISDEX_IDLE_PRIORITY_DECISION_DETAILS_PATH || "/var/lib/disdex/idle-priority/decision-details.json";
  const statePath = process.env.DISDEX_IDLE_PRIORITY_STATE_PATH || "/var/lib/disdex/idle-priority/state.json";
  const residualStatePath = process.env.DISDEX_IDLE_RESIDUAL_LONG_STATE_PATH || "/var/lib/disdex/idle-priority/residual-long-state.json";
  const baselinePath = process.env.DISDEX_IDLE_PRIORITY_DECISION_PATH || "/var/lib/disdex/idle-priority/decision.json";
  const v4BaselinePath = process.env.V12_V4_IDLE_BASELINE_SNAPSHOT_PATH || "/var/lib/disdex/v12-v4/idle-baseline-snapshot.json";
  const [currentRuntime, observation] = await Promise.all([
    loadCurrentProductionRuntime().catch(() => null),
    loadPinnedDisplayObservation("IDLE_PRIORITY_SHORT").catch(() => null),
  ]);
  if (observation?.monitorOnly) {
    const releaseSha=observation.expectedSha;
    const root="/var/lib/disdex/stable4-dd30-monitor/"+releaseSha+"/idle";
    const raw=observation.matchesCurrent ? await jsonFile(root+"/decision-details.json") : null;
    const details=raw?.runtimeSha===releaseSha && Number.isFinite(Number(raw.updatedAt)) &&
      Date.now()-Number(raw.updatedAt)<=300000 && Number(raw.updatedAt)<=Date.now()+10000 ? raw : null;
    const state=observation.matchesCurrent ? observation.monitorState : null;
    return NextResponse.json({ok:true,status:observation.matchesCurrent?"MONITOR_ONLY":"UNKNOWN",
      releaseSha,v4ReleaseSha:currentRuntime?.productionReleaseShas.v12 || null,
      heartbeat:{runtimeSha:observation.runtimeSha,expectedSha:releaseSha,
        heartbeatAt:observation.updatedAt,mainPid:observation.mainPid,
        mode:"MONITOR_ONLY",liveEnabled:false,newOrdersAllowed:false,healthReason:observation.healthReason},
      baseline:null,baselineStatus:"NOT_EVALUATED_THIS_CYCLE",baselineStale:false,
      baselineObservedRuntimeSha:null,v4Baseline:null,state,residualState:null,details,
      visibleSidecars:["HYPE"],updatedAt:Date.now()}, {headers:{"Cache-Control":"private, no-store"}});
  }
  const [rawDetails, rawState, rawResidualState, rawBaseline, v4BaselineRaw] = await Promise.all([
    jsonFile(detailsPath),
    jsonFile(statePath),
    jsonFile(residualStatePath),
    jsonFile(baselinePath),
    jsonFile(v4BaselinePath),
  ]);
  const display = buildIdleRuntimeDisplay(observation);
  const now = Date.now();
  const sha = display.heartbeat?.heartbeatAt ? display.releaseSha : undefined;
  const details = currentIdleSnapshot(rawDetails, sha, IDLE_DECISION_DETAILS_SCHEMA, now);
  const state = currentIdleSnapshot(rawState, sha, IDLE_STATE_SCHEMA, now);
  const residualState = currentIdleSnapshot(rawResidualState, sha, IDLE_RESIDUAL_LONG_STATE_SCHEMA, now, IDLE_RESIDUAL_LONG_STATE_MAX_AGE_MS);
  const v4ReleaseSha = currentRuntime?.productionReleaseShas.v12 ?? null;
  const baselineCurrent = Boolean(details && rawBaseline?.runtimeSha === sha && rawBaseline?.decisionTs === details.decisionTs);
  const baseline = baselineCurrent ? rawBaseline : null;
  const v4Baseline = v4ReleaseSha && v4BaselineRaw?.runtimeSha === v4ReleaseSha ? v4BaselineRaw : null;
  const baselineStatus = baselineCurrent ? "EVALUATED" : details ? "NOT_EVALUATED_THIS_CYCLE" : "UNAVAILABLE";

  return NextResponse.json({
    ok: true,
    ...display,
    v4ReleaseSha,
    baseline,
    baselineStatus,
    baselineStale: rawBaseline !== null && !baselineCurrent,
    baselineObservedRuntimeSha: rawBaseline?.runtimeSha ?? null,
    v4Baseline,
    state,
    residualState,
    details,
    visibleSidecars: ["HYPE"],
    updatedAt: now,
  }, { headers: { "Cache-Control": "private, no-store" } });
}
