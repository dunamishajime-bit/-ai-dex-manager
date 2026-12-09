import test from "node:test";
import assert from "node:assert/strict";
import fixture from "./fixtures/v12-v4-native-route-20261009.json";
import { adaptProductionCandidates } from "../lib/v12-v4-production-features";
import { applyProductionEvent, createProductionState, planProductionEntry } from "../lib/v12-v4-production-lifecycle";
import type { V4ExecutionDocument } from "../lib/v12-v4-execution-store";
import { reconcileV4ExternalFlatClose } from "../lib/v12-v4-venue-exit";
import { reconcileRetiredStop, waitForReconciliationLease } from "../scripts/ops/deploy/disdex-v4-aave-manual-reconcile";

async function simulateExternalClose() {
    const candidate = {
        ...adaptProductionCandidates({ ...fixture, source: { ...fixture.source, side: "SHORT", sourceEngine: "buildV12Signals" } }).candidates[0],
        requestedGross: 0.5,
    };
    let state = createProductionState({ equityUsd: 1_000, foreign: [], holdProtected: false });
    const reservation = await planProductionEntry(state, {
        candidate, ts: candidate.eligibleEntryTs, eventId: "reserve", referencePrice: 100, minimumOrderNotionalUsd: 5,
        quantityNormalizer: { normalizeMarketQuantity: async (_symbol, quantity, price) => ({
            quantity, quantityText: String(quantity), notional: quantity * price,
        }) } as Parameters<typeof planProductionEntry>[1]["quantityNormalizer"],
    });
    const { id } = reservation.leg;
    const at = reservation.ts;
    const symbol = candidate.symbol;
    state = applyProductionEvent(state, reservation);
    state = applyProductionEvent(state, { type: "ENTRY_FILL", eventId: "entry-fill", ts: at + 1, id, qty: 5, price: 100, feeUsd: 0.2 });
    state = applyProductionEvent(state, { type: "ENTRY_TERMINAL", eventId: "entry-terminal", ts: at + 2, id });
    const doc: V4ExecutionDocument = {
        schema: 2, releaseSha: "a".repeat(40), revision: 7, state,
        intents: {
            entry: { clientOrderId: "entry", legId: id, action: "ENTRY", sequence: 0, stage: "TERMINAL", venueOrderId: "1", createdAt: at, updatedAt: at + 2 },
            stop: { clientOrderId: "stop", legId: id, action: "STOP", sequence: 0, stage: "TERMINAL", venueOrderId: "2", createdAt: at + 2, updatedAt: at + 5 },
        },
        protections: { [id]: { legId: id, phase: "STOP_CONFIRMED", stopClientOrderId: "stop", protectedQty: 5, updatedAt: at + 2 } },
    };
    const proof: Parameters<typeof reconcileV4ExternalFlatClose>[1] = {
        positions: [], openOrders: [], pendingCount: 0, observedAt: at + 6,
        stop: { clientOrderId: "stop", orderId: 2, symbol, status: "EXPIRED", type: "STOP_MARKET", side: "BUY", reduceOnly: true, origQty: "5", executedQty: "0" },
        trades: [
            { symbol, id: 101, orderId: 1, side: "SELL", time: at + 1, price: "100", qty: "5", commission: "0.2", commissionAsset: "USDT" },
            { symbol, id: 103, orderId: 3, side: "BUY", time: at + 4, price: "102", qty: "5", commission: "0.204", commissionAsset: "USDT" },
        ],
        funding: [],
    };
    return { doc, id, proof };
}

test("actual external fill settles the leg and preserves the already-terminal STOP intent", async () => {
    const { doc, id, proof } = await simulateExternalClose();
    const next = reconcileRetiredStop(doc, "stop", proof, reconcileV4ExternalFlatClose);
    assert.equal(next.state.legs[id].status, "CLOSED");
    assert.equal(next.state.legs[id].qty, 0);
    assert.equal(next.state.legs[id].realizedUsd, -10);
    assert.equal(next.protections[id].phase, "CLOSED");
    assert.deepEqual(next.intents.stop, doc.intents.stop);
    assert.deepEqual(next.state.journal.slice(0, doc.state.journal.length), doc.state.journal);
    assert.equal(doc.state.legs[id].status, "OPEN");
});

test("partial, unrelated, unconfirmed or repeated exit evidence cannot settle the leg", async () => {
    const { doc, proof } = await simulateExternalClose();
    for (const invalid of [
        { ...proof, positions: [{ positionAmt: "-1" }] },
        { ...proof, stop: { ...proof.stop, status: "NEW" } },
        { ...proof, stop: { ...proof.stop, orderId: 4 } },
        { ...proof, trades: [proof.trades[0], { ...proof.trades[1], qty: "4" }] },
    ]) {
        assert.throws(() => reconcileRetiredStop(doc, "stop", invalid, reconcileV4ExternalFlatClose), /V4_EXTERNAL_CLOSE_/);
    }
    assert.throws(() => reconcileRetiredStop(doc, "entry", proof, reconcileV4ExternalFlatClose), /UNRECORDED_STOP_TERMINATION/);
    const settled = reconcileRetiredStop(doc, "stop", proof, reconcileV4ExternalFlatClose);
    assert.throws(() => reconcileRetiredStop(settled, "stop", proof, reconcileV4ExternalFlatClose), /OWNER_AMBIGUOUS/);
});

test("the exclusive account lock is retried only within a bounded wait", async () => {
    const lease = { id: "exclusive-owner" };
    let attempts = 0;
    const delays: number[] = [];
    const pause = async (ms: number) => { delays.push(ms); };
    assert.equal(await waitForReconciliationLease(async () => (++attempts === 3 ? lease : null), pause), lease);
    assert.deepEqual(delays, [1_200, 1_200]);
    attempts = 0;
    delays.length = 0;
    assert.equal(await waitForReconciliationLease(async () => { attempts++; return null; }, pause), null);
    assert.equal(attempts, 30);
    assert.equal(delays.reduce((a, b) => a + b, 0), 34_800);
});
