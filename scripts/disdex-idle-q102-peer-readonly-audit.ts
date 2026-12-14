/** Signed GET-only evidence for a protected IDLE ownership cutover. */
import { createHash } from "node:crypto";

import { AsterV3Client } from "../lib/aster-v3-client";
import type { DirectOpenOrder, DirectPosition } from "../lib/direct-trade-executor";
import { readIdleQ102Peer } from "../lib/idle-q102-peer-ownership";

const endpoints = new Set(["/fapi/v3/time", "/fapi/v3/positionRisk", "/fapi/v3/openOrders"]);

export function idlePeerReadonlyFetch(transport: typeof fetch): typeof fetch {
    return async (input, init) => {
        const request = input instanceof Request ? input : undefined;
        const url = new URL(request?.url ?? String(input));
        if (String(init?.method ?? request?.method ?? "GET").toUpperCase() !== "GET" ||
            url.origin !== "https://fapi.asterdex.com" || !endpoints.has(url.pathname)) {
            throw new Error("IDLE_Q102_PEER_READONLY_HTTP_REQUIRED");
        }
        return transport(input, { ...init, redirect: "error" });
    };
}

function finiteVenueNumber(value: unknown): number {
    if ((typeof value !== "string" && typeof value !== "number") || String(value).trim() === "") {
        throw new Error("IDLE_Q102_PEER_VENUE_ROW_INVALID");
    }
    const number = Number(value);
    if (!Number.isFinite(number)) throw new Error("IDLE_Q102_PEER_VENUE_ROW_INVALID");
    return number;
}

const fingerprint = (body: object) => createHash("sha256").update(JSON.stringify(body)).digest("hex");
const result = (positions: number, orders: number, owner: string, venueFingerprint: string) => ({
    status: "IDLE_Q102_SIGNED_PEER_SNAPSHOT_VERIFIED",
    observedAt: Date.now(),
    positions,
    orders,
    owner,
    venueFingerprint,
    ordersSent: 0,
    cancelsSent: 0,
    positionChangesSent: 0,
});

async function main() {
    if (!process.getuid?.() ||
        process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH !== "/var/lib/disdex/shared/aster-rate-budget.json") {
        throw new Error("IDLE_Q102_PEER_SIGNED_CONTEXT_REQUIRED");
    }
    const client = new AsterV3Client({
        baseUrl: process.env.ASTER_FUTURES_BASE_URL,
        userAddress: process.env.ASTER_USER_ADDRESS,
        privateKey: process.env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,
        requestTimeoutMs: 10_000,
        readOnlyRateLimitMaxRetries: 0,
        fetchImpl: idlePeerReadonlyFetch(fetch),
    });
    if (!client.hasTradingCredentials()) throw new Error("IDLE_Q102_PEER_SIGNED_CONTEXT_REQUIRED");
    const signedReadStartedAt = Date.now();
    const positionRows = await client.getPositions();
    const orderRows = await client.getOpenOrders();
    const positionReadAt = Date.now();
    const positions: DirectPosition[] = positionRows.filter(row => finiteVenueNumber(row.positionAmt) !== 0).map(row => {
        if (row.positionSide !== "BOTH") throw new Error("IDLE_Q102_PEER_UNEXPECTED_ACCOUNT_EXPOSURE");
        const quantity = finiteVenueNumber(row.positionAmt);
        const markPrice = finiteVenueNumber(row.markPrice);
        return {
            symbol: row.symbol, quantity, entryPrice: finiteVenueNumber(row.entryPrice),
            notionalUsd: Math.abs(quantity) * markPrice, positionSide: "BOTH",
            markPrice, unrealizedPnl: 0, pnlPct: 0, leverage: 0, updatedAt: positionReadAt,
        };
    });
    if (positions.length === 0 && orderRows.length === 0) {
        console.log(JSON.stringify(result(0, 0, "NONE", fingerprint({ positions: [], orders: [] }))));
        return;
    }
    if (positions.length !== 1 || orderRows.length !== 1 || orderRows[0].positionSide !== "BOTH") {
        throw new Error("IDLE_Q102_PEER_UNEXPECTED_ACCOUNT_EXPOSURE");
    }
    const p = positions[0];
    const orders: DirectOpenOrder[] = orderRows.map(row => ({
        symbol: row.symbol, clientOrderId: row.clientOrderId ?? "", orderId: row.orderId,
        side: row.side, type: row.type, status: row.status, reduceOnly: row.reduceOnly,
        quantity: finiteVenueNumber(row.origQty), executedQuantity: finiteVenueNumber(row.executedQty),
        stopPrice: finiteVenueNumber(row.stopPrice),
    }));
    const proof = await readIdleQ102Peer({ positions, orders, signedReadStartedAt });
    if (!proof || proof.symbol !== "RENDERUSDT") throw new Error("IDLE_Q102_PEER_STOP_UNVERIFIED");
    console.log(JSON.stringify(result(1, 1, "QUALITY102_CAUSAL_V1", fingerprint({
        symbol: p.symbol, quantity: p.quantity, entryPrice: p.entryPrice, positionSide: p.positionSide, stop: orders[0],
    }))));
}

if (process.argv[1]?.endsWith("disdex-idle-q102-peer-readonly-audit.ts")) {
    main().catch(error => {
        const reason = error instanceof Error ? error.message.split(":")[0] : "";
        console.error(/^(IDLE_Q102_PEER|ASTER_GLOBAL_RATE_BUDGET)_[A-Z0-9_]{1,86}$/.test(reason)
            ? reason : "IDLE_Q102_PEER_SIGNED_GET_FAILED");
        process.exitCode = 1;
    });
}
