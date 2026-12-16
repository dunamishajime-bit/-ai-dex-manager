import {exactVenueId} from "./stable4-live-accounting";

type Row = Record<string, unknown>;

/** A signed, terminal Aster order without a matching DisDex submission. */
export type Stable4ExternalOrder = {
  symbol: string;
  orderId: string;
  clientOrderId: string;
  side: "BUY" | "SELL";
  reduceOnly: boolean;
  time: number;
  updateTime: number;
  executedQty: string;
};

function invalid(): never {
  throw Error("STABLE4_LIVE_EXTERNAL_ORDER_UNVERIFIED");
}

// Compare venue quantities exactly, including partial fills and large order IDs.
function quantityUnits(raw: unknown): bigint {
  if (typeof raw !== "string" || !/^\d{1,18}(?:\.\d{1,18})?$/.test(raw)) invalid();
  const [whole, fractional = ""] = raw.split(".");
  return BigInt(whole + fractional.padEnd(18, "0"));
}

export function verifyStable4ExternalOrderFills(
  order: Stable4ExternalOrder, fills: readonly Row[], since: number, observedAt: number,
) {
  if (!/^[A-Z0-9_]+USDT$/.test(order.symbol) || !/^[1-9]\d{0,24}$/.test(order.orderId)
      || !/^[A-Za-z0-9_.:/-]{1,128}$/.test(order.clientOrderId)
      || /^(?:autoclose|adl_autoclose|settlement_autoclose)/i.test(order.clientOrderId)
      || !["BUY", "SELL"].includes(order.side) || typeof order.reduceOnly !== "boolean"
      || !Number.isSafeInteger(order.time) || order.time <= since || order.time > observedAt
      || !Number.isSafeInteger(order.updateTime) || order.updateTime <= since || order.updateTime > observedAt
      || !fills.length) invalid();

  let executed = 0n;
  const ids = new Set<string>();
  for (const fill of fills) {
    const id = exactVenueId(fill.id);
    if (ids.has(id) || fill.symbol !== order.symbol || exactVenueId(fill.orderId) !== order.orderId
        || fill.positionSide !== "BOTH" || fill.side !== order.side
        || typeof fill.time !== "number" || !Number.isSafeInteger(fill.time)
        // Aster timestamps the trade and order record separately. A signed fill
        // can precede both order timestamps. Each must be within the attested
        // window, while the exact venue order ID binds the fill to its order.
        || fill.time <= since || fill.time > observedAt) invalid();
    const units = quantityUnits(fill.qty);
    if (units <= 0n || quantityUnits(fill.price) <= 0n) invalid();
    ids.add(id);
    executed += units;
  }
  if (executed !== quantityUnits(order.executedQty)) invalid();
}

export function attestStable4ExternalOrder(
  raw: unknown, symbol: string, id: string, fills: readonly Row[], since: number, observedAt: number,
): Stable4ExternalOrder {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) invalid();
  const row = raw as Row;
  if (row.symbol !== symbol || exactVenueId(row.orderId) !== id
      || (row.type !== "MARKET" && row.type !== "LIMIT") || row.origType !== row.type
      || row.positionSide !== "BOTH" || row.closePosition !== false
      || (row.status !== "FILLED" && row.status !== "CANCELED" && row.status !== "EXPIRED")
      || typeof row.clientOrderId !== "string" || (row.side !== "BUY" && row.side !== "SELL")
      || typeof row.reduceOnly !== "boolean" || typeof row.executedQty !== "string"
      || typeof row.time !== "number" || typeof row.updateTime !== "number") invalid();

  const order: Stable4ExternalOrder = {symbol, orderId: id, clientOrderId: row.clientOrderId, side: row.side,
    reduceOnly: row.reduceOnly, time: row.time, updateTime: row.updateTime, executedQty: row.executedQty};
  const executed = quantityUnits(order.executedQty);
  const requested = quantityUnits(row.origQty);
  if (executed > requested || (row.status === "FILLED" && executed !== requested)) invalid();
  verifyStable4ExternalOrderFills(order, fills, since, observedAt);
  return order;
}
