import { createHash } from "node:crypto";
import type { AsterDexUserTrade } from "@/lib/server/asterdex/client";
import { loadOfficialHistorySnapshot, type OfficialHistorySnapshot, type OfficialHistoryObservation } from "@/lib/aster-official-history-snapshot";
import type { TradeHistoryEntry } from "@/lib/server/trade-history-db";
import { DIST_TERMINAL_LIVE_CONFIG as liveConfig } from "@/lib/disterminal-live-config";
import { deriveTradeHistoryAttribution, type TradeHistoryAttribution } from "@/lib/trade-history-attribution";
import { forcedExitCauseFromEvidence, loadFillLineageEvidence, routeFromFillEvidence, type FillLineageEvidence } from "@/lib/server/fill-lineage-evidence";

const Q102_HISTORY_SYMBOLS = [
  "AAVEUSDT", "APTUSDT", "ARBUSDT", "AVAXUSDT", "DOGEUSDT", "DOTUSDT",
  "ENAUSDT", "FETUSDT", "FILUSDT", "JUPUSDT", "LDOUSDT", "NEARUSDT",
  "ONDOUSDT", "OPUSDT", "RENDERUSDT", "SEIUSDT", "SOLUSDT", "SUIUSDT",
  "TAOUSDT", "TIAUSDT", "TRXUSDT", "UNIUSDT",
] as const;

const STABLE_ASSETS = new Set(["USDT", "USDC", "USDF", "BUSD", "FDUSD"]);
// The signed AAVE owner-close reconciliation verified these exact
// trade/order identities. Annotate the official rows without adding fills.
const AAVE_V4_ENTRY_DIGEST = "6670a8b6bbefe05283390b04c1b94cb8dae8655f99e7cfa83203de81333c11b6";
const AAVE_V4_MANUAL_CLOSE_DIGEST = "0e38871031122bf37c9fc53c8da45cb541c35ddaa59d22666d3b3163b29d7a28";

type Direction = "LONG" | "SHORT";
type StrategyId = NonNullable<TradeHistoryEntry["strategyId"]>;
type Lot = {
  quantity: number;
  costUsd: number;
  openedAt: string;
  strategyId: StrategyId;
  attribution: TradeHistoryAttribution;
};
type Book = { netQuantity: number; lots: Lot[] };
export type AsterTradeHistoryResult = {
  entries: TradeHistoryEntry[];
  source: "aster" | "unavailable";
  refreshedAt: string | null;
  checkedAt: string;
  historyFresh: boolean;
  historyComplete: false;
  error?: string;
};

function finite(value: unknown) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function baseSymbol(symbol: string) {
  return symbol.endsWith("USDT") ? symbol.slice(0, -4) : symbol;
}

function strategyForSymbol(symbol: string): StrategyId {
  if (/^(AMZN|META|MSFT|NVDA|TSLA)/.test(symbol)) return "V52";
  if (symbol === liveConfig.penguSymbol) return "PENGU";
  if (symbol === "FETUSDT" || symbol === "HYPEUSDT" || symbol === "ZECUSDT") return "UNKNOWN";
  if ((Q102_HISTORY_SYMBOLS as readonly string[]).includes(symbol)) return "QUALITY102";
  return "V12";
}

function strategyFromEvidence(evidence: FillLineageEvidence | undefined, fallback: StrategyId): StrategyId {
  const value = String(evidence?.strategyId || "").toUpperCase();
  if (value === "HYPE_LONG" || value.includes("HYPE_ZEC_HYPE_LONG")) return "HYPE";
  if (value.includes("QUALITY102") || value === "Q102") return "QUALITY102";
  if (value.includes("PENGU")) return "PENGU";
  if (value.includes("V52") || value.includes("V11EQ") || value.includes("V50")) return "V52";
  if (value.includes("FET")) return "FET";
  if (value.includes("V96")) return "V96";
  if (value.includes("V12")) return "V12";
  return fallback;
}

function attributionFromEvidence(strategyId: StrategyId, evidence: FillLineageEvidence | undefined, fallbackReason: string) {
  const route = routeFromFillEvidence(evidence);
  const evidenceReason = [
    evidence?.reason,
    evidence?.entryVersion,
    evidence?.family,
    route ? `route: ${route}` : undefined,
  ].filter(Boolean).join(" / ");
  return deriveTradeHistoryAttribution({
    source: "official-fill",
    strategyId,
    reason: evidenceReason || fallbackReason,
  });
}

function isEntry(direction: Direction, side: "BUY" | "SELL") {
  return direction === "LONG" ? side === "BUY" : side === "SELL";
}

function stableCommissionUsd(commission: number | undefined, asset: string | undefined) {
  return commission !== undefined && STABLE_ASSETS.has(String(asset || "").toUpperCase())
    ? commission
    : undefined;
}

function consumeLots(book: Book, quantity: number) {
  let remaining = quantity;
  let costUsd = 0;
  let openedAt: string | undefined;
  let strategyId: StrategyId | undefined;
  let attribution: TradeHistoryAttribution | undefined;

  while (remaining > 1e-10 && book.lots.length) {
    const lot = book.lots[0];
    const originalQuantity = lot.quantity;
    const matched = Math.min(remaining, originalQuantity);
    costUsd += lot.costUsd * (matched / originalQuantity);
    openedAt ||= lot.openedAt;
    strategyId ||= lot.strategyId;
    attribution ||= lot.attribution;
    lot.quantity -= matched;
    lot.costUsd -= lot.costUsd * (matched / originalQuantity);
    remaining -= matched;
    if (lot.quantity <= 1e-10) book.lots.shift();
  }

  return { costUsd, openedAt, matchedQuantity: quantity - remaining, strategyId, attribution };
}

function directionForTrade(trade: AsterDexUserTrade, currentNetQuantity: number): Direction {
  if (trade.positionSide === "LONG") return "LONG";
  if (trade.positionSide === "SHORT") return "SHORT";
  const side = trade.side === "SELL" ? "SELL" : "BUY";
  if (currentNetQuantity > 1e-10) return "LONG";
  if (currentNetQuantity < -1e-10) return "SHORT";
  return side === "BUY" ? "LONG" : "SHORT";
}

function toHistoryEntry(
  trade: AsterDexUserTrade,
  symbol: string,
  direction: Direction,
  book: Book,
  evidence?: FillLineageEvidence,
): TradeHistoryEntry | null {
  const side = trade.side === "SELL" ? "SELL" : trade.side === "BUY" ? "BUY" : null;
  const quantity = finite(trade.qty);
  const price = finite(trade.price);
  const executedAtMs = finite(trade.time);
  if (!side || quantity <= 0 || price <= 0 || executedAtMs <= 0) return null;

  const quoteQuantity = finite(trade.quoteQty) || quantity * price;
  const executedAt = new Date(executedAtMs).toISOString();
  const base = baseSymbol(symbol);
  const tradeId = String(trade.id ?? String(trade.orderId ?? "unknown") + "-" + executedAtMs + "-" + quantity);
  const orderId = trade.orderId === undefined ? undefined : String(trade.orderId);
  const explicitRealized = Number.isFinite(Number(trade.realizedPnl));
  const commission = Number.isFinite(Number(trade.commission)) ? finite(trade.commission) : undefined;
  const entry = isEntry(direction, side);
  const matched = entry
    ? { costUsd: 0, openedAt: undefined, matchedQuantity: 0, strategyId: undefined, attribution: undefined }
    : consumeLots(book, quantity);
  const close = !entry;
  const averageEntryPrice = matched.matchedQuantity > 0 ? matched.costUsd / matched.matchedQuantity : undefined;
  const derivedRealized = averageEntryPrice === undefined
    ? undefined
    : direction === "LONG"
      ? (price - averageEntryPrice) * matched.matchedQuantity
      : (averageEntryPrice - price) * matched.matchedQuantity;
  const realizedPnlUsd = close
    ? (explicitRealized ? finite(trade.realizedPnl) : derivedRealized)
    : undefined;
  const costBasisUsd = averageEntryPrice !== undefined ? averageEntryPrice * matched.matchedQuantity : undefined;
  const realizedPnlPct = realizedPnlUsd !== undefined && costBasisUsd && costBasisUsd > 0
    ? (realizedPnlUsd / costBasisUsd) * 100
    : undefined;
  const commissionUsd = stableCommissionUsd(commission, trade.commissionAsset);
  const netPnlUsd = realizedPnlUsd !== undefined && commissionUsd !== undefined
    ? realizedPnlUsd - commissionUsd
    : undefined;

  const aaveIdentity = symbol === "AAVEUSDT" && direction === "SHORT" && orderId && (
    executedAtMs === 1796846428050 || executedAtMs === 1796857387800
  ) ? createHash("sha256").update(JSON.stringify([tradeId, orderId])).digest("hex") : undefined;
  const manualClose = close && aaveIdentity === AAVE_V4_MANUAL_CLOSE_DIGEST;
  const reconciledV4 = manualClose || (entry && aaveIdentity === AAVE_V4_ENTRY_DIGEST);
  const fallbackStrategy = reconciledV4 ? "V12" : strategyForSymbol(symbol);
  const evidenceStrategy = strategyFromEvidence(evidence, fallbackStrategy);
  const reason = "Aster official fill / " + evidenceStrategy + " / " + direction + " / " + (entry ? "Entry" : "Exit") + (trade.maker ? " / maker" : " / taker");
  const ownAttribution = attributionFromEvidence(evidenceStrategy, evidence, reason);
  const strategyId = reconciledV4 ? "V12" : (close && matched.strategyId ? matched.strategyId : evidenceStrategy);
  const attribution = reconciledV4
    ? deriveTradeHistoryAttribution({
      source: "official-fill", strategyId: "V12_V4", reason: "V12_V4 / REC_Y03_REV_D0_T36",
    })
    : close && matched.attribution ? matched.attribution : ownAttribution;

  if (entry) {
    book.lots.push({
      quantity,
      costUsd: quoteQuantity,
      openedAt: executedAt,
      strategyId,
      attribution,
    });
  }
  book.netQuantity += side === "BUY" ? quantity : -quantity;

  const forcedCause = close ? forcedExitCauseFromEvidence(evidence) : undefined;
  const protectionExit = close && Boolean(evidence?.reduceOnly) && /PROTECTION|STOP|TAKE_PROFIT/i.test(String(evidence?.reason || evidence?.clientOrderId || ""));

  return {
    id: "aster:" + symbol + ":" + tradeId,
    executedAt,
    walletId: "asterdex-primary",
    walletAddress: "Aster account",
    chainId: 1666,
    txHash: orderId ? "order:" + orderId : "trade:" + tradeId,
    provider: "AsterDex",
    action: side,
    sourceSymbol: side === "BUY" ? "USDT" : base,
    destSymbol: side === "BUY" ? base : "USDT",
    sourceAmount: side === "BUY" ? quoteQuantity : quantity,
    destAmount: side === "BUY" ? quantity : quoteQuantity,
    sourceUsdValue: quoteQuantity,
    destUsdValue: quoteQuantity,
    entryPriceUsd: entry ? price : averageEntryPrice,
    exitPriceUsd: close ? price : undefined,
    realizedPnlUsd,
    realizedPnlPct,
    reason,
    openedAt: entry ? executedAt : matched.openedAt,
    closedAt: close ? executedAt : undefined,
    tradeId,
    orderId,
    positionSide: direction,
    commission,
    commissionAsset: trade.commissionAsset,
    maker: trade.maker,
    tradeStatus: close ? (matched.matchedQuantity > 0 ? "closed" : "unmatched_exit") : "open",
    strategyId,
    netPnlUsd,
    attribution,
    ...(close ? {
      exitCause: manualClose ? "MANUAL" : forcedCause || (protectionExit ? "PROTECTION" : "STRATEGY"),
      exitCauseDetail: manualClose ? "V4のショートをASTERで手動決済（取引所約定と照合済み）"
        : evidence?.reason || (protectionExit ? "Protective order fill" : "Strategy exit"),
    } : {}),
  };
}

/** Convert the saved official fills with the existing FIFO/history shape. */
export function historyEntriesFromSnapshot(
  snapshot: OfficialHistorySnapshot,
  fillEvidence: ReadonlyMap<string, FillLineageEvidence> = new Map(),
): TradeHistoryEntry[] {
  const entries: TradeHistoryEntry[] = [];
  const symbols = new Set(snapshot.entries.map(row => row.symbol));
  for (const symbol of symbols) {
    const rows = snapshot.entries.filter(row => row.symbol === symbol)
      .sort((a, b) => a.time - b.time || a.id.length - b.id.length || a.id.localeCompare(b.id));
    const books = new Map<Direction, Book>([
      ["LONG", { netQuantity: 0, lots: [] }],
      ["SHORT", { netQuantity: 0, lots: [] }],
    ]);
    let bothNetQuantity = 0;
    for (const saved of rows) {
      const row: AsterDexUserTrade = {
        ...saved, price: String(saved.price), qty: String(saved.quantity),
        quoteQty: String(saved.quoteQuantity), realizedPnl: String(saved.realizedPnl),
        commission: String(saved.commission),
      };
      const currentNet = row.positionSide === "LONG" ? books.get("LONG")!.netQuantity
        : row.positionSide === "SHORT" ? books.get("SHORT")!.netQuantity : bothNetQuantity;
      const direction = directionForTrade(row, currentNet);
      const candidate = saved.orderId ? fillEvidence.get(saved.orderId) : undefined;
      const evidence = candidate?.symbol && candidate.symbol !== symbol ? undefined : candidate;
      const entry = toHistoryEntry(row, symbol, direction, books.get(direction)!, evidence);
      if (entry) entries.push({ ...entry, positionVerified: false });
      if (row.positionSide === "BOTH") bothNetQuantity += row.side === "BUY" ? saved.quantity : -saved.quantity;
    }
  }
  // This file proves past fills only. Current holdings remain a separate venue observation.
  return entries.sort((a, b) => Date.parse(b.executedAt) - Date.parse(a.executedAt));
}

export async function loadAsterTradeHistory(options: {
  historyPath?: string; now?: number; observation?: OfficialHistoryObservation;
} = {}): Promise<AsterTradeHistoryResult> {
  const observation = options.observation ?? await loadOfficialHistorySnapshot({ path: options.historyPath, now: options.now });
  const snapshot = observation.snapshot;
  const evidence = snapshot ? await loadFillLineageEvidence() : new Map<string, FillLineageEvidence>();
  return {
    entries: snapshot ? historyEntriesFromSnapshot(snapshot, evidence) : [],
    source: snapshot ? "aster" : "unavailable",
    refreshedAt: snapshot?.generatedAt ?? null,
    checkedAt: observation.checkedAt,
    historyFresh: observation.historyFresh,
    historyComplete: false,
    error: observation.error,
  };
}

export function buildAsterTradeHistoryResponse(official: AsterTradeHistoryResult, localTradeCount: number | null) {
  const source = official.source === "aster" ? "aster" as const : "empty" as const;
  const notice = official.source !== "aster"
    ? "保存済みのAster公式約定履歴を確認できません。未照合のローカル履歴を公式履歴には統合していません。"
    : official.entries.length === 0
      ? "保存済みのAster公式約定は0件です。過去の全約定が0件であることを示すものではありません。"
      : "VPSで保存したAster公式約定履歴を表示しています。各行は1約定です。同じ注文IDの複数行は分割約定です。";
  return {
    ok: true, entries: official.entries, source, historySource: source,
    officialTradeCount: official.entries.length, localTradeCount,
    refreshedAt: official.refreshedAt, checkedAt: official.checkedAt,
    historyFresh: official.historyFresh, historyComplete: false,
    historyNotice: notice + (official.source === "aster" && !official.historyFresh
      ? " 最終取得から15分を超えています。過去履歴として表示し、現在の集計には使用しません。" : "")
      + " 取得対象外の銘柄・期間が残る場合があります。現在の保有は別の建玉照合で確認します。",
    sourceIncomplete: true, officialSource: official.source,
  };
}
