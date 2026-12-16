import { createHash } from "node:crypto";
import { constants } from "node:fs";
import { open } from "node:fs/promises";

import type { OfficialHistoryFill } from "@/lib/aster-official-history-snapshot";

export type VerifiedManualClose = { ownerStrategyId?: string };
type Row = Record<string, unknown>;
type Evidence = { ownerProof?: unknown; operatorProof?: unknown; v4Journal?: unknown; privateBook?: unknown };

const path = {
  ownerProof: "/etc/disdex/stable4-dd-owner-manual-close.json",
  operatorProof: "/etc/disdex/stable4-dd-operator-round-trips.json",
  v4Journal: "/var/lib/disdex/v12-v4/orders.json",
  privateBook: "/var/lib/disdex/shared/stable4-live/private-book.json",
} as const;

const owners: Readonly<Record<string, string>> = {
  V4: "V12_V4", Q102: "QUALITY102", PENGU: "PENGU", FET: "FET", IDLE: "IDLE", HYPE: "HYPE", V52: "V52",
};
const aaveManualClose = "0e38871031122bf37c9fc53c8da45cb541c35ddaa59d22666d3b3163b29d7a28";

function object(value: unknown): Row | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Row : undefined;
}

function rows(value: unknown): Row[] {
  return Array.isArray(value) ? value.map(object).filter((row): row is Row => row !== undefined) : [];
}

function digest(value: string) {
  return createHash("sha256").update(value).digest("hex");
}

function exactId(value: unknown): string | undefined {
  if (typeof value === "string" && /^\d+$/.test(value)) return value;
  if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) return String(value);
  return undefined;
}

export function officialFillKey(symbol: string, fillId: string) {
  return `${symbol}:${fillId}`;
}

function sameFill(fill: OfficialHistoryFill, time: unknown, quantity: unknown, price: unknown, side: unknown) {
  return fill.time === time && fill.quantity === quantity && fill.price === price && fill.side === side;
}

/** Local records attest who closed an exact official fill. They never supply price or PnL to the UI. */
export function verifiedManualCloses(
  fills: readonly OfficialHistoryFill[], evidence: Evidence = {},
): ReadonlyMap<string, VerifiedManualClose> {
  const byFill = new Map(fills.map(fill => [officialFillKey(fill.symbol, fill.id), fill]));
  const byOrder = new Map<string, OfficialHistoryFill[]>();
  for (const fill of fills) {
    if (!fill.orderId) continue;
    const key = officialFillKey(fill.symbol, fill.orderId);
    const group = byOrder.get(key) ?? [];
    group.push(fill);
    byOrder.set(key, group);
  }
  const result = new Map<string, VerifiedManualClose>();
  const conflicts = new Set<string>();
  function remember(fill: OfficialHistoryFill, ownerStrategyId?: string) {
    const key = officialFillKey(fill.symbol, fill.id);
    const prior = result.get(key)?.ownerStrategyId;
    if (prior && ownerStrategyId && prior !== ownerStrategyId) conflicts.add(key);
    result.set(key, { ownerStrategyId: prior ?? ownerStrategyId });
  }

  const ownerProof = object(evidence.ownerProof);
  const ownerRows = ownerProof?.schema === "stable4-dd-owner-manual-close-set/v1"
    ? rows(ownerProof.proofs) : ownerProof ? [ownerProof] : [];
  for (const proof of ownerRows) {
    const owner = typeof proof.runner === "string" ? owners[proof.runner] : undefined;
    if (proof.schema !== "stable4-dd-owner-manual-close/v1" || typeof owner !== "string" ||
        typeof proof.symbol !== "string" || typeof proof.orderId !== "string") continue;
    const signed = byOrder.get(officialFillKey(proof.symbol, proof.orderId)) ?? [];
    const expected = proof.fills === undefined ? [proof] : rows(proof.fills);
    if (expected.length === 0 || signed.length !== expected.length) continue;
    const wanted = new Map(expected.map(fill => [fill.fillId, fill]));
    if (wanted.size !== signed.length || !signed.every(fill => {
      const match = wanted.get(fill.id);
      return match && fill.positionSide === "BOTH" && sameFill(fill, match.atMs, match.quantity, match.price, proof.side);
    })) continue;
    for (const fill of signed) remember(fill, owner);
  }

  const operatorProof = object(evidence.operatorProof);
  if (operatorProof?.schema === "stable4-dd-operator-round-trips/v1") {
    const byDigest = new Map(fills.map(fill => [officialFillKey(fill.symbol, digest(fill.id)), fill]));
    for (const trade of rows(operatorProof.trades)) {
      const close = object(trade.closing);
      const open = object(trade.opening);
      if (!close || !open || close.side === open.side || close.quantity !== open.quantity ||
          typeof close.atMs !== "number" || typeof open.atMs !== "number" || close.atMs <= open.atMs ||
          typeof close.fillSha256 !== "string" || typeof trade.symbol !== "string") continue;
      const fill = byDigest.get(officialFillKey(trade.symbol, close.fillSha256));
      if (fill?.orderId && fill.positionSide === "BOTH" && digest(fill.orderId) === close.orderSha256 &&
          sameFill(fill, close.atMs, close.quantity, close.price, close.side)) remember(fill);
    }
  }

  const v4 = object(evidence.v4Journal);
  const state = v4?.schema === 2 ? object(v4.state) : undefined;
  const journal = rows(state?.journal);
  const legs = object(state?.legs);
  const externalRequests = new Set(journal.flatMap(event =>
    event.type === "EXIT_REQUEST" && typeof event.id === "string" &&
    typeof event.eventId === "string" && event.eventId.startsWith("external-exit-request:")
      ? [`${event.id}|${event.eventId}`] : [],
  ));
  for (const event of journal) {
    if (event.type !== "EXIT_FILL" || typeof event.eventId !== "string" || typeof event.id !== "string") continue;
    const match = /^venue-exit:([A-Z0-9_]+):(\d+)$/.exec(event.eventId);
    const fill = match ? byFill.get(officialFillKey(match[1], match[2])) : undefined;
    if (!fill?.orderId || !externalRequests.has(`${event.id}|external-exit-request:${fill.symbol}:${fill.orderId}`)) continue;
    const leg = object(legs?.[event.id]);
    const side = object(leg?.candidate)?.effectiveSide;
    if ((side === "LONG" || side === "SHORT") &&
        sameFill(fill, event.actualFillTs, event.qty, event.price, side === "LONG" ? "SELL" : "BUY")) {
      remember(fill, "V12_V4");
    }
  }

  const book = object(evidence.privateBook);
  const checkpoint = object(book?.externalReconciliation);
  const committed = object(object(book?.committedLedger)?.liveEvidence);
  // The writer advances the settled list only after signed order, quantity and ownership checks.
  if (book?.schema === "stable4-live-private-book/v1" && checkpoint &&
      typeof checkpoint.since === "number" && committed?.status === "RECONCILED" &&
      committed.externalReconciliationSince === checkpoint.since && Array.isArray(checkpoint.settledKeys)) {
    const orders = object(book.externalOrders);
    const signedKeys = new Map(Object.values(object(book.fills) ?? {}).flatMap(raw => {
      const fill = object(raw);
      const id = exactId(fill?.id);
      return fill && typeof fill.symbol === "string" && id ? [[officialFillKey(fill.symbol, id), fill] as const] : [];
    }));
    const since = checkpoint.since;
    for (const key of checkpoint.settledKeys) {
      if (typeof key !== "string") continue;
      const order = object(orders?.[key]);
      if (!order || order.reduceOnly !== true || typeof order.symbol !== "string" ||
          typeof order.orderId !== "string" || key !== `${order.symbol}|${order.orderId}`) continue;
      const group = byOrder.get(officialFillKey(order.symbol, order.orderId)) ?? [];
      const quantity = Number(order.executedQty);
      const foundQuantity = group.reduce((total, fill) => total + fill.quantity, 0);
      if (!(quantity > 0) || !Number.isFinite(quantity) || Math.abs(quantity - foundQuantity) > quantity * 1e-12 ||
          !group.every(fill => {
            const signed = signedKeys.get(officialFillKey(fill.symbol, fill.id));
            return signed && fill.positionSide === "BOTH" && fill.side === order.side && fill.time > since &&
              exactId(signed.orderId) === fill.orderId &&
              sameFill(fill, signed.time, Number(signed.qty), Number(signed.price), signed.side);
          })) continue;
      for (const fill of group) remember(fill);
    }
  }

  // Keep the previously certified AAVE fill available when the newer evidence is absent.
  for (const fill of fills) {
    if (fill.symbol === "AAVEUSDT" && fill.side === "BUY" && fill.time === 1796857387800 &&
        digest(JSON.stringify([fill.id, fill.orderId])) === aaveManualClose) remember(fill, "V12_V4");
  }
  for (const key of conflicts) result.delete(key);
  return result;
}

async function readEvidence(filePath: string, rootOwned: boolean, maxBytes: number) {
  try {
    const file = await open(filePath, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
      const before = await file.stat();
      if (!before.isFile() || before.size > maxBytes ||
          (rootOwned ? before.uid !== 0 || before.gid !== 0 || (before.mode & 0o777) !== 0o444
            : before.uid !== 1000 || before.gid !== 1000 || (before.mode & 0o002) !== 0)) return undefined;
      const body = await file.readFile();
      const after = await file.stat();
      if (body.length !== before.size || after.size !== before.size || after.mtimeMs !== before.mtimeMs) return undefined;
      return JSON.parse(body.toString("utf8")) as unknown;
    } finally {
      await file.close();
    }
  } catch {
    return undefined;
  }
}

export async function loadVerifiedManualCloses(fills: readonly OfficialHistoryFill[]) {
  const [ownerProof, operatorProof, v4Journal, privateBook] = await Promise.all([
    readEvidence(path.ownerProof, true, 64 * 1024),
    readEvidence(path.operatorProof, true, 64 * 1024),
    readEvidence(path.v4Journal, false, 32 * 1024 * 1024),
    readEvidence(path.privateBook, false, 16 * 1024 * 1024),
  ]);
  return verifiedManualCloses(fills, { ownerProof, operatorProof, v4Journal, privateBook });
}
