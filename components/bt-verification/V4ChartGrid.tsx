"use client";

import { useEffect, useMemo, useState } from "react";
import { CandlestickChart, Maximize2, Minimize2 } from "lucide-react";
import { HOUR, v4Label, type V4Run, type V4Trade } from "@/lib/bt-verification/v4-workspace";

export type GridMode = "fit" | "three" | "four";
type Marker = { key: string; at: number; label: string; color: string };

const price = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 6 });

function makeMarkers(trades: V4Trade[], from: number, at: number) {
  const markers: Marker[] = [];
  for (const trade of trades) {
    if (trade.firedAt > at) continue;
    if (trade.firedAt >= from) markers.push({ key: trade.id + "decision", at: trade.firedAt,
      color: trade.filledAt === null ? "#94a3b8" : "#7dd3fc", label: trade.filledAt === null ? "見送り" : "発火" });
    if (trade.filledAt !== null && trade.filledAt >= from && trade.filledAt <= at) {
      markers.push({ key: trade.id + "fill", at: trade.filledAt, color: "#c4b5fd", label: "モデル約定" });
    }
    if (trade.exitAt !== null && trade.exitAt >= from && trade.exitAt <= at) {
      const pnl = trade.netJpy!;
      markers.push({ key: trade.id + "exit", at: trade.exitAt,
        color: pnl > 0 ? "#34d399" : pnl < 0 ? "#fb7185" : "#fde68a",
        label: pnl > 0 ? "決済・勝ち" : pnl < 0 ? "決済・負け" : "決済・引き分け" });
    }
  }
  return markers;
}

function SymbolChart({ run, symbol, at, trades, expanded, toggle }: {
  run: V4Run; symbol: string; at: number; trades: V4Trade[]; expanded: boolean; toggle: () => void;
}) {
  const from = at - 47 * HOUR;
  const rows = run.candles[symbol] ?? [];
  let first = 0, last = rows.length;
  while (first < last) {
    const middle = (first + last) >>> 1;
    if (rows[middle].at < from) first = middle + 1;
    else last = middle;
  }
  const bars = rows.slice(first, first + 48).filter(bar => bar.at <= at);
  const current = bars.at(-1);
  const min = Math.min(...bars.map(b => b.low)), max = Math.max(...bars.map(b => b.high));
  const span = Math.max(min * 0.0001, max - min);
  const y = (p: number) => 83 - 69 * (p - min) / span;
  const x = (time: number) => 5 + (time - from) * 230 / (47 * HOUR);
  const markers = makeMarkers(trades, from, at);
  const missing = rows.length === 0 || !current || (at - current.at >= HOUR);
  return <article onDoubleClick={toggle} aria-label={symbol + " チャートカード"}
    className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border border-sky-900/70 bg-[#0b1a2e] p-2.5 sm:p-3">
    <header className="flex flex-wrap items-center justify-between gap-1">
      <h3 className={"flex items-center gap-1.5 font-bold tracking-wide text-sky-100 " + (expanded ? "text-xl" : "text-sm")}>
        {expanded && <CandlestickChart aria-hidden size={18} className="text-sky-300" />}{symbol}
      </h3>
      <button type="button" aria-label={expanded ? "一覧に戻る" : symbol + " を拡大"} onClick={toggle}
        onDoubleClick={event => event.stopPropagation()} className="inline-flex items-center gap-1 rounded-md border border-sky-700/75 px-2 py-1 text-xs font-semibold text-sky-200 hover:bg-sky-800/40 focus-visible:outline-2 focus-visible:outline-sky-300">
        {expanded ? <Minimize2 size={13} aria-hidden /> : <Maximize2 size={13} aria-hidden />}{expanded ? "一覧に戻る" : "拡大"}
      </button>
    </header>
    {current ? <svg viewBox="0 0 240 95" preserveAspectRatio={expanded ? "xMidYMid meet" : "none"} role="img"
      aria-label={symbol + " の確定1時間足" + (missing ? "・時点の足は欠損" : "")}
      className={"mt-2 w-full rounded-md bg-[#081526] " + (expanded ? "max-h-[58dvh]" : "min-h-[54px] flex-1")}>
      {[18, 39, 60, 81].map(pos => <path key={pos} d={"M0 " + pos + "H240"} stroke="#203850" strokeWidth=".65" />)}
      {[5, 61, 119, 177, 235].map(pos => <path key={pos} d={"M" + pos + " 0V94"} stroke="#1b3147" strokeWidth=".6" />)}
      {bars.map(c => {
        const cx = x(c.at), color = c.close >= c.open ? "#37d4ae" : "#fb7185";
        return <g key={c.at}>
          <title>{v4Label(c.at)} O {price.format(c.open)} H {price.format(c.high)} L {price.format(c.low)} C {price.format(c.close)}</title>
          <line x1={cx} x2={cx} y1={y(c.high)} y2={y(c.low)} stroke={color} strokeWidth=".7" />
          <rect x={cx - 1.2} y={Math.min(y(c.open), y(c.close))} width="2.4"
            height={Math.max(.7, Math.abs(y(c.open) - y(c.close)))} fill={color} />
        </g>;
      })}
      <path d="M235 4V91" stroke="#94bdda" opacity=".7" strokeDasharray="1.5 2" strokeWidth=".7" />
      {markers.map(m => <circle key={m.key} cx={x(m.at)} cy={m.label.startsWith("決済") ? 8 : m.label === "モデル約定" ? 84 : 91}
        r={expanded ? 2 : 1.8} fill={m.color}><title>{v4Label(m.at)} {m.label}</title></circle>)}
      {expanded && [max, (max + min) / 2, min].map((p, i) =>
        <text key={i} x="232" y={Math.max(9, y(p) - 2)} textAnchor="end" fill="#a8c7e0" fontSize="5">{price.format(p)}</text>)}
    </svg> : <p className="flex min-h-[54px] flex-1 items-center justify-center text-xs text-amber-200/85">確定足データなし</p>}
    <div className="mt-1 flex justify-between gap-1 text-[10px] text-slate-400">
      <span>{missing ? "この時点の足を未取得" : v4Label(current!.at)}</span>
      {current && <span className="font-mono text-sky-100">{price.format(current.close)}</span>}
    </div>
  </article>;
}

export function V4ChartGrid({ run, at, symbol, onSymbol, mode }: {
  run: V4Run; at: number; symbol: string | null; onSymbol: (symbol: string | null) => void; mode: GridMode;
}) {
  const tradesBySymbol = useMemo(() => {
    const bySymbol = new Map<string, V4Trade[]>();
    for (const trade of run.trades) {
      const trades = bySymbol.get(trade.symbol);
      if (trades) trades.push(trade);
      else bySymbol.set(trade.symbol, [trade]);
    }
    return bySymbol;
  }, [run.trades]);
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    const media = window.matchMedia("(min-width: 1280px)");
    const update = () => setCompact(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const columns = mode === "three" ? "lg:grid-cols-3" : mode === "four" ? "lg:grid-cols-4" : "lg:grid-cols-4 xl:grid-cols-5";
  const useFit = !symbol && mode === "fit" && compact;
  return <div aria-label="V4の対象通貨チャート" className={"grid min-w-0 grid-cols-1 gap-2.5 " + (symbol ? "" : "sm:grid-cols-2 " + columns)}
    style={useFit ? { height: "min(62dvh, 635px)", gridAutoRows: "minmax(0, 1fr)" } : undefined}>
    {(symbol ? [symbol] : run.symbols).map(pair => <SymbolChart key={pair} run={run} symbol={pair} at={at}
      trades={tradesBySymbol.get(pair) ?? []} expanded={symbol === pair} toggle={() => onSymbol(symbol === pair ? null : pair)} />)}
  </div>;
}
