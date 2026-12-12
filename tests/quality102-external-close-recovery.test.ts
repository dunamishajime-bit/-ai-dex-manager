import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { inspectQ102ExternalClose, prepareQ102ExternalClose } from "../lib/disdex-quality102-external-close";
import { createQuality102CausalV1State } from "../lib/disdex-quality102-causal-v1-state";

const SHA = "a".repeat(40);
const ENTRY_ID = "90071992547409931";
const STOP_ID = 22;
const EXIT_ID = "90071992547409933";
const ENTRY_KEY = "b".repeat(64);
const ENTRY_CLIENT = `q102v1-entry-${ENTRY_KEY}`.slice(0, 36);
const STOP_CLIENT = "q102-stop-" + "c".repeat(22);
const SYMBOL = "FETUSDT";
const TIME = 1796922114174;

function fixture() {
    const state = createQuality102CausalV1State("LIVE", SHA);
    state.lastCompletedIdempotencyKey = ENTRY_KEY;
    const plan = { symbol: SYMBOL, side: "BUY" as const, quantity: 776, stopPrice: 0.09366, reduceOnly: true as const, clientOrderId: STOP_CLIENT };
    state.position = {
        symbol: SYMBOL, quantity: 776, side: -1, entryPrice: 0.0892, entryTs: TIME,
        hardStop: 0.05, family: "BRK", stopLedger: { originalQuantity: 776, originalGross: 0.75, plans: [plan], fills: [] },
        residentStop: { ...plan, orderId: STOP_ID, protected: true, readBackStatus: "VERIFIED", originalQuantity: 776, lastReconciledAt: TIME + 20 },
    };
    const entry = { symbol: SYMBOL, side: "SELL" as const, positionSide: "BOTH" as const, status: "FILLED", type: "MARKET", orderId: ENTRY_ID, clientOrderId: ENTRY_CLIENT, reduceOnly: false, origQty: "776", executedQty: "776", avgPrice: "0.0892", time: TIME - 5, updateTime: TIME - 35 };
    const stop = { ...entry, side: "BUY" as const, status: "CANCELED", type: "STOP_MARKET", orderId: STOP_ID, clientOrderId: STOP_CLIENT, reduceOnly: true, executedQty: "0", stopPrice: "0.09366", updateTime: TIME + 4000 };
    const close = { ...entry, side: "BUY" as const, orderId: EXIT_ID, clientOrderId: "venue-close-1", reduceOnly: true, avgPrice: "0.0883", time: TIME + 4526, updateTime: TIME + 4501 };
    const opening = { symbol: SYMBOL, id: "90071992547409961", orderId: ENTRY_ID, positionSide: "BOTH" as const, side: "SELL" as const, time: TIME - 35, qty: "776", price: "0.0892" };
    const closing = { ...opening, id: "90071992547409963", orderId: EXIT_ID, side: "BUY" as const, time: TIME + 4501, price: "0.0883" };
    const client = {
        getOrder: async (_symbol: string, id: string) => id === ENTRY_CLIENT ? entry : stop,
        getOrderByVenueId: async (_symbol: string, id: string) => { assert.equal(id, EXIT_ID); return close; },
        getUserTrades: async (_symbol?: string, input?: { startTime: number }) => [opening, closing].filter(fill => !input || fill.time >= input.startTime),
        getPositions: async () => [{ symbol: SYMBOL, positionAmt: "0" }],
        getOpenOrders: async (): Promise<unknown[]> => [],
    };
    return { state, entry, stop, close, opening, closing, client };
}

test("signed full Q102 exit proves an external close without a STOP fill or state mutation", async () => {
    const sample = fixture();
    const before = structuredClone(sample.state);
    const proof = await inspectQ102ExternalClose({ ...sample, sourceSha: SHA, atMs: TIME + 5000 });
    assert.equal(proof.symbol, SYMBOL);
    assert.equal(proof.orderId, EXIT_ID);
    assert.equal(proof.fillId, sample.closing.id);
    assert.equal(proof.quantity, 776);
    assert.equal(proof.side, "BUY");
    assert.equal(proof.price, 0.0883);
    assert.deepEqual(sample.state, before);
});

test("only the approved fill produces a flat successor preserving the runtime and failure history", async () => {
    const sample = fixture();
    sample.state.failures.push({ occurredAt: TIME + 4800, message: "Q102_RESIDENT_STOP_FILL_RECONCILIATION:STOP_LEDGER_QUANTITY_UNRECONCILED" });
    const atMs = TIME + 5000;
    const expectedFillSha256 = createHash("sha256").update(JSON.stringify([sample.closing.id, EXIT_ID])).digest("hex");
    await assert.rejects(prepareQ102ExternalClose({ ...sample, sourceSha: SHA, atMs, expectedFillSha256: "f".repeat(64) }), /APPROVED_FILL_CHANGED/);
    const { next } = await prepareQ102ExternalClose({ ...sample, sourceSha: SHA, atMs, expectedFillSha256 });
    assert.equal(next.position, undefined);
    assert.equal(next.updatedAt, atMs);
    assert.equal(next.lastReconciledAt, atMs);
    assert.equal(next.lastProcessedReferenceTs, sample.closing.time);
    assert.equal(next.runtimeCommitSha, SHA);
    assert.deepEqual(next.failures, sample.state.failures);
    assert.ok(sample.state.position);
    await assert.rejects(prepareQ102ExternalClose({ ...sample, state: next, sourceSha: SHA, atMs, expectedFillSha256 }), /STATE_INELIGIBLE/);
});

test("the proof rejects unmatched trade, live STOP, incomplete close, unsafe numeric ID and pending state", async (t) => {
    const cases: [string, (sample: ReturnType<typeof fixture>) => void][] = [
        ["unrelated trade", s => { s.client.getUserTrades = async () => [s.opening, s.closing, { ...s.closing, id: "90071992547409965" }]; }],
        ["position remains", s => { s.client.getPositions = async () => [{ symbol: SYMBOL, positionAmt: "-1" }]; }],
        ["STOP still open", s => { s.client.getOpenOrders = async () => [s.stop]; }],
        ["STOP executed", s => { s.stop.executedQty = "1"; }],
        ["STOP still NEW", s => { s.stop.status = "NEW"; }],
        ["quantity short", s => { s.closing.qty = "775"; }],
        ["duplicate trade identity", s => { s.closing.id = s.opening.id; }],
        ["would reverse", s => { s.close.reduceOnly = false; }],
        ["entry identity changed", s => { s.entry.clientOrderId = "unrelated"; }],
        ["unsafe exchange ID", s => { Object.assign(s.closing, { id: Number(s.closing.id) }); }],
        ["pending submitted", s => { Object.assign(s.state, { pending: { phase: "submitted" } }); }],
    ];
    for (const [name, mutate] of cases) {
        await t.test(name, async () => {
            const sample = fixture();
            mutate(sample);
            const before = structuredClone(sample.state);
            await assert.rejects(inspectQ102ExternalClose({ ...sample, sourceSha: SHA, atMs: TIME + 5000 }), /^Error: Q102_EXTERNAL_CLOSE_/);
            assert.deepEqual(sample.state, before);
        });
    }
});
