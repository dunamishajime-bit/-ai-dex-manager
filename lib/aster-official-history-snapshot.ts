import { lstat, open } from "node:fs/promises";
import { isAbsolute } from "node:path";

export const ASTER_OFFICIAL_HISTORY_SOURCE = "aster-official-userTrades" as const;
export const DEFAULT_ASTER_HISTORY_PATH = "/home/deploy/ai-dex-manager/data/trade-history-git.json";
export const ASTER_HISTORY_FRESH_MS = 15 * 60_000;
const MAX_BYTES = 32 * 1024 * 1024;
const FUTURE_TOLERANCE_MS = 60_000;

export type OfficialHistoryFill = {
  id: string; orderId?: string; symbol: string; side: "BUY" | "SELL";
  positionSide: "BOTH" | "LONG" | "SHORT";
  price: number; quantity: number; quoteQuantity: number; realizedPnl: number;
  commission: number; commissionAsset: string; time: number; executedAt: string;
  buyer?: boolean; maker?: boolean;
};
export type OfficialHistorySnapshot = {
  [key: string]: unknown;
  schemaVersion: 2; source: typeof ASTER_OFFICIAL_HISTORY_SOURCE; venue: "AsterDEX";
  readOnly: true; tradingMutation: 0; generatedAt: string;
  symbols: string[]; entries: OfficialHistoryFill[];
};
export type OfficialHistoryObservation = {
  snapshot: OfficialHistorySnapshot | null;
  checkedAt: string; historyFresh: boolean; historyComplete: false;
  error?: string;
};

function fail(reason: string): never { throw new Error(reason); }
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) fail("ASTER_HISTORY_INVALID_OBJECT");
  return value as Record<string, unknown>;
}
function identity(value: unknown, field: string): string {
  if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) return String(value);
  if (typeof value === "string" && /^(0|[1-9]\d*)$/.test(value)) return value;
  return fail("ASTER_HISTORY_INVALID_" + field);
}
function amount(value: unknown, field: string): number {
  const parsed = typeof value === "number" ? value
    : typeof value === "string" && /^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(value) ? Number(value) : NaN;
  if (!Number.isFinite(parsed)) fail("ASTER_HISTORY_INVALID_" + field);
  return parsed;
}
function symbol(value: unknown): string {
  if (typeof value !== "string" || !/^[A-Z0-9_]{2,40}$/.test(value)) fail("ASTER_HISTORY_INVALID_SYMBOL");
  return value;
}

/** Normalize persisted fills, not order-level legacy trade-ledger rows. */
export function normalizeOfficialHistoryFill(value: unknown): OfficialHistoryFill {
  const row = record(value);
  const time = row.time;
  if (typeof time !== "number" || !Number.isSafeInteger(time) || time <= 0 || time > 8.64e15) fail("ASTER_HISTORY_INVALID_TIME");
  const executedAt = new Date(time).toISOString();
  if (row.executedAt !== undefined && row.executedAt !== executedAt) fail("ASTER_HISTORY_EXECUTED_AT_MISMATCH");
  if (row.side !== "BUY" && row.side !== "SELL") fail("ASTER_HISTORY_INVALID_SIDE");
  const positionSide = row.positionSide ?? "BOTH";
  if (positionSide !== "BOTH" && positionSide !== "LONG" && positionSide !== "SHORT") fail("ASTER_HISTORY_INVALID_POSITION_SIDE");
  const price = amount(row.price, "PRICE");
  const quantity = amount(row.quantity, "QUANTITY");
  const quoteQuantity = amount(row.quoteQuantity, "QUOTE_QUANTITY");
  if (price <= 0 || quantity <= 0 || quoteQuantity <= 0) fail("ASTER_HISTORY_NONPOSITIVE_FILL");
  const commissionAsset = row.commissionAsset;
  if (typeof commissionAsset !== "string" || !/^[A-Z0-9]{2,20}$/.test(commissionAsset)) fail("ASTER_HISTORY_INVALID_COMMISSION_ASSET");
  for (const field of ["buyer", "maker"]) {
    if (row[field] !== undefined && typeof row[field] !== "boolean") fail("ASTER_HISTORY_INVALID_" + field.toUpperCase());
  }
  return {
    id: identity(row.id, "FILL_ID"),
    orderId: row.orderId === undefined ? undefined : identity(row.orderId, "ORDER_ID"),
    symbol: symbol(row.symbol), side: row.side, positionSide,
    price, quantity, quoteQuantity, realizedPnl: amount(row.realizedPnl, "REALIZED_PNL"),
    commission: amount(row.commission, "COMMISSION"), commissionAsset, time, executedAt,
    buyer: row.buyer as boolean | undefined, maker: row.maker as boolean | undefined,
  };
}

/** Same fill may be observed again. Conflicting evidence never replaces it. */
export function mergeOfficialHistoryFills(
  previous: readonly unknown[], incoming: readonly unknown[],
): OfficialHistoryFill[] {
  const byFill = new Map<string, OfficialHistoryFill>();
  for (const raw of [...previous, ...incoming]) {
    const row = normalizeOfficialHistoryFill(raw);
    const key = row.symbol + ":" + row.id;
    const prior = byFill.get(key);
    if (prior) {
      for (const field of Object.keys(row) as Array<keyof OfficialHistoryFill>) {
        if (prior[field] !== undefined && row[field] !== undefined && prior[field] !== row[field]) {
          fail("ASTER_HISTORY_CONFLICTING_FILL");
        }
      }
      const combined = { ...prior };
      for (const field of Object.keys(row) as Array<keyof OfficialHistoryFill>) {
        if (row[field] !== undefined) Object.assign(combined, { [field]: row[field] });
      }
      byFill.set(key, combined);
    } else byFill.set(key, row);
  }
  return [...byFill.values()].sort((a, b) => b.time - a.time || a.symbol.localeCompare(b.symbol) || a.id.localeCompare(b.id));
}

export function validateOfficialHistorySnapshot(value: unknown, now = Date.now()): OfficialHistorySnapshot {
  const input = record(value);
  if (input.schemaVersion !== 2 || input.source !== ASTER_OFFICIAL_HISTORY_SOURCE
      || input.venue !== "AsterDEX" || input.readOnly !== true || input.tradingMutation !== 0) {
    fail("ASTER_HISTORY_INVALID_SOURCE");
  }
  if (typeof input.generatedAt !== "string" || !Number.isFinite(Date.parse(input.generatedAt))
      || Date.parse(input.generatedAt) > now + FUTURE_TOLERANCE_MS) fail("ASTER_HISTORY_INVALID_GENERATED_AT");
  if (!Array.isArray(input.entries) || !Array.isArray(input.symbols)) fail("ASTER_HISTORY_INVALID_ROWS");
  const entries = mergeOfficialHistoryFills([], input.entries);
  const symbols = [...new Set(input.symbols.map(symbol))].sort();
  if (entries.some(row => !symbols.includes(row.symbol) || row.time > Date.parse(input.generatedAt as string) + FUTURE_TOLERANCE_MS)) {
    fail("ASTER_HISTORY_INVALID_COVERAGE");
  }
  return { ...input, schemaVersion: 2, source: ASTER_OFFICIAL_HISTORY_SOURCE, venue: "AsterDEX",
    readOnly: true, tradingMutation: 0, generatedAt: input.generatedAt, symbols, entries };
}

export function officialHistoryPath(env: Partial<NodeJS.ProcessEnv> = process.env): string {
  return env.DISDEX_GIT_HISTORY_SNAPSHOT_PATH?.trim() || DEFAULT_ASTER_HISTORY_PATH;
}
export function historyTimestampIsFresh(value: unknown, now = Date.now()): boolean {
  const time = typeof value === "string" ? Date.parse(value)
    : typeof value === "number" ? value : NaN;
  return Number.isFinite(time) && time <= now + FUTURE_TOLERANCE_MS && now - time <= ASTER_HISTORY_FRESH_MS;
}

/** One bounded file handle; never fall back to cwd/data or query the exchange. */
export async function readOfficialHistorySnapshotFile(path: string, now = Date.now()): Promise<OfficialHistorySnapshot> {
  if (!isAbsolute(path)) fail("ASTER_HISTORY_PATH_MUST_BE_ABSOLUTE");
  const before = await lstat(path);
  if (!before.isFile() || before.isSymbolicLink() || before.size > MAX_BYTES) fail("ASTER_HISTORY_UNSAFE_FILE");
  const file = await open(path, "r");
  try {
    const opened = await file.stat();
    if (!opened.isFile() || opened.size > MAX_BYTES || opened.ino !== before.ino || opened.dev !== before.dev) fail("ASTER_HISTORY_FILE_CHANGED");
    const raw = await file.readFile("utf8");
    const after = await file.stat();
    if (Buffer.byteLength(raw, "utf8") > MAX_BYTES || after.size !== opened.size || after.mtimeMs !== opened.mtimeMs) fail("ASTER_HISTORY_FILE_CHANGED");
    return validateOfficialHistorySnapshot(JSON.parse(raw), now);
  } finally { await file.close(); }
}

export async function loadOfficialHistorySnapshot(options: { path?: string; now?: number } = {}): Promise<OfficialHistoryObservation> {
  const now = options.now ?? Date.now();
  const checkedAt = new Date(now).toISOString();
  try {
    const snapshot = await readOfficialHistorySnapshotFile(options.path ?? officialHistoryPath(), now);
    return { snapshot, checkedAt, historyFresh: historyTimestampIsFresh(snapshot.generatedAt, now), historyComplete: false };
  } catch (error) {
    const message = error instanceof Error ? error.message : "";
    return { snapshot: null, checkedAt, historyFresh: false, historyComplete: false,
      error: /^ASTER_HISTORY_[A-Z_]+$/.test(message) ? message : "ASTER_HISTORY_SNAPSHOT_UNAVAILABLE" };
  }
}
