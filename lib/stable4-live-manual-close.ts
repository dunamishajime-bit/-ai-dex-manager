import { constants } from "node:fs";
import { open } from "node:fs/promises";
import { dirname } from "node:path";
import { exactVenueId, type LiveDdBaseline, type LiveOwnedOrder } from "./stable4-live-accounting";
import { RUNNER_DD_IDS, type RunnerDdId } from "./disdex-runner-cumulative-dd";

type SignedRow = Record<string, unknown>;
type ManualCloseFill = {fillId:string; atMs:number; quantity:number; price:number};

export type Stable4ManualCloseProof = {
  schema: "stable4-dd-owner-manual-close/v1";
  baselineAt: number;
  runner: RunnerDdId;
  symbol: string;
  clientOrderId: string;
  orderId: string;
  fillId: string;
  atMs: number;
  side: "BUY" | "SELL";
  quantity: number;
  price: number;
  reconciliationRunId: string;
  fills?: ManualCloseFill[];
};

function invalid(): never {
  throw Error("STABLE4_LIVE_MANUAL_CLOSE_PROOF_INVALID");
}

export function parseStable4ManualCloseProofs(raw: unknown, baseline: LiveDdBaseline): Stable4ManualCloseProof[] {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) invalid();
  const record = raw as SignedRow;
  const isSet = record.schema === "stable4-dd-owner-manual-close-set/v1";
  const rows = isSet ? record.proofs : [raw];
  if ((isSet && Object.keys(record).length !== 2) || !Array.isArray(rows) || !rows.length || rows.length > 64) invalid();
  const orderIds = new Set<string>();
  const fillIds = new Set<string>();
  return rows.map((row: unknown) => {
    if (!row || typeof row !== "object" || Array.isArray(row)) invalid();
    const proof = row as Stable4ManualCloseProof;
    if (proof.schema !== "stable4-dd-owner-manual-close/v1"
        || proof.baselineAt !== baseline.atMs || !RUNNER_DD_IDS.includes(proof.runner)
        || typeof proof.symbol !== "string" || !/^[A-Z0-9_]+USDT$/.test(proof.symbol)
        || typeof proof.clientOrderId !== "string" || !/^[A-Za-z0-9_.:/-]{1,128}$/.test(proof.clientOrderId)
        || typeof proof.orderId !== "string" || !/^\d+$/.test(proof.orderId)
        || typeof proof.fillId !== "string" || !/^\d+$/.test(proof.fillId)
        || !Number.isSafeInteger(proof.atMs) || proof.atMs <= baseline.atMs || proof.atMs > Date.now()
        || !["BUY", "SELL"].includes(proof.side)
        || !Number.isFinite(proof.quantity) || proof.quantity <= 0
        || !Number.isFinite(proof.price) || proof.price <= 0
        || typeof proof.reconciliationRunId !== "string" || !/^\d{1,20}$/.test(proof.reconciliationRunId)) invalid();
    const order = proof.symbol + ":" + proof.orderId;
    if (orderIds.has(order)) invalid();
    orderIds.add(order);
    const fills = proof.fills ?? [proof];
    if (!Array.isArray(fills) || !fills.length || fills.length > 1000
        || (proof.fills && (fills.length < 2 || fills[0]?.fillId !== proof.fillId))) invalid();
    let quantity = 0, lastAt = 0;
    for (const fill of fills) {
      if (!fill || typeof fill !== "object" || typeof fill.fillId !== "string" || !/^\d+$/.test(fill.fillId)
          || !Number.isSafeInteger(fill.atMs) || fill.atMs <= baseline.atMs || fill.atMs > proof.atMs
          || !Number.isFinite(fill.quantity) || fill.quantity <= 0 || !Number.isFinite(fill.price) || fill.price <= 0)
        invalid();
      const key = proof.symbol + ":" + fill.fillId;
      if (fillIds.has(key)) invalid();
      fillIds.add(key);
      quantity += fill.quantity;
      lastAt = Math.max(lastAt, fill.atMs);
    }
    if (lastAt !== proof.atMs || Math.abs(quantity - proof.quantity) > 1e-12) invalid();
    return proof;
  });
}

export async function readStable4ManualCloseProofs(path: string, baseline: LiveDdBaseline): Promise<Stable4ManualCloseProof[]> {
  const flags = constants.O_RDONLY | constants.O_NOFOLLOW;
  const file = await open(path, flags).catch((error: NodeJS.ErrnoException) => {
    if (error.code !== "ENOENT") throw error;
    return undefined;
  });
  if (!file) return [];
  try {
    const parent = await open(dirname(path), flags | constants.O_DIRECTORY);
    try {
      const info = await parent.stat();
      const metadata = await file.stat();
      if (!info.isDirectory() || info.uid !== 0 || (info.mode & 0o022) !== 0
          || !metadata.isFile() || metadata.uid !== 0 || metadata.gid !== 0
          || (metadata.mode & 0o777) !== 0o444 || metadata.size > 65536) invalid();
    } finally {
      await parent.close();
    }
    return parseStable4ManualCloseProofs(JSON.parse(await file.readFile("utf8")), baseline);
  } finally {
    await file.close();
  }
}

export function verifyStable4ManualClose(
  proof: Stable4ManualCloseProof,
  order: SignedRow,
  fills: SignedRow[],
): LiveOwnedOrder {
  if (!order || order.symbol !== proof.symbol || order.clientOrderId !== proof.clientOrderId
      || exactVenueId(order.orderId) !== proof.orderId || order.type !== "MARKET"
      || order.status !== "FILLED" || order.side !== proof.side || order.reduceOnly !== true
      || Number(order.executedQty) !== proof.quantity || Number(order.avgPrice) !== proof.price) invalid();
  const signed = fills.filter(fill => fill.symbol === proof.symbol && exactVenueId(fill.orderId) === proof.orderId);
  const expected = proof.fills ?? [proof];
  const byId = new Map(signed.map(fill => [exactVenueId(fill.id), fill]));
  if (signed.length !== expected.length || byId.size !== signed.length
      || (proof.fills && (order.positionSide !== "BOTH" || order.closePosition !== false))) invalid();
  for (const row of expected) {
    const fill = byId.get(row.fillId);
    if (!fill || fill.side !== proof.side || Number(fill.time) !== row.atMs
        || Number(fill.qty) !== row.quantity || Number(fill.price) !== row.price
        || fill.positionSide !== "BOTH") invalid();
  }
  return { runner: proof.runner, symbol: proof.symbol, clientOrderId: proof.clientOrderId, orderId: proof.orderId, reduceOnly: true };
}
