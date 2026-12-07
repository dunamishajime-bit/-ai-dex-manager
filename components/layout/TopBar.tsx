"use client";

import { usePathname } from "next/navigation";
import { Bell, CreditCard, ShieldAlert, Wallet } from "lucide-react";

import { useCurrency } from "@/context/CurrencyContext";
import { useSimulation } from "@/context/SimulationContext";
import { cn } from "@/lib/utils";
import { SITE_BRAND_NAME } from "@/lib/site-access";
import { useOperationSummary } from "@/hooks/useOperationSummary";
import { useFilterPassFanfare } from "@/hooks/useFilterPassFanfare";
import { orderAvailabilityLabel } from "@/lib/hp-order-availability";


const PAGE_TITLES: Record<string, string> = {
  "/realtime": "リアルタイム",
  "/": "ホーム",
  "/positions": "\u30c0\u30c3\u30b7\u30e5\u30dc\u30fc\u30c9",
  "/decision-status": "判定状況",
  "/wallets": "運用ウォレット",
  "/performance": "成績",
  "/settings": "設定",
  "/admin": "管理",
  "/history": "トレード履歴",
};

export function TopBar() {
  const pathname = usePathname();
  const { currency, symbol } = useCurrency();
  const { riskStatus } = useSimulation();
  const summary=useOperationSummary();
  const fanfare = useFilterPassFanfare(summary);
  const notificationText = fanfare.state === "on" ? "通知音オン"
    : fanfare.state === "loading" ? "通知音を準備中"
    : fanfare.state === "retry" ? "通知音を再開" : "通知";
  const title=PAGE_TITLES[pathname||"/"]||SITE_BRAND_NAME;
  const riskLabel=summary?.sharedHold===true?"共有保護中":summary?.sharedHold!==false?"未確認":riskStatus==="CRITICAL"?"警戒":riskStatus==="CAUTION"?"注意":"共有保護なし";
  const liveCount=summary?.runners.filter(r=>r.status==="LIVE").length;
  const monitorCount=summary?.runners.filter(r=>r.status==="MONITOR").length;
  const liveLabel=summary?`${liveCount} 稼働 / ${monitorCount} 監視`:"未確認";
  const liveClass="border-sky-400/30 bg-sky-500/10 text-sky-100";
  return (
    <header className="sticky top-0 z-30 border-b border-white/6 bg-[linear-gradient(180deg,rgba(5,8,12,0.92),rgba(4,6,10,0.78))] px-3 py-3 backdrop-blur-2xl md:px-4">
      <div className="flex flex-wrap items-center gap-2 md:gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.28em] text-gold-100/70">
            <ShieldAlert className="h-3.5 w-3.5 text-gold-100" />
            {title}
          </div>
          <h1 className="mt-0.5 truncate text-lg font-black tracking-tight text-white md:text-xl">
            {SITE_BRAND_NAME}
          </h1>
        </div>

        <div className="hidden items-center gap-2 md:flex">
          <span className="rounded-full border border-gold-400/20 bg-white/[0.04] px-3 py-1 text-[10px] font-semibold text-white/80">
            表示通貨: {currency}
          </span>
          <span className="rounded-full border border-gold-400/20 bg-white/[0.04] px-3 py-1 text-[10px] font-semibold text-white/80">
            基準: {symbol}
          </span>
          <span title="Runnerの観測状態。注文許可とは別です。" className={cn("rounded-full border px-3 py-1 text-[10px] font-semibold", liveClass)}>Runner: {liveLabel}</span>
          <span
            className={cn(
              "rounded-full border px-3 py-1 text-[10px] font-semibold",
              riskStatus === "CRITICAL"
                ? "border-rose-400/25 bg-rose-500/10 text-rose-100"
                : riskStatus === "CAUTION"
                  ? "border-amber-400/25 bg-amber-500/10 text-amber-100"
                  : "border-gold-400/20 bg-white/[0.04] text-white/82",
            )}
          >
            リスク: {riskLabel}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void fanfare.toggle()}
            aria-pressed={fanfare.state === "on"}
            title={fanfare.state === "on" ? "フィルター通過の通知音をオフにする" : "フィルター通過の通知音をオンにして試聴する"}
            className="rounded-full border border-white/10 bg-white/[0.04] px-3 py-2 text-xs font-semibold text-white/80"
          >
            <Bell className="mr-1 inline h-3.5 w-3.5" />
            {notificationText}
          </button>
          <span title="有効なRunner個別許可。実際の発注には各Runnerの判定と保護条件が必要です。" className={cn("rounded-full border px-3 py-2 text-xs font-semibold", liveClass)}>発注: {orderAvailabilityLabel(summary?.orderAvailability)}</span>
          <button
            type="button"
            className="rounded-full border border-gold-400/20 bg-[linear-gradient(90deg,rgba(56,189,248,0.14),rgba(37,99,235,0.08))] px-3 py-2 text-xs font-semibold text-white"
          >
            <CreditCard className="mr-1 inline h-3.5 w-3.5" />
            {symbol} 表示
          </button>
        </div>
      </div>
    </header>
  );
}
