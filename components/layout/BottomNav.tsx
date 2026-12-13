"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart3, CalendarDays, FileText, Home, MessageCircle, Settings, Wallet } from "lucide-react";

import { RUFUS_SIGN_IN_URL } from "@/lib/site-access";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { icon: Home, label: "ホーム", href: "/" },
  { icon: BarChart3, label: "ダッシュ", href: "/positions" },
  { icon: BarChart3, label: "BT検証", href: "/bt-verification" },
  { icon: BarChart3, label: "判定状況", href: "/decision-status" },
  { icon: MessageCircle, label: "ルーファス", href: RUFUS_SIGN_IN_URL, external: true },
  { icon: Wallet, label: "ウォレット", href: "/wallets" },
  { icon: CalendarDays, label: "損益", href: "/performance" },
  { icon: FileText, label: "履歴", href: "/history" },
  { icon: BarChart3, label: "LIVE承認", href: "/production-approval" },
  { icon: Settings, label: "設定", href: "/settings" },
] as const;

export function BottomNav() {
  return (
    <nav className="fixed bottom-0 left-0 right-0 z-50 border-t border-[#338dc5]/30 bg-[#081a30]/95 backdrop-blur-xl safe-area-bottom md:hidden">
      <div className="flex items-stretch overflow-x-auto overscroll-x-contain [scrollbar-width:none]">
        {NAV_ITEMS.map((item) => (
          <BottomNavItem key={item.href} {...item} />
        ))}
      </div>
    </nav>
  );
}

function BottomNavItem(item: (typeof NAV_ITEMS)[number]) {
  const { icon: Icon, label, href } = item;
  const pathname = usePathname();
  const isActive = pathname === href || (href === "/history" && pathname.startsWith("/history/"));
  const external = "external" in item;
  const MenuLink = external ? "a" : Link;

  return (
    <MenuLink
      href={href}
      referrerPolicy={external ? "no-referrer" : undefined}
      className={cn(
        "relative flex min-w-[48px] flex-1 flex-col items-center justify-center gap-1 px-1 py-2 text-center transition-all duration-200",
        isActive ? "text-[#8ad9ff]" : "text-white/45 hover:text-white/72 active:text-[#8ad9ff]",
      )}
    >
      {isActive ? <div className="absolute left-1/2 top-0 h-0.5 w-8 -translate-x-1/2 rounded-full bg-[#42c6ff]" /> : null}
      <Icon className="h-5 w-5" />
      <span className="text-[9px] leading-none">{label}</span>
    </MenuLink>
  );
}
