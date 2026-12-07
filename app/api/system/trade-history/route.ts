import { NextRequest, NextResponse } from "next/server";

import { buildAsterTradeHistoryResponse, loadAsterTradeHistory } from "@/lib/server/aster-trade-history";
import { loadTradeHistoryEntries } from "@/lib/server/trade-history-db";
import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";

export const dynamic = "force-dynamic";

/**
 * This is an OWNER-only, read-only history view. The local trade ledger alone
 * cannot show all Aster fills (e.g. a newly filled XRP order). Never label
 * bundled/legacy ledger records as official exchange confirmations.
 */
export async function GET(req: NextRequest) {
  if (!requestHasSignedOwnerSession(req)) {
    return NextResponse.json({ ok: false, error: "ログインが必要です。" }, { status: 401 });
  }
  try {
    const [official, localTradeCount] = await Promise.all([
      loadAsterTradeHistory(),
      loadTradeHistoryEntries().then(entries => entries.length).catch(() => null),
    ]);
    // Count legacy rows for compatibility, but do not merge them into official fills.
    return NextResponse.json(buildAsterTradeHistoryResponse(official, localTradeCount),
      { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    return NextResponse.json({
      ok: false,
      error: "取引履歴の照合に失敗しました。",
      detail: error instanceof Error ? error.message : "Unknown history error",
    }, { status: 503, headers: { "Cache-Control": "private, no-store" } });
  }
}
