import assert from "node:assert/strict";
import test from "node:test";
import { coreAndSidecarExposure, IdlePriorityShortRunner } from "../lib/idle-priority-short-runner";
import { emptyIdleState } from "../lib/idle-priority-short-state";
import { proveIdleQ102Peer } from "../lib/idle-q102-peer-ownership";

const sha = "a".repeat(40);
const now = Date.UTC(2026, 11, 14, 18, 3);
const symbol = "RENDERUSDT";
const id = "q102-stop-" + "b".repeat(22);
const exchangeOrderId = "9007199254740993";

function fixture() {
    const plan = { symbol, clientOrderId: id, side: "BUY" as "BUY" | "SELL", quantity: 41.6, stopPrice: 2.1, reduceOnly: true };
    return {
        sha, now, signedReadStartedAt: now - 1_000, workerPid: 33, serviceStartedAt: now - 86_400_000,
        tick: {
            schema: "disdex-runner-tick/v1", runnerId: "QUALITY102_CAUSAL_V1", runtimeSha: sha, expectedSha: sha,
            serviceUnit: "disdex-quality102-causal-v1@" + sha + ".service", mainPid: 33,
            workingDirectory: "/home/deploy/disdex-trading/releases/" + sha,
            tickStartedAt: now - 30_000, tickCompletedAt: now - 500, status: "held", outcome: "held",
            reason: "QUALITY102_CAUSAL_V1_POSITION_HELD", ordersSent: 0, newOrdersAllowed: false,
        },
        state: {
            version: 1, runtimeCommitSha: sha, mode: "LIVE", strategyId: "QUALITY102_CAUSAL_V1", pending: null,
            initialDaemonReconciliation: { runtimeCommitSha: sha, completedAt: now - 80_000_000 },
            updatedAt: now - 3_600_000, lastReconciledAt: now - 3_600_000,
            position: {
                entryTs: now - 3_600_000, symbol, side: -1, entryPrice: 2, quantity: 41.6,
                residentStop: { ...plan, originalQuantity: 41.6, orderId: exchangeOrderId, protected: true, readBackStatus: "VERIFIED", lastReconciledAt: now - 2_000 },
                stopLedger: { originalQuantity: 41.6, plans: [plan], fills: [] },
            },
        },
        positions: [{ symbol, quantity: -41.6, entryPrice: 2, markPrice: 2.02, unrealizedPnl: -0.832, pnlPct: -1, notionalUsd: 84.032,
            positionSide: "BOTH" as const, leverage: 5, updatedAt: now - 200 }],
        orders: [{ ...plan, orderId: exchangeOrderId, executedQuantity: 0, status: "NEW", type: "STOP_MARKET" }],
    };
}

test("Q102's signed RENDER position and its entire resident STOP are recognized without excluding baseline exposure", () => {
    const value = fixture();
    assert.deepEqual(proveIdleQ102Peer(value), { symbol, stopClientOrderId: id });
    const portfolio = coreAndSidecarExposure(value.positions, 1_000);
    assert.equal(portfolio.baselineOpenPositions, 1);
    assert.equal(portfolio.totalGross, 0.084032);
});

test("Q102's newly filled holding is recognized when the same tick proves the resident STOP", () => {
    const value = fixture();
    Object.assign(value.tick, { status: "completed", outcome: "completed", reason: "QUALITY102_CAUSAL_V1_ENTRY_FILLED", ordersSent: 1, newOrdersAllowed: true });
    value.state.position.entryTs = value.tick.tickStartedAt + 1;
    assert.deepEqual(proveIdleQ102Peer(value), { symbol, stopClientOrderId: id });
    value.state.position.entryTs = value.tick.tickStartedAt - 1;
    assert.equal(proveIdleQ102Peer(value), undefined);
});

test("IDLE's ownership gate accepts the verified Q102 pair without taking ownership", async () => {
    const value = fixture();
    const before = emptyIdleState("c".repeat(40), now);
    const state = structuredClone(before);
    const runner = new IdlePriorityShortRunner({} as ConstructorParameters<typeof IdlePriorityShortRunner>[0]);
    const proof = proveIdleQ102Peer(value);
    assert.ok(proof);
    assert.equal(await runner["reconcileOwnership"](state, value.positions, value.orders), "IDLE_STATE_POSITION_MISMATCH:RENDERUSDT");
    assert.equal(await runner["reconcileOwnership"](state, value.positions, value.orders, proof), undefined);
    assert.deepEqual(state, before);
    assert.equal(coreAndSidecarExposure(value.positions, 1_000).baselineOpenPositions, 1);

    const otherPosition = { ...value.positions[0], symbol: "DOTUSDT" };
    assert.equal(await runner["reconcileOwnership"](state, [...value.positions, otherPosition], value.orders, proof), "IDLE_STATE_POSITION_MISMATCH:DOTUSDT");
    const otherOrder = { ...value.orders[0], symbol: "JUPUSDT", clientOrderId: "unknown-jup-stop" };
    assert.equal(await runner["reconcileOwnership"](state, value.positions, [...value.orders, otherOrder], proof), "IDLE_UNMANAGED_OPEN_ORDER:JUPUSDT:unknown-jup-stop");
});

test("even a consistent Q102 proof for another symbol cannot exempt it from IDLE ownership checks", () => {
    const value = fixture();
    for (const row of [value.positions[0], value.orders[0], value.state.position, value.state.position.residentStop, value.state.position.stopLedger.plans[0]]) {
        row.symbol = "DOTUSDT";
    }
    assert.equal(proveIdleQ102Peer(value), undefined);
});

const invalid: Record<string, (x: ReturnType<typeof fixture>) => void> = {
    "old signed snapshot": x => { x.signedReadStartedAt = now - 30_001; },
    "unbound release": x => { x.tick.runtimeSha = "c".repeat(40); },
    "different worker": x => { x.tick.mainPid = 34; },
    "previous hour": x => { x.tick.tickStartedAt -= 3_600_000; x.tick.tickCompletedAt -= 3_600_000; },
    "absent STOP": x => { x.orders.length = 0; },
    "other owner STOP": x => { x.orders[0].clientOrderId = "unowned"; },
    "adjacent large venue ID": x => { x.orders[0].orderId = "9007199254740992"; },
    "unexpected sibling order": x => { x.orders.push({ ...x.orders[0], clientOrderId: "sibling" }); },
    "partial STOP": x => { x.orders[0].executedQuantity = 0.1; },
    "wrong STOP quantity": x => { x.orders[0].quantity = 4.16; },
    "wrong trigger": x => { x.orders[0].stopPrice = 2.2; },
    "wrong direction": x => { x.orders[0].side = "SELL"; },
    "missing reduce-only flag": x => { x.orders[0].reduceOnly = false; },
    "unresolved position quantity": x => { x.positions[0].quantity = -20; },
    "unverified STOP in the journal": x => { x.state.position.residentStop.readBackStatus = "UNVERIFIED"; },
    "another local intent": x => { Object.assign(x.state, { pending: { action: "EXIT" } }); },
};
for (const [name, invalidate] of Object.entries(invalid)) {
    test("IDLE leaves " + name + " on the standard ownership safety path", () => {
        const value = fixture();
        invalidate(value);
        assert.equal(proveIdleQ102Peer(value), undefined);
    });
}
