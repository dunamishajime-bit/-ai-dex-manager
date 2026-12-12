import { createHash } from "node:crypto";
import type { AsterOrderResponse, AsterPositionRiskRow, AsterUserTradeRow } from "./aster-v3-client";
import type { Quality102CausalV1State } from "./disdex-quality102-causal-v1-state";
type SignedOrder = AsterOrderResponse & { time?: number };
export interface Q102ExternalCloseProof {
    symbol: string;
    clientOrderId: string;
    orderId: string;
    fillId: string;
    atMs: number;
    side: "BUY" | "SELL";
    quantity: number;
    price: number;
}

export interface Q102ExternalCloseReader {
    getOrder(symbol: string, clientOrderId: string): Promise<SignedOrder>;
    getOrderByVenueId(symbol: string, orderId: string): Promise<SignedOrder>;
    getUserTrades(symbol: string, input: { startTime: number; endTime: number; limit: number }): Promise<AsterUserTradeRow[]>;
    getPositions(): Promise<Pick<AsterPositionRiskRow, "positionAmt">[]>;
    getOpenOrders(): Promise<unknown[]>;
}

const TRADE_LIMIT = 1000;
const MAX_WINDOW_MS = 7 * 86_400_000;

function reject(reason: string): never {
    throw Error("Q102_EXTERNAL_CLOSE_" + reason);
}

function venueId(value: unknown): string {
    if (typeof value === "string" && /^[1-9][0-9]{0,24}$/.test(value)) return value;
    if (typeof value === "number" && Number.isSafeInteger(value) && value > 0) return String(value);
    return reject("INVALID_EXACT_ID");
}

function decimal(value: unknown): number {
    if (typeof value !== "number" && (typeof value !== "string" || !/^-?\d+(?:\.\d+)?$/.test(value))) return NaN;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : NaN;
}

function timestamp(value: unknown): value is number {
    return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

/** Read-only evidence for an approved full external close with no prior reductions. */
export async function inspectQ102ExternalClose(input: {
    state: Quality102CausalV1State;
    client: Q102ExternalCloseReader;
    sourceSha: string;
    atMs: number;
}): Promise<Q102ExternalCloseProof> {
    const { state, client, sourceSha, atMs } = input;
    const position = state.position;
    const entryKey = state.lastCompletedIdempotencyKey;
    if (state.version !== 1 || state.mode !== "LIVE" || state.strategyId !== "QUALITY102_CAUSAL_V1"
        || !/^[a-f0-9]{40}$/.test(sourceSha) || state.runtimeCommitSha !== sourceSha
        || state.pending || !position || (state.lastReduction !== undefined && state.lastReduction.markTs >= position.entryTs)
        || !entryKey || !/^[a-f0-9]{64}$/.test(entryKey)
        || !timestamp(atMs) || !timestamp(position.entryTs) || position.entryTs >= atMs
        || !/^[A-Z0-9]+USDT$/.test(position.symbol) || ![1, -1].includes(position.side)
        || !(position.quantity > 0) || !(position.entryPrice > 0)) reject("STATE_INELIGIBLE");
    const { symbol, quantity, entryPrice, residentStop, stopLedger } = position;
    const side = position.side === -1 ? "BUY" : "SELL";
    const entrySide = side === "BUY" ? "SELL" : "BUY";
    const plan = stopLedger?.plans[0];
    if (!residentStop || residentStop.symbol !== symbol || residentStop.side !== side
        || residentStop.protected !== true || residentStop.readBackStatus !== "VERIFIED"
        || residentStop.quantity !== quantity || residentStop.originalQuantity !== quantity
        || !/^q102-stop-[a-f0-9]{22}$/.test(residentStop.clientOrderId)
        || !stopLedger || stopLedger.originalQuantity !== quantity || stopLedger.fills.length !== 0
        || stopLedger.plans.length !== 1 || !plan || plan.clientOrderId !== residentStop.clientOrderId
        || plan.symbol !== symbol || plan.side !== side || plan.reduceOnly !== true || plan.quantity !== quantity
        || !(plan.stopPrice > 0) || plan.stopPrice !== residentStop.stopPrice) reject("STOP_LEDGER_INELIGIBLE");

    const entryClientId = `q102v1-entry-${entryKey}`.slice(0, 36);
    const entry = await client.getOrder(symbol, entryClientId);
    if (!entry || entry.symbol !== symbol || entry.clientOrderId !== entryClientId
        || entry.type !== "MARKET" || entry.status !== "FILLED" || entry.positionSide !== "BOTH"
        || entry.side !== entrySide || entry.reduceOnly !== false || decimal(entry.executedQty) !== quantity
        || decimal(entry.origQty) !== quantity || decimal(entry.avgPrice) !== entryPrice
        || !timestamp(entry.time) || !timestamp(entry.updateTime)) reject("ENTRY_UNPROVEN");
    const entryOrderId = venueId(entry.orderId);
    // ASTER can timestamp the fill slightly before the order's creation time.
    const startTime = Math.min(entry.time, entry.updateTime, position.entryTs) - 60_000;
    if (startTime <= 0 || atMs - startTime > MAX_WINDOW_MS) reject("TRADE_WINDOW_UNPROVEN");
    const fills = await client.getUserTrades(symbol, { startTime, endTime: atMs, limit: TRADE_LIMIT });
    if (!Array.isArray(fills) || fills.length !== 2) reject("TRADE_WINDOW_UNPROVEN");
    if (fills.some(fill => !fill || fill.symbol !== symbol || fill.positionSide !== "BOTH"
        || !timestamp(fill.time) || fill.time < startTime || fill.time > atMs)) reject("TRADE_IDENTITY");
    const opening = fills.find(fill => venueId(fill.orderId) === entryOrderId);
    const closing = fills.find(fill => venueId(fill.orderId) !== entryOrderId);
    if (!opening || opening.side !== entrySide || opening.time !== entry.updateTime
        || decimal(opening.qty) !== quantity || decimal(opening.price) !== entryPrice
        || !closing || closing.side !== side || !timestamp(closing.time)
        || closing.time <= position.entryTs || closing.time <= opening.time
        || decimal(closing.qty) !== quantity || !(decimal(closing.price) > 0)
        || venueId(opening.id) === venueId(closing.id)) reject("FULL_EXIT_UNPROVEN");
    const orderId = venueId(closing.orderId);
    const stop = await client.getOrder(symbol, residentStop.clientOrderId);
    if (!stop || stop.symbol !== symbol || stop.clientOrderId !== residentStop.clientOrderId
        || stop.type !== "STOP_MARKET" || !["CANCELED", "EXPIRED"].includes(stop.status ?? "")
        || stop.side !== side || stop.positionSide !== "BOTH" || stop.reduceOnly !== true
        || decimal(stop.origQty) !== quantity || decimal(stop.executedQty) !== 0
        || decimal(stop.stopPrice) !== residentStop.stopPrice || venueId(stop.orderId) !== venueId(residentStop.orderId)
        || venueId(stop.orderId) === orderId || !timestamp(stop.updateTime)
        || stop.updateTime < opening.time || stop.updateTime > atMs) reject("STOP_TERMINAL_UNPROVEN");
    const closed = await client.getOrderByVenueId(symbol, orderId);
    if (!closed || closed.symbol !== symbol || closed.status !== "FILLED" || closed.type !== "MARKET"
        || closed.side !== side || closed.positionSide !== "BOTH" || closed.reduceOnly !== true
        || venueId(closed.orderId) !== orderId || !closed.clientOrderId || closed.clientOrderId === entryClientId
        || closed.clientOrderId === residentStop.clientOrderId || !/^[A-Za-z0-9_.:/-]{1,128}$/.test(closed.clientOrderId)
        || decimal(closed.origQty) !== quantity || decimal(closed.executedQty) !== quantity
        || decimal(closed.avgPrice) !== decimal(closing.price) || closed.updateTime !== closing.time) reject("EXIT_ORDER_UNPROVEN");
    const [positions, orders] = await Promise.all([client.getPositions(), client.getOpenOrders()]);
    if (!Array.isArray(positions) || positions.some(row => !row || decimal(row.positionAmt) !== 0)
        || !Array.isArray(orders) || orders.length !== 0) reject("VENUE_NOT_FLAT");
    return {
        symbol, clientOrderId: closed.clientOrderId, orderId, fillId: venueId(closing.id),
        atMs: closing.time, side, quantity, price: decimal(closing.price),
    };
}

export async function prepareQ102ExternalClose(
    input: Parameters<typeof inspectQ102ExternalClose>[0] & { expectedFillSha256: string },
): Promise<{ proof: Q102ExternalCloseProof; next: Quality102CausalV1State }> {
    const proof = await inspectQ102ExternalClose(input);
    const digest = createHash("sha256").update(JSON.stringify([proof.fillId, proof.orderId])).digest("hex");
    if (digest !== input.expectedFillSha256) reject("APPROVED_FILL_CHANGED");
    return {
        proof,
        next: {
            ...input.state,
            position: undefined,
            lastCompletedIdempotencyKey: digest,
            lastProcessedReferenceTs: Math.max(input.state.lastProcessedReferenceTs ?? 0, proof.atMs),
            lastReconciledAt: input.atMs,
            updatedAt: input.atMs,
        },
    };
}
