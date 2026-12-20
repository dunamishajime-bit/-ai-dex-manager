"use client";
import Link from "next/link";
import { Area,AreaChart,CartesianGrid,ResponsiveContainer,Tooltip,XAxis,YAxis } from "recharts";
import { useCurrency } from "@/context/CurrencyContext";
import { useLivePortfolio } from "@/hooks/useLivePortfolio";
import { useOperationSummary } from "@/hooks/useOperationSummary";
import { jstTime, matchPositionOwner } from "@/lib/hp-operation-summary";
import { PositionExitSchedule } from "@/components/features/PositionExitSchedule";
function drawdown(values:number[]){let peak=0,max=0,current=0;for(const v of values){if(!Number.isFinite(v))continue;peak=Math.max(peak,v);if(peak>0){current=(peak-v)/peak*100;max=Math.max(max,current);}}return {current,max};}
export default function PositionsPage(){
 const {snapshot,error:liveError}=useLivePortfolio(),summary=useOperationSummary();
 const {formatPrice}=useCurrency();
 const money=(n:number|null|undefined)=>n==null?"未取得":formatPrice(n);
 const pct=(n:number|null|undefined)=>n==null?"未取得":n.toFixed(2)+"%";
 const accountAvailable = snapshot?.availability.account === true;
 const positionsAvailable = snapshot?.availability.positions === true;
 const ordersAvailable = snapshot?.availability.orders === true;
 const a=accountAvailable?snapshot!.account:null,p=positionsAvailable?snapshot!.positions:null,o=ordersAvailable?snapshot!.orders:null;
 const positionMarksVerified=positionsAvailable&&p!==null&&p.every(x=>x.markVerified);
 const positionCount=positionsAvailable?snapshot!.positions.length:null;
 const gross=a&&a.balanceUsd>0&&p&&positionMarksVerified?p.reduce((s,x)=>s+x.notionalUsd,0)/a.balanceUsd:null;
 const totals=summary?.totals,series=summary?.assetSeries??[];
 const observed=summary?.seriesBasis==="OBSERVED_BALANCE_SNAPSHOTS";
 const dd=observed&&series.length>=2?drawdown(series.map(x=>x.value)):null;
 const win=totals&&totals.exitCount>0?totals.wins/totals.exitCount*100:null;
 const kpis=[["累積純損益",money(totals?.pnl),totals==null?"default":totals.pnl>=0?"profit":"loss"],["決済約定勝率",pct(win),"default"],["現在DD（残高観測）",pct(dd?.current),"default"],["最大DD（残高観測）",pct(dd?.max),"warning"]];
 return <main className="min-w-0 space-y-4">
  <header className="flex flex-wrap items-end justify-between gap-2"><div><h1 className="text-2xl font-bold text-sky-100">運用ダッシュボード</h1><p className="mt-1 text-xs text-slate-400">PERFORMANCE ANALYTICS · 口座全体の運用成績</p></div><Link href="/" className="text-xs text-sky-300">運用ホーム →</Link></header>
  {(liveError||snapshot?.partial)&&<p role="status" className="rounded border border-amber-400/30 p-2 text-xs text-amber-200">{liveError||"Aster口座の一部データが未取得です。"}</p>}
  <section className="navy-panel">
   <h2 className="navy-heading text-base">保有中の建玉</h2>
   {p===null?<p className="mt-3 text-xs text-slate-400">建玉未取得</p>:!p.length?<p className="mt-3 text-xs text-slate-400">確認済み建玉なし</p>:
    <ul className="mt-3 grid gap-2 sm:grid-cols-2">
     {p.map(position=>{
      const owner=matchPositionOwner(summary?.owners??[],position);
      return <li key={position.symbol+":"+position.positionSide} className="rounded-lg border border-sky-500/20 p-3 text-sm">
       <b>{position.symbol} · {position.side}</b>
       <span className="ml-2 text-xs text-slate-300">{owner?.logic??"所有者未照合"} · {position.quantity} 枚</span>
       <PositionExitSchedule owner={owner} positionSource={snapshot?.positionSource} checkedAt={summary?.checkedAt}/>
      </li>
     })}
    </ul>}
  </section>
  <section className="grid grid-cols-2 gap-2 xl:grid-cols-4">{kpis.map(([label,value,tone])=><div key={label} className="navy-kpi" data-tone={tone}><div className="text-xs text-sky-100/75">{label}</div><div className={`mt-2 break-words text-lg font-black md:text-2xl ${tone==="profit"?"text-profit":tone==="loss"?"text-loss":"text-sky-50"}`}>{value}</div></div>)}</section>
  <section className="navy-panel"><h2 className="navy-heading text-base">口座資産推移</h2><p className="mt-2 text-xs text-slate-400">{observed?"残高観測スナップショット":summary?.seriesBasis==="RECONSTRUCTED_REALIZED_WALLET"?"確定損益から再構成（時価資産ではありません）":"資産データ未取得"}</p><div className="mt-4 h-[260px] min-w-0 md:h-[330px]">{series.length>=2?<ResponsiveContainer width="100%" height="100%"><AreaChart data={series}><defs><linearGradient id="assetBlue" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#38bdf8" stopOpacity={0.5}/><stop offset="100%" stopColor="#2563eb" stopOpacity={0.02}/></linearGradient></defs><CartesianGrid stroke="#244361" strokeDasharray="3 5"/><XAxis dataKey="at" tickFormatter={v=>jstTime(v).slice(5,10)} stroke="#8aaac6" tick={{fontSize:10}} minTickGap={30}/><YAxis stroke="#8aaac6" tick={{fontSize:10}} width={65}/><Tooltip labelFormatter={v=>jstTime(v)} formatter={v=>money(Number(v))} contentStyle={{background:"#091d35",border:"1px solid #3884bb"}}/><Area type="linear" dataKey="value" name="口座資産" stroke="#5ed6ff" strokeWidth={2} fill="url(#assetBlue)" isAnimationActive={false}/></AreaChart></ResponsiveContainer>:<div className="grid h-full place-items-center text-sm text-slate-400">資産推移のデータがありません</div>}</div><p className="mt-2 text-[10px] text-slate-400">DDは表示期間の残高観測のみから計算します。含み損益を含む時価DDや取引停止判定ではありません。</p></section>
  <section className="grid gap-3 md:grid-cols-2"><div className="navy-panel"><h2 className="navy-heading">損益・取引成績</h2><dl className="mt-3 grid grid-cols-2 gap-3 text-sm">{[["本日の約定純損益",money(summary?.todayPnl)],["決済約定数",totals?.exitCount??"未取得"],["利益約定",totals?.wins??"未取得"],["損失約定",totals?.losses??"未取得"],["手数料",money(totals?.fees)],["資金調達料",money(totals?.funding)]].map(([k,v])=><div className="rounded-lg border border-sky-500/20 p-3" key={k}><dt className="text-xs text-slate-400">{k}</dt><dd className="mt-1 font-bold">{v}</dd></div>)}</dl><p className="mt-3 text-[10px] text-slate-400">分割約定は個別集計。履歴同期範囲: {jstTime(summary?.historyAt)}</p></div>
  <div className="navy-panel"><h2 className="navy-heading">資金効率・リスク状況</h2><dl className="mt-3 grid grid-cols-2 gap-3 text-sm">{[["口座評価額",money(a?.balanceUsd)],["利用可能残高",money(a?.availableUsd)],["含み損益",money(a?.unrealizedPnlUsd)],["証拠金使用額",a?money(Math.max(0,a.balanceUsd-a.availableUsd)):"未取得"],["Total Gross",gross==null?"未取得":gross.toFixed(2)+"x / "+(summary?.grossLimit?.total?.toFixed(2)??"—")+"x"],["保護注文",o?.protectionCount??"未取得"]].map(([k,v])=><div key={k} className="rounded-lg border border-sky-500/20 p-3"><dt className="text-xs text-slate-400">{k}</dt><dd className="mt-1 break-words font-bold">{v}</dd></div>)}</dl><p className="mt-3 text-xs text-slate-400">実建玉 {positionCount??"未取得"} / 新規待機注文 {o?.entryOrderCount??"未取得"} · {jstTime(snapshot?.capturedAt)}</p></div></section>
  <div className="flex flex-wrap gap-3 text-xs text-sky-300"><Link href="/performance">損益カレンダー →</Link><Link href="/history">トレード履歴 →</Link><Link href="/wallets">運用ウォレット →</Link></div>
 </main>
}
