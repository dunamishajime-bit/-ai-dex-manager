"use client";
import { useEffect, useRef, useState } from "react";
import { RUNNERS, jstTime, matchPositionOwner, operationMotion, type FlowEvent, type OperationSummary } from "@/lib/hp-operation-summary";
import type { LivePortfolioSnapshot } from "@/hooks/useLivePortfolio";
import { PositionExitSchedule } from "./PositionExitSchedule";
const names=RUNNERS.map(([,name])=>name);
const statusLabel={LIVE:"稼働確認",MONITOR:"監視中",STOPPED:"停止",UNKNOWN:"未確認"};
const statusColor={LIVE:"#42f5a1",MONITOR:"#64caff",STOPPED:"#ff647c",UNKNOWN:"#7186a0"};
const kindLabel={ENTRY_FILL:"新規約定",EXIT_FILL:"決済約定",SIGNAL:"発火・注文準備",SKIPPED:"注文見送り"};
export function NavyOperationFlow({summary,portfolio,money}:{summary:OperationSummary|null;portfolio:LivePortfolioSnapshot|null;money:(n:number)=>string}){
 const seen=useRef(new Set<string>()),initialized=useRef(false);
 const [queue,setQueue]=useState<FlowEvent[]>([]);
 const [active,setActive]=useState<FlowEvent|null>(null);
 useEffect(()=>{
  if(!summary)return;
  const events=summary.events;
  if(!initialized.current){events.forEach(e=>seen.current.add(e.id));initialized.current=true;return;}
  const fresh=events.filter(e=>!seen.current.has(e.id));
  fresh.forEach(e=>seen.current.add(e.id));
  if(fresh.length)setQueue(q=>[...q,...fresh.filter(e=>Date.now()-Date.parse(e.at)<15*60_000).reverse()].slice(-30));
 },[summary]);
 useEffect(()=>{
  if(active||!queue.length)return;
  setActive(queue[0]);setQueue(q=>q.slice(1));
 },[active,queue]);
 const {path,seconds,tagFraction}=active?operationMotion(active.kind,active.logic,active.pnl):{path:"",seconds:0,tagFraction:0};
 useEffect(()=>{
  if(!active)return;
  const timer=window.setTimeout(()=>setActive(null),Math.max(800,seconds*1000+200));
  return()=>window.clearTimeout(timer);
 },[active,seconds]);
 const positions=portfolio?.availability.positions?portfolio.positions:null;
 const skipped=summary?.events.filter(e=>e.kind==="SKIPPED").slice(0,5)??[];
 const health=(n:typeof names[number])=>summary?.runners.find(r=>r.name===n)?.status??"UNKNOWN";
 return <section className="navy-panel space-y-3">
  <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="navy-heading text-lg">LIVE OPERATION FLOW <span className="text-xs font-normal text-sky-200/65">運用フロー</span></h2><span className="text-xs text-sky-200/65">実記録のみ · JST</span></div>
  <div className="hidden sm:block">
   <svg viewBox="0 0 940 304" className="navy-flow-svg" role="img" aria-label="フィルターから7ロジック、発火、保有、損益の運用フロー">
    <defs><linearGradient id="navy-node" x1="0" y1="0" x2="0" y2="1"><stop stopColor="#153d66"/><stop offset="1" stopColor="#091c34"/></linearGradient><filter id="navy-flow-glow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="3" result="blur"/><feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
    <g className="navy-rail"><path d="M112 132H165 M165 30V234 M165 30H204 M165 64H204 M165 98H204 M165 132H204 M165 166H204 M165 200H204 M165 234H204"/><path d="M296 30H333V234H296 M296 64H333 M296 98H333 M296 132H333 M296 166H333 M296 200H333 M333 132H400 M494 132H585 M685 132H746V83H790 M746 132V181H790"/><path d="M447 156V282 M635 156V282" strokeDasharray="4 4"/></g>
    <g className="navy-flow-node"><rect x="12" y="108" width="100" height="48" rx="8"/>{names.map((n,i)=><rect key={n} x="204" y={16+i*34} width="92" height="28" rx="6" style={active?.logic===n?{stroke:"#72e0ff",strokeWidth:2}:undefined}/>)}<rect x="400" y="108" width="94" height="48" rx="8"/><rect x="585" y="108" width="100" height="48" rx="8"/><rect x="790" y="53" width="132" height="60" rx="8" style={{fill:"#0b332c",stroke:"#28b98e"}}/><rect x="790" y="151" width="132" height="60" rx="8" style={{fill:"#351a30",stroke:"#ea5973"}}/></g>
    <g textAnchor="middle" className="navy-flow-label"><text x="62" y="127">FILTER</text><text x="62" y="143" className="navy-flow-sub">条件通過</text>{names.map((n,i)=><g key={n}><circle cx="216" cy={30+i*34} r="3" fill={statusColor[health(n)]}/><text x="252" y={34+i*34}>{n}</text></g>)}<text x="447" y="127">SIGNAL</text><text x="447" y="143" className="navy-flow-sub">発火</text><text x="635" y="127">POSITION</text><text x="635" y="143" className="navy-flow-sub">約定・保有</text><text x="856" y="76" fill="#42f5a1">PROFIT</text><text x="856" y="96" fill="#42f5a1">{summary?.todayProfit==null?"未取得":money(summary.todayProfit)}</text><text x="856" y="174" fill="#ff647c">LOSS</text><text x="856" y="194" fill="#ff647c">{summary?.todayLoss==null?"未取得":money(summary.todayLoss)}</text><text x="447" y="298" fill="#eab46b">注文見送り ↓</text><text x="635" y="298" fill="#8ad9ff">保有ポジション ↓</text></g>
    {active&&path&&<g key={active.id} className="navy-flow-token" filter="url(#navy-flow-glow)">{tagFraction>0&&<circle r="4" fill="#61d5ff"><animate attributeName="opacity" values="1;0;0" keyTimes={`0;${tagFraction};1`} calcMode="discrete" dur={seconds+"s"} fill="freeze"/></circle>}<g opacity={tagFraction>0?0:1}>{tagFraction>0&&<animate attributeName="opacity" values="0;1;1" keyTimes={`0;${tagFraction};1`} calcMode="discrete" dur={seconds+"s"} fill="freeze"/>}<rect x="-30" y="-10" width="60" height="20" rx="5" fill={active.kind==="EXIT_FILL"?(active.pnl??0)>=0?"#42f5a1":"#ff647c":active.kind==="SKIPPED"?"#eab46b":"#61d5ff"}/><text y="4" textAnchor="middle" fill="#061326" fontSize="11" fontWeight="bold">{active.logic==="UNATTRIBUTED"?"未分類":active.logic}</text></g><animateMotion path={path} dur={seconds+"s"} calcMode="paced" fill="freeze"/></g>}
   </svg>
  </div>
  <div className="sm:hidden space-y-2">
   <div className="text-center text-xs font-semibold text-sky-200">FILTER · 条件通過 ↓</div>
   <div className="grid grid-cols-2 gap-2">{names.map(n=><div key={n} className={`rounded-lg border bg-sky-950/35 p-2 text-xs ${active?.logic===n?"border-sky-300 shadow-[0_0_12px_#38bdf888]":"border-sky-500/30"}`}><span style={{color:statusColor[health(n)]}}>● </span>{n}<span className="ml-2 text-[10px] text-slate-300">{statusLabel[health(n)]}</span></div>)}</div>
   <div className="grid grid-cols-2 gap-1 text-center text-[10px] text-sky-100"><span className="rounded border border-sky-500/30 p-2">発火 →</span><span className="rounded border border-sky-500/30 p-2">約定・保有 →</span></div>
   <div className="grid grid-cols-2 gap-2"><div className="navy-kpi text-xs text-profit" data-tone="profit">利益 {summary?.todayProfit==null?"未取得":money(summary.todayProfit)}</div><div className="navy-kpi text-xs text-loss" data-tone="loss">損失 {summary?.todayLoss==null?"未取得":money(summary.todayLoss)}</div></div>
  </div>
  <div className="grid grid-cols-2 gap-1 sm:grid-cols-4 xl:grid-cols-7" aria-label="実Runner判定の取得状態">{names.map(n=>{const c=summary?.decisionCoverage.find(x=>x.name===n);const color=c?.status==="POSITION_HELD"||c?.status==="NO_SIGNAL"?"text-sky-200":c?.status==="CANDIDATE"?"text-profit":c?.status==="STALE"||c?.status==="BLOCKED_PRECHECK"?"text-loss":"text-amber-200";return <div key={n} className="min-w-0 rounded border border-sky-400/20 bg-[#081a30] p-2 text-[10px]" title={c?.note}><b>{n}</b><div className={color}>{c?.status==="POSITION_HELD"?"保有継続":c?.status==="HOLDING_UNVERIFIED"?"保有照合待ち":c?.status==="NO_SIGNAL"?"未発火":c?.status==="CANDIDATE"?"監視候補あり":c?.status==="BLOCKED_CANDIDATE"?"監視候補見送り":c?.status==="PRECHECK_ONLY"?"判定未実施":c?.status==="BLOCKED_PRECHECK"?(c.note||"判定保留"):c?.status==="STALE"?"鮮度未確認":c?.status==="LIVE_EVENT_FEED"?"実記録監視":"未取得"}</div><div className="break-all text-slate-400">{c?.at?jstTime(c.at).slice(11):"—"}</div></div>})}</div>
  <p className="min-h-5 text-xs text-sky-200/80" aria-live="polite">{active?`${active.logic} · ${active.symbol} · ${kindLabel[active.kind]} · ${jstTime(active.at)}${active.executionPriceUsd == null ? "" : ` · ${active.executionPriceUsd.toLocaleString("ja-JP", { maximumFractionDigits: 8 })} USDT`}${active.executionPriceUsd != null && active.pnl != null ? ` · ${money(active.pnl)}` : ""}`:"新しい確認済みイベントを待機中"}</p>
  <div className="grid min-w-0 gap-3 lg:grid-cols-[1fr_2fr]">
   <div className="rounded-xl border border-amber-400/30 bg-amber-950/10 p-3"><h3 className="text-sm font-bold text-amber-200">ORDER SKIPPED · 注文見送り</h3>{skipped.length?skipped.map(e=><div key={e.id} className="mt-2 text-xs">{e.logic} · {e.symbol}<div className="text-amber-200">{e.reason??"理由未取得"}</div><div className="text-slate-400">{jstTime(e.at)}</div></div>):<p className="mt-3 text-xs text-slate-400">確認済み見送り記録なし・全Runnerの記録網羅性は未確認</p>}</div>
   <div className="rounded-xl border border-sky-400/30 bg-sky-950/20 p-3">
    <h3 className="text-sm font-bold text-sky-200">OPEN POSITIONS · 保有中 <span className="float-right">{positions?.length??"未取得"}</span></h3>
    {positions===null?<p className="mt-3 text-xs text-slate-400">建玉未取得（ゼロと判定しません）</p>:!positions.length?<p className="mt-3 text-xs text-slate-400">確認済み建玉なし</p>:positions.map(position=>{
     const p=position;
     const owner=matchPositionOwner(summary?.owners??[],position);
     return <div key={p.symbol+":"+p.positionSide} className="mt-2 flex flex-wrap justify-between gap-2 rounded-lg border border-sky-400/15 bg-[#081a30] p-2 text-xs">
      <div>
       <b>{p.symbol} · {p.side}</b>
       <div className="mt-1 text-[10px] text-slate-400"><span className="mr-1 rounded border border-sky-400/40 bg-sky-950 px-1 text-sky-200">{owner?.logic??"所有者未照合"}</span> · 発火基準 {jstTime(owner?.signalAt)}</div>
       <div className="text-[10px] text-slate-400">Runner保有時刻 {jstTime(owner?.entryAt)} · 約定 {jstTime(owner?.fillAt)}</div>
       <PositionExitSchedule owner={owner} positionSource={portfolio?.positionSource} checkedAt={summary?.checkedAt}/>
      </div>
      <span className={p.unrealizedPnlUsd>=0?"text-profit":"text-loss"}>{position.pnlVerified?money(position.unrealizedPnlUsd):"未取得"}</span>
      <span className="text-[10px] text-slate-400">時価 {position.markVerified?money(position.notionalUsd):"未取得"}</span>
     </div>
    })}
   </div>
  </div>
  <p className="text-[10px] leading-relaxed text-slate-400">約定記録から発火時刻を推測しません。履歴スナップショット: {jstTime(summary?.historyAt)}{summary&&!summary.historyFresh?"（鮮度未確認）":""}。未照合の日時・保有枠は推測しません。発火・見送りは取得できた実Runner記録のみ表示します。</p>
 </section>
}
