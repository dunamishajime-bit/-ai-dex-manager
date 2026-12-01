import {loadRunnerDecisionCoverage} from "@/lib/server/hp-runner-decision-coverage";
import { readFile, lstat } from "node:fs/promises";
import { loadOperationOwners } from "@/lib/server/hp-operation-owners";
import { NextRequest, NextResponse } from "next/server";
import { loadCurrentProductionRuntime } from "@/lib/server/current-production-runtime";
import { loadLivePerformanceAnalytics } from "@/lib/server/live-performance-analytics";
import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";
import { RUNNERS, jstDay, runnerLabel, type OperationSummary, type FlowEvent, type RunnerHealth } from "@/lib/hp-operation-summary";
export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const headers = { "Cache-Control": "private, no-store, max-age=0" };
const historyPath = process.env.DISDEX_GIT_HISTORY_SNAPSHOT_PATH?.trim() || "/home/deploy/ai-dex-manager/data/trade-history-git.json";
// Use the existing synchronized history snapshot, never trigger exchange requests from this route.
let cached: { at: number; data: OperationSummary } | null = null;
let pending: Promise<OperationSummary> | null = null;
async function observe(): Promise<OperationSummary> {
  const [rt, a] = await Promise.all([
    loadCurrentProductionRuntime().catch(()=>null),
    loadLivePerformanceAnalytics({ historyPath }).catch(()=>null),
  ]);
  const checkedAt = new Date().toISOString();
  const coveragePromise=loadRunnerDecisionCoverage(rt);
  const ownerData=await loadOperationOwners(rt).catch(()=>({owners:[],events:[],slots:RUNNERS.map(([,name])=>({name,used:null,max:null})),v4FillKeys:new Map<string,string[]>()}));
  let sourceValid=false;
  const signedTimes=new Map<string,string>();
  try {
    const st=await lstat(historyPath);
    if(st.isFile()&&!st.isSymbolicLink()&&st.size<=32*1024*1024){
      const h=JSON.parse(await readFile(historyPath,"utf8"));
      sourceValid=h.source==="aster-official-userTrades"&&h.readOnly===true&&h.tradingMutation===0&&Array.isArray(h.entries)&&h.generatedAt===a?.generatedAt;
      if(sourceValid)for(const t of h.entries){
        if(typeof t.symbol==="string"&&t.id!=null&&typeof t.executedAt==="string"&&Number.isFinite(Date.parse(t.executedAt))&&Date.parse(t.executedAt)<=Date.now()+60_000){
          const k=t.symbol+":"+String(t.id);
          if(signedTimes.has(k)&&signedTimes.get(k)!==t.executedAt)signedTimes.set(k,"");
          else signedTimes.set(k,t.executedAt);
        }
      }
    }
  } catch {}

  for(const p of ownerData.owners){
    const keys=ownerData.v4FillKeys.get(p.symbol+":"+p.side);
    if(p.logic==="V4"&&keys?.length&&keys.every(k=>signedTimes.get(k)))p.fillAt=keys.map(k=>signedTimes.get(k)!).sort()[0];
  }
  const historyAt = a?.generatedAt && Number.isFinite(Date.parse(a.generatedAt)) ? a.generatedAt : null;
  const historyUsable = sourceValid && Boolean(historyAt);
  const historyFresh=historyUsable && Date.now()-Date.parse(historyAt!)<=15*60_000 && Date.parse(historyAt!)<=Date.now()+60_000;
  const rows = historyUsable ? a!.trades.filter(t=>Number.isFinite(Date.parse(t.executedAt))) : [];
  const today = rows.filter(t=>jstDay(t.executedAt)===jstDay(checkedAt));
  const exits = today.filter(t=>t.eventType==="EXIT_FILL");
  const exitPnl = exits.map(t=>t.realizedPnlUsd);
  const events: FlowEvent[] = rows.filter(t=>t.attributed && (t.eventType==="ENTRY_FILL" || t.eventType==="EXIT_FILL")).slice(0,40).map(t=>({
    id:t.symbol+":"+t.id, logic:runnerLabel(t.strategyId,t.logic), symbol:t.symbol,
    kind:t.eventType==="ENTRY_FILL"?"ENTRY_FILL":"EXIT_FILL",
    at:t.executedAt, pnl:t.eventType==="EXIT_FILL"?t.realizedPnlUsd:null,
    side:t.side, signalAt:null, reason:null,
  }));
  events.push(...ownerData.events);
  const recent=[...new Map(events.map(e=>[e.id,e])).values()].sort((x,y)=>Date.parse(y.at)-Date.parse(x.at)).slice(0,40);
  const runners = RUNNERS.map(([key,name])=>{
    const u=rt?.runtimeLineage.units[key];
    const status:RunnerHealth=!u?"UNKNOWN":u.processActive===false&&u.safetyState==="STOPPED"?"STOPPED":u.matchesCurrent && u.processActive===true && typeof u.updatedAt==="number" && Date.now()-u.updatedAt<=5*60_000 && u.updatedAt<=Date.now()+60_000 ? u.monitorOnly?"MONITOR":u.liveEnabled===true?"LIVE":"UNKNOWN":"UNKNOWN";
    return {name,status};
  });
  return {ok:true,checkedAt,historyAt:historyUsable?historyAt:null,historyFresh,decisionCoverage:await coveragePromise,owners:ownerData.owners,sharedHold:rt?.sharedHoldActive??null,runners,
    grossLimit:rt?.capsEffectiveVerified===true?{total:rt.caps.totalGross,crypto:rt.caps.cryptoGross,stock:rt.caps.stockGross}:null,
    todayPnl:historyFresh?today.reduce((s,t)=>s+t.netPnlUsd,0):null,
    todayProfit:historyFresh?exitPnl.filter(x=>x>0).reduce((s,x)=>s+x,0):null,
    todayLoss:historyFresh?exitPnl.filter(x=>x<0).reduce((s,x)=>s+x,0):null,
    todayWins:historyFresh?exitPnl.filter(x=>x>0).length:null,todayLosses:historyFresh?exitPnl.filter(x=>x<0).length:null,
    totals:historyUsable?{pnl:a!.totals.netPnlUsd,wins:a!.totals.wins,losses:a!.totals.losses,exitCount:a!.totals.exitCount,funding:a!.totals.fundingUsd,fees:a!.totals.commissionUsd}:null,
    assetSeries:historyUsable&&a!.assetSeriesBasis!=="CUMULATIVE_PNL_ONLY"?a!.assetSeries.slice(-1500).map(p=>({at:p.at,value:p.assetUsd})):[],
    seriesBasis:historyUsable?a!.assetSeriesBasis:null,events:recent,
    // Unknown occupancy/limits must not be substituted with old policy values.
    slots:ownerData.slots,
  };
}
export async function GET(req: NextRequest) {
  if (!requestHasSignedOwnerSession(req)) return NextResponse.json({ok:false},{status:401,headers});
  try {
    if (!cached || Date.now()-cached.at>=25_000) {
      pending ??= observe().then(data=>{cached={at:Date.now(),data};return data;}).finally(()=>{pending=null;});
      await pending;
    }
    return NextResponse.json(cached!.data,{headers});
  } catch { return NextResponse.json({ok:false},{status:503,headers}); }
}
