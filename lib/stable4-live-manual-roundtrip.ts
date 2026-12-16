import { constants } from "node:fs";
import { open } from "node:fs/promises";
import { dirname } from "node:path";
import type { LiveDdBaseline } from "./stable4-live-accounting";

type FillIdentity = Readonly<{
  orderSha256: string;
  fillSha256: string;
  side: "BUY" | "SELL";
  atMs: number;
  quantity: number;
  price: number;
}>;

export type Stable4OperatorRoundTrip = Readonly<{
  symbol: string;
  opening: FillIdentity;
  closing: FillIdentity;
}>;

function invalid(): never {
  throw Error("STABLE4_LIVE_OPERATOR_ROUND_TRIP_PROOF_INVALID");
}

function hasKeys(value: unknown, keys: readonly string[]): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.keys(value).length === keys.length
    && keys.every(key => Object.prototype.hasOwnProperty.call(value, key));
}

function fillIdentity(raw: unknown, baselineAt: number, now: number): FillIdentity {
  if (!hasKeys(raw, ["orderSha256", "fillSha256", "side", "atMs", "quantity", "price"])
    || typeof raw.orderSha256 !== "string" || !/^[a-f0-9]{64}$/.test(raw.orderSha256)
    || typeof raw.fillSha256 !== "string" || !/^[a-f0-9]{64}$/.test(raw.fillSha256)
    || raw.side !== "BUY" && raw.side !== "SELL"
    || typeof raw.atMs !== "number" || !Number.isSafeInteger(raw.atMs) || raw.atMs <= baselineAt || raw.atMs > now
    || typeof raw.quantity !== "number" || !Number.isFinite(raw.quantity) || raw.quantity <= 0
    || typeof raw.price !== "number" || !Number.isFinite(raw.price) || raw.price <= 0) invalid();
  return {
    orderSha256: raw.orderSha256, fillSha256: raw.fillSha256, side: raw.side,
    atMs: raw.atMs, quantity: raw.quantity, price: raw.price,
  };
}

/** The writer uses Root's reconciliation receipts as evidence for already settled operator trades. */
export function parseStable4OperatorRoundTrips(
  raw: unknown, baseline: LiveDdBaseline, now = Date.now(),
): Stable4OperatorRoundTrip[] {
  if (!hasKeys(raw, ["schema", "baselineAt", "reconciliationRunId", "trades"])
    || raw.schema !== "stable4-dd-operator-round-trips/v1" || raw.baselineAt !== baseline.atMs
    || typeof raw.reconciliationRunId !== "string" || !/^\d{1,20}$/.test(raw.reconciliationRunId)
    || !Array.isArray(raw.trades) || raw.trades.length < 1 || raw.trades.length > 64) invalid();
  const usedOrders = new Set<string>();
  const usedFills = new Set<string>();
  const trades: Stable4OperatorRoundTrip[] = [];
  for (const row of raw.trades) {
    if (!hasKeys(row, ["symbol", "opening", "closing"])
      || typeof row.symbol !== "string" || !/^[A-Z0-9_]+USDT$/.test(row.symbol)) invalid();
    const opening = fillIdentity(row.opening, baseline.atMs, now);
    const closing = fillIdentity(row.closing, baseline.atMs, now);
    if (opening.side === closing.side || opening.atMs >= closing.atMs || opening.quantity !== closing.quantity) invalid();
    for (const fill of [opening, closing]) {
      if (usedOrders.has(fill.orderSha256) || usedFills.has(fill.fillSha256)) invalid();
      usedOrders.add(fill.orderSha256);
      usedFills.add(fill.fillSha256);
    }
    trades.push({ symbol: row.symbol, opening, closing });
  }
  return trades;
}

export async function readStable4OperatorRoundTrips(
  path: string, baseline: LiveDdBaseline,
): Promise<Stable4OperatorRoundTrip[]> {
  const flags = constants.O_RDONLY | constants.O_NOFOLLOW;
  const file = await open(path, flags).catch((error: NodeJS.ErrnoException) => {
    if (error.code !== "ENOENT") throw error;
    return undefined;
  });
  if (!file) return [];
  try {
    const parent = await open(dirname(path), flags | constants.O_DIRECTORY);
    try {
      const parentStat = await parent.stat();
      const stat = await file.stat();
      if (parentStat.uid !== 0 || (parentStat.mode & 0o022) !== 0
        || !stat.isFile() || stat.uid !== 0 || stat.gid !== 0
        || (stat.mode & 0o777) !== 0o444 || stat.size > 65536) invalid();
      return parseStable4OperatorRoundTrips(JSON.parse(await file.readFile("utf8")), baseline);
    } finally {
      await parent.close();
    }
  } finally {
    await file.close();
  }
}
