"use client";
import Link from "next/link";
import { useCurrency } from "@/context/CurrencyContext";
import { useLivePortfolio } from "@/hooks/useLivePortfolio";
import { useOperationSummary } from "@/hooks/useOperationSummary";
import { NavyOperationFlow } from "@/components/features/NavyOperationFlow";
import { RUNNERS,confirmedFillDirection,confirmedSlotUsage,jstTime,matchPositionOwner } from "@/lib/hp-operation-summary";
import { orderAvailabilityLabel } from "@/lib/hp-order-availability";
export default function HomePage(){
 const {snapshot,loading,error:liveError}=useLivePortfolio(),summary=useOperationSummary();
 const {formatPrice}=useCurrency();
 const money=(n:number|null|undefined)=>n==null?"未取得":formatPrice(n);
 const accountAvailable = snapshot?.availability.account === true;
 const account=accountAvailable?snapshot!.account:null;
 const balanceUsd=accountAvailable ? snapshot!.account.balanceUsd : null;
 const availableUsd=accountAvailable ? snapshot!.account.availableUsd : null;
 const positionsAvailable = snapshot?.availability.positions === true;
 const positions=positionsAvailable?snapshot!.positions:null;
 const positionFlat=positionsAvailable && positions!==null && positions.length===0;
 const matched=positions?.map(p=>matchPositionOwner(summary?.owners??[],p))??null;
 const homeEvents=summary?.homeEvents??summary?.events??[];
 const items=[
 {label:"口座純資産",value:money(balanceUsd),detail:"利用可能 "+money(availableUsd),tone:"default"},
 {label:"本日の約定純損益",value:money(summary?.todayPnl),detail:"履歴取得範囲・資金調達料除外",tone:summary?.todayPnl==null?"default":summary.todayPnl>=0?"profit":"loss"},
 {label:"含み損益",value:money(account?.unrealizedPnlUsd),detail:"Aster 読取値",tone:account==null?"default":account.unrealizedPnlUsd>=0?"profit":"loss"},
 {label:summary?.orderAvailability?.currentPlanVerified?"F改良版・新規注文の状態":"新規注文の状態",value:orderAvailabilityLabel(summary?.orderAvailability),detail:summary?.sharedHold===true?"共有保護有効・発注は条件成立時":summary?.sharedHold===false?"共有保護なし・発注は条件成立時":"共有保護状態未確認",tone:summary?.sharedHold===true?"warning":"default"},
 ];
 return <main className="min-w-0 space-y-4">
  <header className="flex flex-wrap items-end justify-between gap-2"><div><h1 className="text-2xl font-bold text-sky-100">運用ホーム</h1><p className="mt-1 text-xs text-slate-400">LIVE MONITOR · 現在の運用状況</p></div><div className="text-xs text-sky-200/65">{loading?"取得中 · ":""}{jstTime(snapshot?.capturedAt)}</div></header>
  <section className="grid grid-cols-2 gap-2 xl:grid-cols-4">{items.map(i=><div key={i.label} className="navy-kpi" data-tone={i.tone}><div className="text-xs text-sky-100/75">{i.label}</div><div className={`mt-2 break-words text-lg font-black md:text-2xl ${i.tone==="profit"?"text-profit":i.tone==="loss"?"text-loss":"text-sky-50"}`}>{i.value}</div><div className="mt-1 text-[10px] text-slate-300">{i.detail}</div></div>)}</section>
  {(liveError||snapshot?.partial)&&<p role="status" className="rounded border border-amber-400/30 p-2 text-xs text-amber-200">{liveError||"Aster口座の一部データが未取得です。"}</p>}
  <NavyOperationFlow summary={summary} portfolio={snapshot} money={formatPrice}/>
  <section className="navy-panel"><h2 className="navy-heading text-base">保有枠の使用状況</h2><div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7">{RUNNERS.map(([,name])=>{const s=summary?.slots.find(x=>x.name===name);const coverage=summary?.decisionCoverage.find(c=>c.name===name);const used=positionFlat&&name!=="V4"?0:confirmedSlotUsage(name,s?.used,matched,snapshot?.positionSource);return <div key={name} className="navy-kpi"><div className="text-xs text-sky-100/80">{name}</div><div className="mt-2 text-xl font-bold tabular-nums">{used??(name==="V4"?"未確認":"—")} / {s?.max??"—"}</div>{coverage?.newOrdersAllowed===false&&<div className="mt-1 text-[10px] text-amber-200">監視・新規注文不可</div>}<div className="mt-2 h-1 rounded-full bg-slate-700">{used!=null&&s?.max!=null&&s.max>0?<div className="h-full rounded-full bg-sky-400" style={{width:Math.min(100,used/s.max*100)+"%"}}/>:null}</div></div>})}</div><p className="mt-3 text-xs text-slate-400">実建玉 {positions?.length??"未取得"} 件 · V4は現行の稼働証跡と所有記録を照合して表示します。ほかのRunnerは口座全体が建玉ゼロの場合に0を表示します。固定上限未確認は「—」。</p></section>
  <section className="navy-panel"><div className="flex items-center justify-between gap-2"><h2 className="navy-heading text-base">直近の確認済みイベント</h2><Link className="text-xs text-sky-300" href="/history">履歴 →</Link></div><div className="mt-3 divide-y divide-sky-500/15">{homeEvents.length?homeEvents.slice(0,10).map(e=><div key={e.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2 text-xs"><span className="text-slate-400">{jstTime(e.at)}</span><b>{e.logic==="UNATTRIBUTED"?"帰属未特定":e.logic} · {e.symbol}</b><span>{confirmedFillDirection(e) && `${confirmedFillDirection(e)} · `}{e.kind==="ENTRY_FILL"?"新規約定":e.kind==="EXIT_FILL"?"決済約定":e.kind==="SIGNAL"?"発火":"見送り"}</span><span className={e.pnl!=null&&e.pnl<0?"text-loss":"text-profit"}>{e.pnl==null?"—":money(e.pnl)}</span></div>):<p className="py-3 text-xs text-slate-400">確認済みイベント未取得</p>}</div></section>
  <div className="flex flex-wrap gap-3 text-xs text-sky-300"><Link href="/positions">運用成績ダッシュボード →</Link><Link href="/decision-status">判定状況（詳細） →</Link></div>
 </main>
}
