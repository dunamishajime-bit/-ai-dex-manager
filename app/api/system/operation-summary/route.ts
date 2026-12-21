import {loadRunnerDecisionCoverage} from "@/lib/server/hp-runner-decision-coverage";
import { historyTimestampIsFresh, loadOfficialHistorySnapshot } from "@/lib/aster-official-history-snapshot";
import { loadOperationOwners } from "@/lib/server/hp-operation-owners";
import { NextRequest, NextResponse } from "next/server";
import { loadCurrentProductionRuntime } from "@/lib/server/current-production-runtime";
import { loadLivePerformanceAnalytics } from "@/lib/server/live-performance-analytics";
import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";
import { RUNNERS, jstDay, mergeRecentOperationEvents, runnerLabel, type OperationSummary, type FlowEvent, type RunnerHealth } from "@/lib/hp-operation-summary";
import { loadHpRunnerOrderObservation } from "@/lib/server/hp-runner-order-observation";
import { classifyCurrentRunnerDecision } from "@/lib/hp-runner-decision-coverage";
import { MANUAL_CLOSE_LABEL } from "@/lib/trade-history-attribution";
export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const headers = { "Cache-Control": "private, no-store, max-age=0" };
// Use the existing synchronized history snapshot, never trigger exchange requests from this route.
let cached: { at: number; data: OperationSummary } | null = null;
let pending: Promise<OperationSummary> | null = null;
async function observe(): Promise<OperationSummary> {
  const historyPromise = loadOfficialHistorySnapshot();
  const [rt, history, a, orderAvailability] = await Promise.all([
    loadCurrentProductionRuntime().catch(()=>null),
    historyPromise,
    historyPromise.then(historyObservation => loadLivePerformanceAnalytics({ historyObservation, includeHomeCloseEvidence: true })).catch(()=>null),
    loadHpRunnerOrderObservation().catch(()=>undefined),
  ]);
  const checkedAt = new Date().toISOString();
  const coveragePromise=orderAvailability
    ? Promise.resolve(orderAvailability.runners.map(classifyCurrentRunnerDecision))
    : loadRunnerDecisionCoverage(rt);
  const ownerData = await loadOperationOwners(rt, {
    v4Observation: orderAvailability?.runners.find(row => row.name === "V4"),
    officialFills: history.snapshot?.entries,
  }).catch(() => ({ owners: [], events: [], slots: RUNNERS.map(([,name])=>({ name, used: null, max: null })) }));
  const sourceValid = Boolean(history.snapshot && history.snapshot.generatedAt === a?.generatedAt);
  const historyAt = a?.generatedAt && Number.isFinite(Date.parse(a.generatedAt)) ? a.generatedAt : null;
  const historyUsable = sourceValid && Boolean(historyAt);
  const historyFresh=historyUsable && history.historyFresh;
  const rows = historyUsable ? a!.trades.filter(t=>Number.isFinite(Date.parse(t.executedAt))) : [];
  const today = rows.filter(t=>jstDay(t.executedAt)===jstDay(checkedAt));
  const exits = today.filter(t=>t.eventType==="EXIT_FILL");
  const exitPnl = exits.map(t=>t.realizedPnlUsd);
  const events: FlowEvent[] = rows.filter(t=>t.attributed && (t.eventType==="ENTRY_FILL" || t.eventType==="EXIT_FILL")).slice(0,40).map(t=>({
    id:t.symbol+":"+t.id, logic:t.exitCause==="MANUAL"?MANUAL_CLOSE_LABEL:runnerLabel(t.strategyId,t.logic), symbol:t.symbol,
    kind:t.eventType==="ENTRY_FILL"?"ENTRY_FILL":"EXIT_FILL",
    at:t.executedAt, pnl:t.eventType==="EXIT_FILL"?(t.exitCause==="MANUAL"?t.netPnlUsd:t.realizedPnlUsd):null,
    executionPriceUsd:t.exitCause==="MANUAL"?t.executionPriceUsd:null,
    side:t.side, signalAt:null, reason:null,
  }));
  const recent = mergeRecentOperationEvents(events, ownerData.events);
  // A venue-confirmed close need not have provable runner/manual attribution. The same
  // matched row appears in /history. Exclude unmatched exits, raw orders and candidates.
  const unownedCloses: FlowEvent[] = rows.filter(t => !t.attributed && t.historyMatchedCloseNetPnlUsd !== undefined
    && t.eventType === "EXIT_FILL").slice(0,40).map(t => ({
      id: t.symbol + ":" + t.id, logic: "UNATTRIBUTED", symbol: t.symbol, kind: "EXIT_FILL",
      at: t.executedAt, pnl: t.historyMatchedCloseNetPnlUsd ?? null, side: t.side, signalAt: null, reason: null,
    }));
  const homeEvents = mergeRecentOperationEvents([...events, ...unownedCloses], ownerData.events).slice(0,10);
  const runners = RUNNERS.map(([key,name])=>{
    const actual = orderAvailability?.runners.find(row => row.name === name);
    if (actual) {
      const status: RunnerHealth = actual.process === "RUNNING" ? "LIVE"
        : actual.process === "STOPPED" ? "STOPPED" : "UNKNOWN";
      return { name, status };
    }
    const u=rt?.runtimeLineage.units[key];
    const status:RunnerHealth=!u?"UNKNOWN":u.processActive===false&&u.safetyState==="STOPPED"?"STOPPED":u.matchesCurrent && u.processActive===true && typeof u.updatedAt==="number" && Date.now()-u.updatedAt<=5*60_000 && u.updatedAt<=Date.now()+60_000 ? u.monitorOnly?"MONITOR":u.liveEnabled===true?"LIVE":"UNKNOWN":"UNKNOWN";
    return {name,status};
  });
  return {ok:true,checkedAt,historyAt:historyUsable?historyAt:null,historyFresh,decisionCoverage:await coveragePromise,owners:ownerData.owners,sharedHold:orderAvailability?orderAvailability.sharedHold:rt?.sharedHoldActive??null,orderAvailability,runners,
    grossLimit:rt?.capsEffectiveVerified===true?{total:rt.caps.totalGross,crypto:rt.caps.cryptoGross,stock:rt.caps.stockGross}:null,
    todayPnl:historyFresh?today.reduce((s,t)=>s+t.netPnlUsd,0):null,
    todayProfit:historyFresh?exitPnl.filter(x=>x>0).reduce((s,x)=>s+x,0):null,
    todayLoss:historyFresh?exitPnl.filter(x=>x<0).reduce((s,x)=>s+x,0):null,
    todayWins:historyFresh?exitPnl.filter(x=>x>0).length:null,todayLosses:historyFresh?exitPnl.filter(x=>x<0).length:null,
    totals:historyUsable?{pnl:a!.totals.netPnlUsd,wins:a!.totals.wins,losses:a!.totals.losses,exitCount:a!.totals.exitCount,funding:a!.totals.fundingUsd,fees:a!.totals.commissionUsd}:null,
    assetSeries:historyUsable&&a!.assetSeriesBasis!=="CUMULATIVE_PNL_ONLY"?a!.assetSeries.slice(-1500).map(p=>({at:p.at,value:p.assetUsd})):[],
    seriesBasis:historyUsable?a!.assetSeriesBasis:null,events:recent,homeEvents,
    // Unknown occupancy/limits must not be substituted with old policy values.
    slots:ownerData.slots,
  };
}
export async function GET(req: NextRequest) {
  if (!requestHasSignedOwnerSession(req)) return NextResponse.json({ok:false},{status:401,headers});
  try {
    if (!cached || Date.now()-cached.at>=25_000
        || (cached.data.historyFresh && !historyTimestampIsFresh(cached.data.historyAt))) {
      pending ??= observe().then(data=>{cached={at:Date.now(),data};return data;}).finally(()=>{pending=null;});
      await pending;
    }
    return NextResponse.json(cached!.data,{headers});
  } catch { return NextResponse.json({ok:false},{status:503,headers}); }
}
