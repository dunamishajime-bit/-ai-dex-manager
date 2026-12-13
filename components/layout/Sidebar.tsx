"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart3, CalendarDays, FileText, Home, LogOut, MessageCircle, Settings, ShieldCheck, Wallet } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { cn } from "@/lib/utils";
import { RUFUS_SIGN_IN_URL, SITE_BRAND_NAME } from "@/lib/site-access";

const NAV_ITEMS = [
  { href: "/", label: "ホーム", icon: Home },
  { href: "/positions", label: "ダッシュボード", icon: BarChart3 },
  { href: "/bt-verification", label: "BT検証", icon: BarChart3 },
  { href: "/decision-status", label: "判定状況", icon: BarChart3 },
  { href: RUFUS_SIGN_IN_URL, label: "ルーファス", icon: MessageCircle, external: true },
  { href: "/decision-status/fet", label: "FET 判定", icon: BarChart3 },
  { href: "/decision-status/hype", label: "HYPE 判定", icon: BarChart3 },
  { href: "/wallets", label: "運用ウォレット", icon: Wallet },
  { href: "/performance", label: "損益カレンダー", icon: CalendarDays },
  {
    href: "/history",
    label: "トレード履歴",
    icon: FileText,
    children: [
      { href: "/history/performance", label: "損益集計", icon: BarChart3 },
      { href: "/history/v12", label: "V12", icon: BarChart3 },
      { href: "/history/pengu", label: "PENGU", icon: BarChart3 },
      { href: "/history/q102", label: "Q102", icon: BarChart3 },
      { href: "/history/fet", label: "FET", icon: BarChart3 },
      { href: "/history/hype", label: "HYPE", icon: BarChart3 },
      { href: "/history/v52", label: "V52", icon: BarChart3 },
    ],
  },
  { href: "/production-approval", label: "LIVE切替承認", icon: ShieldCheck },
  { href: "/settings", label: "設定", icon: Settings },
] as const;

export function Sidebar() {
  const pathname = usePathname();
  const { logout } = useAuth();

  return (
    <aside className="custom-scrollbar hidden min-h-0 w-[188px] shrink-0 overflow-y-auto bg-[#07182e] px-3 py-4 md:flex md:flex-col [&>*]:shrink-0">
      <div className="rounded-[20px] border border-[#2868a0] bg-[linear-gradient(180deg,rgba(21,58,95,0.92),rgba(8,28,52,0.96))] px-4 py-3 shadow-[0_0_24px_rgba(0,0,0,0.28)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-full border border-[#368bc9] bg-[#0c2c4d] text-sm font-bold text-[#c5f2ff]">D</div>
          <div className="min-w-0">
            <div className="truncate text-[11px] font-bold text-white">{SITE_BRAND_NAME}</div>
            <div className="mt-1 text-[10px] font-semibold uppercase tracking-[0.18em] text-[#9ac7ed]">Personal</div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-[#9ac7ed]">Operations Console</div>
          </div>
        </div>
      </div>

      <div className="mt-4 rounded-[20px] border border-[#1e4167] bg-[linear-gradient(180deg,rgba(10,29,52,0.98),rgba(6,21,42,0.98))] px-2 py-3">
        <div className="px-3 pb-2 text-[11px] font-bold text-white/76">メニュー</div>
        <nav className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const children = "children" in item ? item.children : undefined;
            const active = pathname === item.href || (item.href === "/history" && pathname.startsWith("/history/"));
            const external = "external" in item;
            const MenuLink = external ? "a" : Link;
            return (
              <div key={item.href}>
                <MenuLink
                  href={item.href}
                  referrerPolicy={external ? "no-referrer" : undefined}
                  className={cn(
                    "flex items-center gap-3 rounded-[14px] border px-3 py-3 text-[13px] font-semibold transition-colors",
                    active
                      ? "border-[#42b6f3] bg-[linear-gradient(90deg,rgba(32,130,208,0.68),rgba(15,63,117,0.65))] text-white"
                      : "border-transparent text-white/78 hover:border-white/8 hover:bg-white/[0.03] hover:text-white",
                  )}
                >
                  <item.icon className={cn("h-4 w-4", active ? "text-[#c0f0ff]" : "text-white/55")} />
                  <span>{item.label}</span>
                </MenuLink>
                {children && active ? (
                  <div className="ml-4 mt-1 space-y-1 border-l border-white/10 pl-2">
                    {children.map((child) => {
                      const childActive = pathname === child.href;
                      return (
                        <Link
                          key={child.href}
                          href={child.href}
                          className={cn(
                            "flex items-center gap-2 rounded-xl px-2 py-2 text-[11px] font-semibold transition-colors",
                            childActive ? "bg-[#1e6ca9]/35 text-[#c0f0ff]" : "text-white/52 hover:bg-white/[0.04] hover:text-white/80",
                          )}
                        >
                          <child.icon className="h-3.5 w-3.5" />
                          <span>{child.label}</span>
                        </Link>
                      );
                    })}
                  </div>
                ) : null}
              </div>
            );
          })}
        </nav>
      </div>

      <div className="mt-auto rounded-[18px] border border-[#8a8a8a] bg-[linear-gradient(180deg,rgba(17,20,23,0.96),rgba(9,11,14,0.98))] px-4 py-4 text-[11px] leading-6 text-white/78">
        <div className="mb-2 text-[11px] font-bold text-white">運用メモ</div>
        <p>運用ウォレットの作成と入金確認は、このサイト内で順番に進められます。</p>
        <p>売買の状況と履歴は、ダッシュボードとトレード履歴で確認できます。</p>
        <p>認証や基本設定の見直しは、設定ページから進めてください。</p>
      </div>

      <button
        type="button"
        onClick={logout}
        className="mt-4 flex items-center justify-center gap-2 rounded-[16px] border border-[#5b2736] bg-[linear-gradient(180deg,rgba(61,23,33,0.92),rgba(44,15,24,0.96))] px-4 py-3 text-sm font-semibold text-[#f1d7de] transition hover:brightness-110"
      >
        <LogOut className="h-4 w-4" />
        ログアウト
      </button>
    </aside>
  );
}
