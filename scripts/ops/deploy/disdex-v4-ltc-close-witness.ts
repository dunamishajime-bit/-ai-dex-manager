import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import type { AsterOrderResponse } from "../../../lib/aster-v3-client";
import type { AccountLockHandle } from "../../../lib/disdex-account-order-lock";

const source = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572";
const release = "/home/deploy/disdex-trading/releases/" + source;
const statePath = "/var/lib/disdex/v12-v4/orders.json";
const holdPath = "/var/lib/disdex/shared/kill-switch.json";
const pendingPath = "/var/lib/disdex/shared/pending-exposure.json";
const baselinePath = "/etc/disdex/stable4-live-dd-baseline.json";
const symbol = "LTCUSDT";
const legId = "LTCUSDT:REC_Y06_REV_D0_T72:SHORT:1797696000000";
const positionSize = 0.418;
const openedAt = 1797696048600;
const closedAt = 1797706588800;
const start = 1797696000000;
const oldRevision = 27879;
const oldLedger = "6b6af0a049003d92758704e3c853e981b2cde76418dc0136c70fe7b7bff7bd36";
const holdDigest = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf";
const entryFillDigest = "c96f99b0a666593eb1d0b82d5f74a2a96901fd7bd3e1cccbd7970165ecf82419";
const exitFillDigest = "71cf4bdc63d37925014b9c1c0c89731f5cd37f3bad955fb7470580b207f9a190";
const exitOrderDigest = "45f30b876102c7a25f5b8ee7ced710c25bb0c29c8a5640eb706915e70ed23334";

function hash(value: Buffer | string) {
  return createHash("sha256").update(value).digest("hex");
}

function requireValue(condition: unknown, reason: string): asserts condition {
  if (!condition) throw Error(reason);
}

const readOnly: typeof fetch = (input, init) => {
  const url = new URL(String(input));
  requireValue(init?.method === "GET" && !init.body && url.origin === "https://fapi.asterdex.com"
    && /^\/fapi\/v3\/(time|positionRisk|openOrders|order|userTrades|income)$/.test(url.pathname)
    && (url.pathname.endsWith("/time") || url.searchParams.has("signature")), "V4_LTC_SIGNED_GET_ONLY");
  return fetch(input, { ...init, redirect: "error" });
};

async function acquireLease(acquire: () => Promise<AccountLockHandle | null>) {
  for (let attempt = 0; attempt < 24; attempt++) {
    const lease = await acquire();
    if (lease) return lease;
    await new Promise(resolve => setTimeout(resolve, 1250));
  }
  throw Error("V4_LTC_ACCOUNT_LOCK_BUSY");
}

async function main() {
  const [mode, runId] = process.argv.slice(2);
  requireValue((mode === "preflight" || mode === "apply") && /^\d{1,20}$/.test(runId)
    && process.getuid?.() === 1000
    && process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH === "/var/lib/disdex/shared/aster-rate-budget.json",
  "V4_LTC_INVOCATION_INVALID");
  const { AsterV3Client } = await import(release + "/lib/aster-v3-client.ts") as typeof import("../../../lib/aster-v3-client");
  const { FileAccountOrderLock } = await import(release + "/lib/disdex-account-order-lock.ts") as typeof import("../../../lib/disdex-account-order-lock");
  const { V4ExecutionStore } = await import(release + "/lib/v12-v4-execution-store.ts") as typeof import("../../../lib/v12-v4-execution-store");
  const { reconcileV4ExternalFlatClose } = await import(release + "/lib/v12-v4-venue-exit.ts") as typeof import("../../../lib/v12-v4-venue-exit");
  const lock = new FileAccountOrderLock("/var/lib/disdex/shared/account-order.lock", 90_000, pendingPath);
  const lease = await acquireLease(() => lock.acquire("V4_LTC_OWNER_CLOSE_RECONCILE"));
  try {
    const ledgerDigest = hash(readFileSync(statePath));
    const store = new V4ExecutionStore(statePath, source);
    const doc = store.read();
    const committed = doc.revision === oldRevision + 1;
    requireValue((ledgerDigest === oldLedger && doc.revision === oldRevision) || committed, "V4_LTC_LEDGER_CHANGED");
    const leg = doc.state.legs[legId];
    const protection = doc.protections[legId];
    const stopId = protection?.stopClientOrderId;
    requireValue(leg?.candidate.symbol === symbol && leg.candidate.effectiveSide === "SHORT"
      && leg.entryTs === start && !doc.state.executionReview && doc.state.foreign.length === 0
      && (committed ? leg.status === "CLOSED" && leg.qty === 0 && protection.phase === "CLOSED"
        : leg.status === "OPEN" && leg.qty === positionSize && protection?.phase === "STOP_CONFIRMED")
      && (committed || stopId), "V4_LTC_OWNED_LEG_CHANGED");
    function verifyShared() {
      const pending = JSON.parse(readFileSync(pendingPath, "utf8"));
      requireValue(hash(readFileSync(holdPath)) === holdDigest
        && pending.schema === "disdex-pending-exposure/v1" && pending.accountScope === "ASTER_FUTURES"
        && Number.isSafeInteger(pending.updatedAt) && pending.updatedAt >= closedAt
        && Date.now() - pending.updatedAt >= 0 && Date.now() - pending.updatedAt <= 900_000
        && pending.entries.every((item: { status: string }) => item.status === "RELEASED"),
      "V4_LTC_SHARED_AUTHORITY_CHANGED");
    }
    verifyShared();
    const client = new AsterV3Client({
      baseUrl: process.env.ASTER_FUTURES_BASE_URL,
      userAddress: process.env.ASTER_USER_ADDRESS,
      privateKey: process.env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,
      readOnlyRateLimitMaxRetries: 0, requestTimeoutMs: 10_000, fetchImpl: readOnly,
    });
    requireValue(client.hasTradingCredentials(), "V4_LTC_SIGNED_READ_UNAVAILABLE");
    async function read<T>(operation: () => Promise<T>): Promise<T> {
      for (let attempt = 0; ; attempt++) {
        await lease.renew();
        try { return await operation(); }
        catch (error) {
          const reason = error instanceof Error ? error.message : "";
          const delay = /^ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})$/.exec(reason);
          if (!delay || +delay[1] < 1 || +delay[1] > 8000 || attempt === 3) throw error;
          await new Promise(resolve => setTimeout(resolve, +delay[1] + 700));
        }
      }
    }
    const positions = await read(() => client.getPositions());
    const openOrders = await read(() => client.getOpenOrders());
    requireValue(positions.every(row => typeof row.positionAmt === "string" && row.positionAmt.trim()
      && Number(row.positionAmt) === 0) && openOrders.length === 0, "V4_LTC_ACCOUNT_NOT_FLAT");
    const trades = await read(() => client.getUserTrades(symbol, { startTime: start, limit: 50 }));
    const [entry, close] = [...trades].sort((a, b) => Number(a.time) - Number(b.time));
    requireValue(trades.length === 2 && hash(String(entry.id)) === entryFillDigest
      && hash(String(close.id)) === exitFillDigest && hash(String(close.orderId)) === exitOrderDigest
      && entry.time === openedAt && entry.positionSide === "BOTH" && close.positionSide === "BOTH"
      && close.time === closedAt && close.side === "BUY" && Number(close.qty) === positionSize
      && Number(close.price) === 43.18 && Number(close.commission) === 0.00721969
      && Number(close.realizedPnl) === -0.01254, "V4_LTC_SIGNED_FILLS_CHANGED");
    const order = await read(() => client.request({
      method: "GET", path: "/fapi/v3/order", signed: true,
      params: { symbol, orderId: String(close.orderId) }, ratePriority: "RECONCILIATION",
    })) as AsterOrderResponse;
    requireValue(order.symbol === symbol && String(order.orderId) === String(close.orderId)
      && typeof order.clientOrderId === "string" && /^[A-Za-z0-9_.:/-]{1,128}$/.test(order.clientOrderId)
      && order.type === "MARKET" && order.status === "FILLED" && order.side === "BUY"
      && order.reduceOnly === true && Number(order.executedQty) === positionSize
      && Number(order.avgPrice) === 43.18, "V4_LTC_SIGNED_CLOSE_ORDER_CHANGED");
    const funding = await read(() => client.getIncomeHistory({
      symbol, incomeType: "FUNDING_FEE", startTime: openedAt, endTime: closedAt, limit: 50,
    }));
    requireValue(funding.length === 0, "V4_LTC_SIGNED_FUNDING_CHANGED");
    const eventId = "venue-exit:" + symbol + ":" + String(close.id);
    let next = doc;
    if (!committed) {
      const stop = await read(() => client.getOrder(symbol, stopId!));
      requireValue(stop.status === "EXPIRED", "V4_LTC_RESIDENT_STOP_NOT_EXPIRED");
      next = reconcileV4ExternalFlatClose(doc, {
        positions, openOrders, stop, trades, funding, pendingCount: 0, observedAt: Date.now(),
      });
    }
    requireValue(next.state.legs[legId]?.status === "CLOSED" && next.state.legs[legId].qty === 0
      && Math.abs(next.state.legs[legId].realizedUsd + 0.01254) < 1e-10
      && Math.abs(next.state.legs[legId].feesUsd - 0.01443437) < 1e-10
      && next.protections[legId]?.phase === "CLOSED"
      && next.state.journal.some(event => event.type === "EXIT_FILL" && event.eventId === eventId
        && event.actualFillTs === closedAt)
      && Object.values(next.state.legs).every(other => other.status === "CLOSED" || other.status === "CANCELLED")
      && Object.values(next.intents).every(intent => intent.stage === "TERMINAL"), "V4_LTC_SETTLED_STATE_INVALID");
    const baseline = JSON.parse(readFileSync(baselinePath, "utf8"));
    requireValue(baseline.schema === "stable4-live-baseline/v1" && baseline.atMs === 1796550648606, "V4_LTC_DD_BASELINE_CHANGED");
    const proof = {
      schema: "stable4-dd-owner-manual-close/v1", baselineAt: baseline.atMs, runner: "V4", symbol,
      clientOrderId: order.clientOrderId, orderId: String(close.orderId), fillId: String(close.id),
      atMs: closedAt, side: "BUY", quantity: positionSize, price: 43.18, reconciliationRunId: runId,
    };
    await lease.renew();
    verifyShared();
    requireValue(hash(readFileSync(statePath)) === ledgerDigest, "V4_LTC_LEDGER_COMMIT_RACE");
    if (mode === "apply" && !committed) {
      const result = store.commit(oldRevision, next);
      requireValue(result.revision === oldRevision + 1 && store.read().state.legs[legId]?.status === "CLOSED",
        "V4_LTC_LEDGER_READBACK_FAILED");
    }
    // Captured privately by Root. The workflow logs only counts and timings.
    console.log(JSON.stringify({ proof, committed: mode === "apply" || committed }));
  } finally {
    await lease.release();
  }
}

main().catch((error: unknown) => {
  const reason = error instanceof Error ? error.message : "";
  console.error(/^(V4_|ASTER_)[A-Z0-9_:]{3,120}$/.test(reason) ? reason : "V4_LTC_WITNESS_FAILED_CLOSED");
  process.exitCode = 1;
});
