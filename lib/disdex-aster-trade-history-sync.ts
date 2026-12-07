import { mkdir, rename, unlink, writeFile } from "node:fs/promises";
import { dirname } from "node:path";

import { DISDEX_V50_CONFIG } from "../config/disdexStockRouterV13DV11EqRuntime";
import { QUALITY102_CAUSAL_V4_S34_MODEL } from "../config/disdexQuality102CausalV4Model";
import { PENGU_DUAL_LS_V2 } from "../config/penguDualLsV2Runtime";
import { V12_X1_ALL } from "../config/v12X1AllRuntime";
import { HYPE_TREND_LONG_POLICY } from "../config/hypeTrendLongPolicy";
import { IDLE_PRIORITY_SHORT_POLICY } from "../config/idlePriorityShortPolicy";
import type { AsterUserTradeRow } from "./aster-v3-client";

import {
  ASTER_OFFICIAL_HISTORY_SOURCE, mergeOfficialHistoryFills, normalizeOfficialHistoryFill,
  readOfficialHistorySnapshotFile, validateOfficialHistorySnapshot, type OfficialHistoryFill, type OfficialHistorySnapshot,
} from "./aster-official-history-snapshot";
export { ASTER_OFFICIAL_HISTORY_SOURCE } from "./aster-official-history-snapshot";

export interface AsterTradeHistoryReadOnlyClient {
  getUserTrades(symbol: string, input?: { limit?: number }): Promise<AsterUserTradeRow[]>;
}

export interface AsterTradeHistorySyncInput {
  client: AsterTradeHistoryReadOnlyClient;
  symbols: readonly string[];
  targetPath: string;
  statusPath: string;
  now?: () => number;
}

function normalizeSymbol(value: string): string {
  return String(value || "").trim().toUpperCase();
}

function usdtSymbol(value: string): string {
  const normalized = normalizeSymbol(value);
  return normalized.endsWith("USDT") ? normalized : `${normalized}USDT`;
}

export function managedAsterHistorySymbols(env: Partial<NodeJS.ProcessEnv> = process.env): string[] {
  const q102HighVol = String(env.QUALITY102_CAUSAL_V1_SYMBOLS || "")
    .split(",").map(normalizeSymbol).filter(Boolean);
  const symbols = [
    ...V12_X1_ALL.universe.map(usdtSymbol),
    PENGU_DUAL_LS_V2.symbol,
    HYPE_TREND_LONG_POLICY.symbol,
    ...Object.keys(IDLE_PRIORITY_SHORT_POLICY.routes),
    ...QUALITY102_CAUSAL_V4_S34_MODEL.map((row) => row.symbol),
    ...q102HighVol,
    ...DISDEX_V50_CONFIG.universe.map(usdtSymbol),
  ];
  return [...new Set(symbols.map(normalizeSymbol).filter(Boolean))].sort();
}
async function atomicJson(path: string, value: unknown): Promise<void> {
  const directory = dirname(path);
  await mkdir(directory, { recursive: true });
  const temporary = `${path}.tmp-${process.pid}-${Date.now()}`;
  await writeFile(temporary, `${JSON.stringify(value, null, 2)}\n`, "utf8");
  try {
    await rename(temporary, path);
  } catch (error) {
    await unlink(temporary).catch(() => undefined);
    throw error;
  }
}

function normalizeTrade(row: AsterUserTradeRow, expectedSymbol: string): OfficialHistoryFill {
  if (!row || normalizeSymbol(row.symbol) !== expectedSymbol) throw new Error("ASTER_HISTORY_RESPONSE_SYMBOL_MISMATCH");
  return normalizeOfficialHistoryFill({
    ...row, symbol: expectedSymbol, quantity: row.qty, quoteQuantity: row.quoteQty,
  });
}

function statusBase(checkedAt: string) {
  return {
    checkedAt,
    source: ASTER_OFFICIAL_HISTORY_SOURCE,
    readOnly: true as const,
    tradingMutation: 0 as const,
  };
}
export async function writeAsterTradeHistoryPreservedStatus(
  statusPath: string,
  error: unknown,
  now: () => number = Date.now,
): Promise<void> {
  const checkedAt = new Date(now()).toISOString();
  await atomicJson(statusPath, {
    status: "preserved",
    ...statusBase(checkedAt),
    error: error instanceof Error ? error.message : String(error),
  });
}

export async function syncAsterTradeHistorySnapshot(input: AsterTradeHistorySyncInput) {
  const now = input.now || Date.now;
  const acquisitionStartedAt = new Date(now()).toISOString();
  const symbols = [...new Set(input.symbols.map(normalizeSymbol).filter(Boolean))].sort();
  if (!symbols.length) throw new Error("ASTER_HISTORY_SYMBOLS_REQUIRED");

  let previous: OfficialHistorySnapshot | null = null;
  const observed: OfficialHistoryFill[] = [];
  const cappedSymbols: string[] = [];
  let rows: OfficialHistoryFill[];
  try {
    try {
      previous = await readOfficialHistorySnapshotFile(input.targetPath, now());
    } catch (error) {
      // A missing first snapshot is allowed. Invalid existing evidence is never overwritten.
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
    for (const symbol of symbols) {
      const trades = await input.client.getUserTrades(symbol, { limit: 1000 });
      if (!Array.isArray(trades)) throw new Error("ASTER_HISTORY_INVALID_RESPONSE");
      if (trades.length >= 1000) cappedSymbols.push(symbol);
      observed.push(...trades.map(row => normalizeTrade(row, symbol)));
    }
    rows = mergeOfficialHistoryFills(previous?.entries || [], observed);
  } catch (error) {
    await writeAsterTradeHistoryPreservedStatus(input.statusPath, error, now);
    throw error;
  }

  // A successful empty response or a recent API window does not erase old fills.
  // Only signed fills already in this snapshot are retained; no legacy ledger is imported.
  // Completion is the successful refresh time; retain the acquisition span separately.
  const checkedAt = new Date(now()).toISOString();
  const snapshot = {
    ...(previous || {}),
    schemaVersion: 2,
    generatedAt: checkedAt,
    acquisitionStartedAt,
    source: ASTER_OFFICIAL_HISTORY_SOURCE,
    venue: "AsterDEX",
    readOnly: true as const,
    tradingMutation: 0 as const,
    symbols: [...new Set([...(previous?.symbols || []), ...symbols])].sort(),
    maximumPerSymbol: 1000,
    historyComplete: false as const,
    coverage: { queriedSymbols: symbols, cappedSymbols, historyComplete: false as const },
    entries: rows,
  };
  try {
    validateOfficialHistorySnapshot(snapshot, now());
  } catch (error) {
    await writeAsterTradeHistoryPreservedStatus(input.statusPath, error, now);
    throw error;
  }
  await atomicJson(input.targetPath, snapshot);
  await atomicJson(input.statusPath, {
    status: "ok",
    ...statusBase(checkedAt),
    acquisitionStartedAt,
    entryCount: rows.length,
    observedEntryCount: observed.length,
    previousEntryCount: previous?.entries.length || 0,
    symbols,
    cappedSymbols,
    historyComplete: false,
  });
  return {
    status: "ASTER_GIT_HISTORY_SYNC_PASS" as const,
    entryCount: rows.length,
    symbols,
    historyComplete: false as const,
    cappedSymbols,
    ordersSent: 0 as const,
    cancelsSent: 0 as const,
    positionChangesSent: 0 as const,
    tradingMutation: 0 as const,
  };
}
