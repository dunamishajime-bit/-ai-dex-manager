"use client";

import { useEffect, useMemo, useState } from "react";
import { Download, ExternalLink, RefreshCw, CalendarDays } from "lucide-react";
import Link from "next/link";

import { HistoryAnalyticsNav } from "@/components/features/HistoryAnalyticsNav";
import { Card } from "@/components/ui/Card";
import { useCurrency } from "@/context/CurrencyContext";
import { displayTradePnlUsd } from "@/lib/trade-pnl";
import { formatTradeHistoryAttributionLabel, getTradeHistoryAttributionTone } from "@/lib/trade-history-attribution";

type TradeHistoryEntry = {
  id: string;
  executedAt: string;
  walletId: string;
  walletAddress: string;
  chainId: number;
  txHash: string;
  provider?: string;
  orderId?: string;
  tradeId?: string;
  action: "BUY" | "SELL";
  sourceSymbol: string;
  destSymbol: string;
  sourceAmount: number;
  destAmount: number;
  sourceUsdValue: number;
  destUsdValue: number;
  entryPriceUsd?: number;
  exitPriceUsd?: number;
  realizedPnlUsd?: number;
  realizedPnlPct?: number;
  reason: string;
  openedAt?: string;
  closedAt?: string;
  tradeStatus?: "open" | "closed" | "unmatched_exit";
  positionVerified?: boolean;
  positionSide?: "BOTH" | "LONG" | "SHORT";
  strategyId?: "V12" | "V52" | "PENGU" | "QUALITY102" | "FET" | "HYPE" | "UNKNOWN";
  commission?: number;
  netPnlUsd?: number;
  attribution?: {
    classification: "logic" | "alternate-route" | "test-order" | "unknown";
    logicLabel?: string;
    routeLabel?: string;
    ranking?: number;
    evidence: "explicit" | "symbol-inference" | "negative-pnl-no-logic" | "unavailable";
  };
  exitCause?: "STRATEGY" | "PROTECTION" | "KILL_SWITCH" | "RISK_FORCED_EXIT" | "RECOVERY_TIMEOUT" | "MANUAL" | "UNKNOWN";
  exitCauseDetail?: string;
};

function formatNumber(value?: number, digits = 2) {
  if (value === undefined || value === null || Number.isNaN(value)) return "-";
  return value.toLocaleString("ja-JP", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  });
}

function formatJpyFromUsd(value: number | undefined, jpyRate: number, digits = 0) {
  if (value === undefined || value === null || Number.isNaN(value)) return "-";
  const converted = value * jpyRate;
  const sign = converted < 0 ? "-" : "";
  return `${sign}¥${Math.abs(converted).toLocaleString("ja-JP", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  })}`;
}

function explorerTxUrl(chainId: number, txHash: string) {
  if (chainId === 56) return `https://bscscan.com/tx/${txHash}`;
  if (chainId === 137) return `https://polygonscan.com/tx/${txHash}`;
  if (chainId === 1) return `https://etherscan.io/tx/${txHash}`;
  return `https://bscscan.com/tx/${txHash}`;
}

function hasExplorerTx(entry: Pick<TradeHistoryEntry, "provider" | "txHash">) {
  if (entry.provider === "AsterDex") return false;
  return /^0x[a-fA-F0-9]{32,}$/.test(entry.txHash);
}

function attributionClass(entry: TradeHistoryEntry) {
  switch (getTradeHistoryAttributionTone(entry.attribution)) {
    case "v12-v4":
      return "border-emerald-300/45 bg-emerald-400/15 text-emerald-100";
    case "v12":
      return "border-emerald-400/30 bg-emerald-500/10 text-emerald-200";
    case "v12-strong":
      return "border-lime-400/35 bg-lime-500/10 text-lime-200";
    case "v12-relaxed":
      return "border-teal-400/35 bg-teal-500/10 text-teal-200";
    case "v12-dynamic":
      return "border-green-300/35 bg-green-400/10 text-green-100";
    case "q102":
      return "border-violet-400/35 bg-violet-500/10 text-violet-200";
    case "q102-high-vol":
      return "border-purple-400/35 bg-purple-500/10 text-purple-200";
    case "q102-brk":
      return "border-indigo-400/35 bg-indigo-500/10 text-indigo-200";
    case "q102-mr":
      return "border-blue-400/35 bg-blue-500/10 text-blue-200";
    case "q102-pb":
      return "border-yellow-400/35 bg-yellow-500/10 text-yellow-200";
    case "q102-rev":
      return "border-pink-400/35 bg-pink-500/10 text-pink-200";
    case "pengu":
    case "pengu-long-v2":
      return "border-cyan-400/35 bg-cyan-500/10 text-cyan-200";
    case "recovery-v8":
      return "border-orange-400/35 bg-orange-500/10 text-orange-200";
    case "v64-dynamic":
      return "border-fuchsia-400/35 bg-fuchsia-500/10 text-fuchsia-200";
    case "short-v20":
      return "border-rose-400/35 bg-rose-500/10 text-rose-200";
    case "v52":
      return "border-sky-400/35 bg-sky-500/10 text-sky-200";
    case "v52-v11eq":
      return "border-blue-300/35 bg-blue-400/10 text-blue-100";
    case "v52-v50":
      return "border-cyan-300/35 bg-cyan-400/10 text-cyan-100";
    case "fet":
      return "border-amber-300/35 bg-amber-400/10 text-amber-100";
    case "hype":
      return "border-teal-300/35 bg-teal-400/10 text-teal-100";
    case "test-order":
      return "border-amber-400/30 bg-amber-500/10 text-amber-200";
    case "alternate-route":
      return "border-indigo-400/35 bg-indigo-500/10 text-indigo-200";
    case "logic":
      return "border-emerald-400/30 bg-emerald-500/10 text-emerald-200";
    default:
      return "border-white/15 bg-white/5 text-white/60";
  }
}

const LOGIC_COLOR_LEGEND = [
  ["V12 V4", "border-emerald-300/45 bg-emerald-400/15 text-emerald-100"],
  ["V12", "border-emerald-400/30 bg-emerald-500/10 text-emerald-200"],
  ["V12 Strong", "border-lime-400/35 bg-lime-500/10 text-lime-200"],
  ["V12 Relaxed", "border-teal-400/35 bg-teal-500/10 text-teal-200"],
  ["V12 Dynamic", "border-green-300/35 bg-green-400/10 text-green-100"],
  ["PENGU Long V2", "border-cyan-400/35 bg-cyan-500/10 text-cyan-200"],
  ["PENGU Recovery V8", "border-orange-400/35 bg-orange-500/10 text-orange-200"],
  ["PENGU V64 Dynamic", "border-fuchsia-400/35 bg-fuchsia-500/10 text-fuchsia-200"],
  ["PENGU Short V20", "border-rose-400/35 bg-rose-500/10 text-rose-200"],
  ["Q102 HIGH_VOL", "border-purple-400/35 bg-purple-500/10 text-purple-200"],
  ["Q102 BRK", "border-indigo-400/35 bg-indigo-500/10 text-indigo-200"],
  ["Q102 MR", "border-blue-400/35 bg-blue-500/10 text-blue-200"],
  ["Q102 PB", "border-yellow-400/35 bg-yellow-500/10 text-yellow-200"],
  ["Q102 REV", "border-pink-400/35 bg-pink-500/10 text-pink-200"],
  ["V52", "border-sky-400/35 bg-sky-500/10 text-sky-200"],
  ["HYPE LONG", "border-teal-300/35 bg-teal-400/10 text-teal-100"],
  ["テスト注文", "border-amber-400/30 bg-amber-500/10 text-amber-200"],
] as const;

function exitCauseLabel(entry: TradeHistoryEntry) {
  if (entry.tradeStatus !== "closed") return null;
  if (entry.exitCause === "KILL_SWITCH") return { label: "Kill Switch 強制決済", className: "border-red-400/50 bg-red-500/15 text-red-100" };
  if (entry.exitCause === "RISK_FORCED_EXIT") return { label: "Risk強制決済", className: "border-orange-400/45 bg-orange-500/15 text-orange-100" };
  if (entry.exitCause === "RECOVERY_TIMEOUT") return { label: "復旧猶予切れ決済", className: "border-amber-400/45 bg-amber-500/15 text-amber-100" };
  if (entry.exitCause === "PROTECTION") return { label: "損切/利確 保護決済", className: "border-sky-400/35 bg-sky-500/10 text-sky-100" };
  if (entry.exitCause === "MANUAL") return { label: "手動決済", className: "border-white/15 bg-white/5 text-white/65" };
  if (entry.exitCause === "STRATEGY") return { label: "ロジック決済", className: "border-white/15 bg-white/5 text-white/65" };
  return { label: "決済原因未特定", className: "border-white/15 bg-white/5 text-white/45" };
}

export default function HistoryPage() {
  const { jpyRate } = useCurrency();
  const [entries, setEntries] = useState<TradeHistoryEntry[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [historyNotice, setHistoryNotice] = useState<string | null>(null);
  const [historySource, setHistorySource] = useState<string>("確認中");
  const [officialCount, setOfficialCount] = useState(0);
  const [sourceIncomplete, setSourceIncomplete] = useState(false);

  const loadEntries = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await fetch("/api/system/trade-history", { cache: "no-store" });
      if (!response.ok) throw new Error("履歴の読み込みに失敗しました。");
      const data = await response.json();
      setEntries(Array.isArray(data.entries) ? data.entries : []);
      setHistoryNotice(typeof data.historyNotice === "string" ? data.historyNotice : null);
      setHistorySource(typeof data.source === "string" ? data.source : "未取得");
      setOfficialCount(Number(data.officialTradeCount || 0));
      setSourceIncomplete(data.sourceIncomplete === true);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "履歴の読み込みに失敗しました。");
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void loadEntries();
  }, []);

  const visibleEntries = useMemo(
    () => entries.filter((entry) => Number(entry.sourceAmount || 0) > 0.0000001 || Number(entry.destAmount || 0) > 0.0000001),
    [entries],
  );

  // Aster returns one row per fill. Group rows with an identical venue orderId
  // for the visible order sum; it is not the requested order size or leverage.
  const fillOrderTotals = useMemo(() => {
    const sums = new Map<string, number>();
    for (const entry of visibleEntries) {
      if (!entry.orderId || entry.provider !== "AsterDex") continue;
      const key = entry.orderId + ":" + entry.action + ":" + entry.sourceSymbol + ":" + entry.destSymbol;
      const value = Math.max(Number(entry.sourceUsdValue || 0), Number(entry.destUsdValue || 0));
      if (Number.isFinite(value) && value >= 0) sums.set(key, (sums.get(key) || 0) + value);
    }
    return sums;
  }, [visibleEntries]);

  const summary = useMemo(() => {
    const sells = visibleEntries
      .map((entry) => ({ entry, pnlUsd: displayTradePnlUsd(entry) }))
      .filter(({ entry, pnlUsd }) => entry.tradeStatus === "closed" && pnlUsd !== undefined);
    const realizedPnlUsd = sells.reduce((sum, { pnlUsd }) => sum + Number(pnlUsd || 0), 0);
    const wins = sells.filter(({ pnlUsd }) => Number(pnlUsd || 0) > 0).length;
    const walletAddress = visibleEntries[0]?.walletAddress || "-";

    return {
      walletAddress,
      totalTrades: visibleEntries.length,
      realizedPnlUsd,
      winRate: sells.length > 0 ? (wins / sells.length) * 100 : 0,
    };
  }, [visibleEntries]);

  const handleExport = () => {
    const headers = [
      "executedAt",
      "walletAddress",
      "action",
      "sourceSymbol",
      "destSymbol",
      "sourceAmount",
      "destAmount",
      "sourceUsdValue",
      "destUsdValue",
      "entryPriceUsd",
      "exitPriceUsd",
      "realizedPnlUsd",
      "netPnlUsd",
      "realizedPnlPct",
      "exitCause",
      "executionClassification",
      "logicLabel",
      "routeLabel",
      "ranking",
      "classificationEvidence",
      "txHash",
    ];

    const rows = visibleEntries.map((entry) =>
      [
        entry.executedAt,
        entry.walletAddress,
        entry.action,
        entry.sourceSymbol,
        entry.destSymbol,
        entry.sourceAmount,
        entry.destAmount,
        entry.sourceUsdValue,
        entry.destUsdValue,
        entry.entryPriceUsd ?? "",
        entry.exitPriceUsd ?? "",
        entry.realizedPnlUsd ?? "",
        entry.netPnlUsd ?? "",
        entry.realizedPnlPct ?? "",
        entry.exitCause ?? "",
        entry.attribution?.classification ?? "unknown",
        entry.attribution?.logicLabel ?? "",
        entry.attribution?.routeLabel ?? "",
        entry.attribution?.ranking ?? "",
        entry.attribution?.evidence ?? "unavailable",
        entry.txHash,
      ].map(value => '"' + String(value).replace(/"/g, '""') + '"').join(","),
    );

    const csvContent = `data:text/csv;charset=utf-8,${[headers.join(","), ...rows].join("\n")}`;
    const link = document.createElement("a");
    link.href = encodeURI(csvContent);
    link.download = "disdex-trade-history.csv";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  return (
    <div className="p-6 space-y-6">
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="text-2xl font-bold bg-gradient-to-r from-white via-gold-200 to-gold-500 bg-clip-text text-transparent">
            トレード履歴
          </h1>
          <p className="mt-2 text-sm text-gray-400">
            約定履歴と、ローカル ledger ベースの概算損益を時系列で確認できます。
          </p>
        </div>

        <div className="flex gap-2">
          <Link
            href="/performance"
            className="flex items-center gap-2 rounded-lg border border-gold-500/40 bg-gold-500/10 px-4 py-2 text-sm text-gold-300 transition-colors hover:bg-gold-500/20"
          >
            <CalendarDays className="h-4 w-4" />
            日別損益カレンダー
          </Link>
          <button
            onClick={() => void loadEntries()}
            className="flex items-center gap-2 rounded-lg border border-white/10 bg-white/5 px-4 py-2 text-sm text-white transition-colors hover:bg-white/10"
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
            再読み込み
          </button>
          <button
            onClick={handleExport}
            className="flex items-center gap-2 rounded-lg border border-gold-500/40 bg-gold-500/10 px-4 py-2 text-sm text-gold-300 transition-colors hover:bg-gold-500/20"
          >
            <Download className="h-4 w-4" />
            CSV出力
          </button>
        </div>
      </div>

      <HistoryAnalyticsNav />

      <div className="grid gap-4 md:grid-cols-4">
        <Card glow="gold" noHover>
          <div className="text-xs uppercase tracking-[0.2em] text-gray-500">対象口座</div>
          <div className="mt-2 break-all font-mono text-sm text-white">{summary.walletAddress}</div>
        </Card>
        <Card glow="gold" noHover>
          <div className="text-xs uppercase tracking-[0.2em] text-gray-500">取引件数</div>
          <div className="mt-2 text-2xl font-semibold text-white">{summary.totalTrades}</div>
        </Card>
        <Card glow="gold" noHover>
          <div className="text-xs uppercase tracking-[0.2em] text-gray-500">確定損益（手数料後）</div>
          <div className={`mt-2 text-2xl font-semibold ${summary.realizedPnlUsd >= 0 ? "text-emerald-400" : "text-red-400"}`}>
            {formatJpyFromUsd(summary.realizedPnlUsd, jpyRate)}
          </div>
        </Card>
        <Card glow="gold" noHover>
          <div className="text-xs uppercase tracking-[0.2em] text-gray-500">勝率</div>
          <div className="mt-2 text-2xl font-semibold text-white">{formatNumber(summary.winRate, 1)}%</div>
        </Card>
      </div>

      <div className="rounded-lg border border-amber-500/20 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">
        Asterの約定履歴を基準に表示し、約定手数料が取得できる取引はnet PnL（手数料控除後）で統一しています。funding、未実現損益、入出金は含みません。
      </div>

      <div className="flex flex-wrap gap-2 rounded-lg border border-white/10 bg-white/[0.03] px-4 py-3 text-xs text-white/70" aria-label="ロジック別カラー凡例">
        <span className="mr-1 self-center text-white/45">ロジック別カラー</span>
        {LOGIC_COLOR_LEGEND.map(([label, className]) => (
          <span key={label} className={`rounded-full border px-2 py-1 font-semibold ${className}`}>{label}</span>
        ))}
      </div>

      {historyNotice ? (
        <div className="rounded-lg border border-sky-500/25 bg-sky-500/10 px-4 py-3 text-sm text-sky-100">
          {historyNotice}
        </div>
      ) : null}

      <Card title="約定一覧" glow="gold">
        {error ? (
          <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}

        <div className="mb-3 text-xs text-white/60">
          履歴ソース: {historySource === "aster" ? "Aster取引所 約定履歴" : "ローカル台帳（取引所との一致未確認）"}
          {" / "}取引所確認済み約定: {officialCount}件
          {sourceIncomplete ? " / 一部未取得の可能性があります" : ""}
          {" / "}1行は1約定です。同じ注文IDの行は部分約定を含みます。
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1720px] text-left text-sm">
            <thead className="border-b border-white/10 text-xs uppercase text-gray-400">
              <tr>
                <th className="px-3 py-3">日時</th>
                <th className="px-3 py-3">建玉・履歴状態</th>
                <th className="px-3 py-3">売買</th>
                <th className="px-3 py-3">通貨</th>
                <th className="px-3 py-3">発火ロジック / 経路</th>
                <th className="px-3 py-3">決済原因</th>
                <th className="px-3 py-3">数量</th>
                <th className="px-3 py-3">1約定の金額</th>
                <th className="px-3 py-3">同注文の約定合計</th>
                <th className="px-3 py-3">取得単価</th>
                <th className="px-3 py-3">決済単価</th>
                <th className="px-3 py-3">損益額</th>
                <th className="px-3 py-3">損益率</th>
                <th className="px-3 py-3">Tx</th>
              </tr>
            </thead>
            <tbody>
              {visibleEntries.map((entry) => (
                <tr key={entry.id} className="border-b border-white/5 align-top text-gray-200">
                  <td className="px-3 py-4 font-mono text-xs text-gray-300">
                    {new Date(entry.executedAt).toLocaleString("ja-JP")}
                  </td>
                  <td className="px-3 py-4 text-xs text-white/70">{entry.tradeStatus === "closed" ? "\u6c7a\u6e08\u6e08\u307f" : entry.tradeStatus === "open" && entry.positionVerified !== false ? "\u5efa\u7389\u7167\u5408\u6e08\u307f" : entry.tradeStatus === "open" ? "\u904e\u53bb\u5c65\u6b74\uff08\u73fe\u4fdd\u6709\u306a\u3057\uff09" : "\u7167\u5408\u4e0d\u4e00\u81f4"}</td>
                  <td className={`px-3 py-4 font-semibold ${entry.action === "BUY" ? "text-emerald-400" : "text-red-400"}`}>
                    {entry.action === "BUY" ? "買い" : "売り"}
                  </td>
                  <td className="px-3 py-4">
                    <div className="font-semibold text-white">
                      {entry.destSymbol} / {entry.sourceSymbol}
                    </div>
                    <div className="mt-1 text-xs text-gray-500">{entry.reason}</div>
                  </td>
                  <td className="px-3 py-4">
                    <span className={`inline-flex rounded-full border px-2 py-1 text-[11px] font-semibold ${attributionClass(entry)}`}>
                      {formatTradeHistoryAttributionLabel(entry)}
                    </span>
                    {entry.attribution?.evidence === "symbol-inference" ? (
                      <div className="mt-1 text-[10px] text-white/40">通貨ベース推定。entry時点の発火証拠は未保存</div>
                    ) : null}
                  </td>
                  <td className="px-3 py-4">{exitCauseLabel(entry) ? <><span className={"inline-flex rounded-full border px-2 py-1 text-[10px] font-semibold " + exitCauseLabel(entry)!.className}>{exitCauseLabel(entry)!.label}</span>{entry.exitCauseDetail ? <div className="mt-1 max-w-[220px] text-[10px] leading-4 text-white/40">{entry.exitCauseDetail}</div> : null}</> : <span className="text-xs text-white/35">—</span>}</td>
                  <td className="px-3 py-4 font-mono text-xs">
                    <div>
                      {formatNumber(entry.sourceAmount, 6)} {entry.sourceSymbol}
                    </div>
                    <div className="mt-1 text-gray-500">
                      → {formatNumber(entry.destAmount, 6)} {entry.destSymbol}
                    </div>
                  </td>
                  <td className="px-3 py-4 font-mono text-xs text-white">
                    {formatNumber(Math.max(Number(entry.sourceUsdValue || 0), Number(entry.destUsdValue || 0)), 4)} USDT
                    <div className="mt-1 text-white/45">{formatJpyFromUsd(Math.max(Number(entry.sourceUsdValue || 0), Number(entry.destUsdValue || 0)), jpyRate)}</div>
                  </td>
                  <td className="px-3 py-4 font-mono text-xs text-white/75">
                    {entry.orderId && entry.provider === "AsterDex"
                      ? formatNumber(fillOrderTotals.get(entry.orderId + ":" + entry.action + ":" + entry.sourceSymbol + ":" + entry.destSymbol), 4) + " USDT"
                      : "注文ID未取得"}
                    <div className="mt-1 text-white/40">表示済み約定の合計。注文要求数量ではありません。</div>
                  </td>
                  <td className="px-3 py-4 font-mono text-xs text-white">{formatJpyFromUsd(entry.entryPriceUsd, jpyRate, 2)}</td>
                  <td className="px-3 py-4 font-mono text-xs text-white">
                    {formatJpyFromUsd(entry.exitPriceUsd, jpyRate, 2)}
                    {entry.exitCause === "MANUAL" && entry.exitPriceUsd !== undefined ? (
                      <div className="mt-1 text-white/55">{formatNumber(entry.exitPriceUsd, 8)} USDT</div>
                    ) : null}
                  </td>
                  <td
                    className={`px-3 py-4 font-mono text-xs font-semibold ${
                      Number(displayTradePnlUsd(entry) || 0) > 0
                        ? "text-emerald-400"
                      : Number(displayTradePnlUsd(entry) || 0) < 0
                          ? "text-red-400"
                          : "text-gray-500"
                    }`}
                  >
                    {formatJpyFromUsd(displayTradePnlUsd(entry), jpyRate)}
                  </td>
                  <td
                    className={`px-3 py-4 font-mono text-xs font-semibold ${
                      Number(entry.realizedPnlPct || 0) > 0
                        ? "text-emerald-400"
                        : Number(entry.realizedPnlPct || 0) < 0
                          ? "text-red-400"
                          : "text-gray-500"
                    }`}
                  >
                    {entry.realizedPnlPct !== undefined ? `${formatNumber(entry.realizedPnlPct, 2)}%` : "-"}
                  </td>
                  <td className="px-3 py-4 font-mono text-xs">
                    {hasExplorerTx(entry) ? (
                      <a
                        href={explorerTxUrl(entry.chainId, entry.txHash)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-gold-300 hover:text-gold-200"
                      >
                        {entry.txHash.slice(0, 8)}...{entry.txHash.slice(-6)}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-white/75">
                        {entry.provider || "venue"} / {entry.txHash.slice(0, 18)}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
              {!isLoading && visibleEntries.length === 0 ? (
                <tr>
                  <td colSpan={14} className="px-3 py-10 text-center text-sm text-gray-500">
                    表示できるトレード履歴がありません。
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
