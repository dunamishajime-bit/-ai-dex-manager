import test from "node:test";
import assert from "node:assert/strict";
import { QUALITY102_CAUSAL_V1 } from "../config/disdexQuality102CausalV1Runtime";
import { QAON7_H, QAON7_M5, QAON7_POLICY } from "../lib/disdex-q102-qaon7-observation";
import { QAON7_H1_ASSET, QAON7_H1_ASSET_SHA256, loadQaon7AnchoredHistory, replayAnchoredQaon7 } from "../lib/disdex-q102-qaon7-entry";
import type { Qaon7Lifecycle } from "../lib/disdex-q102-qaon7-state";
import type { Qaon7HistoryObservation } from "../lib/disdex-q102-qaon7-runtime-path";
import { Quality102CausalV1Runner } from "../lib/disdex-quality102-causal-v1-runner";
import type { Quality102CausalV1Signal } from "../lib/disdex-quality102-causal-v1-signal";
import { createQuality102CausalV1State, MemoryQuality102CausalV1StateStore } from "../lib/disdex-quality102-causal-v1-state";
import { MemoryLiveRunnerLock } from "../lib/live-runner-state";
import type { DirectOpenOrder, DirectPosition, DirectTradeCommand, DirectTradeResult } from "../lib/direct-trade-executor";
import { residentStopPlan, type ResidentStopOrder } from "../lib/venue-resident-stop";

const SHA = "5".repeat(40);
const REFERENCE = Date.UTC(2026, 11, 14, 13);
const SYMBOL = QAON7_POLICY.symbol;

function harness(input: {
    enabled?: boolean; risk?: string; priority?: string; partial?: "working" | "terminal"; partialExit?: boolean;
    otherOrder?: string; otherClientId?: string; omitOwn?: boolean; nativeShort?: boolean; signedStopChanges?: Partial<DirectOpenOrder>; duplicateSignedStop?: boolean;
} = {}) {
    let now = REFERENCE + 5_000;
    let reference = REFERENCE;
    let position: DirectPosition | undefined;
    let record: Qaon7Lifecycle | undefined;
    let candleHigh = 102;
    let candleLow = 99;
    let deadlineAvailable = false;
    const commands: DirectTradeCommand[] = [];
    const venueOrders = new Map<string, DirectTradeResult>();
    const stops = new Map<string, ResidentStopOrder>();
    const root = createQuality102CausalV1State("LIVE", SHA);
    root.updatedAt = now - 1_000;
    const symbol = input.nativeShort ? "OPUSDT" : SYMBOL;
    root.initialDaemonReconciliation = { runtimeCommitSha: SHA, completedAt: now - 1_000 };
    if (input.nativeShort) {
        const entryTs = REFERENCE;
        const stop = residentStopPlan({ strategy: "Q102", symbol, side: -1, entryTs, entryPrice: 100, quantity: 2, stopFraction: 0.05 });
        stops.set(stop.clientOrderId, { ...stop, orderId: 10, status: "NEW", executedQuantity: 0, averagePrice: 0 });
        root.position = {
            symbol, side: -1, entryTs, entryPrice: 100, quantity: 2, family: "PB", exitPolicy: "FIXED_HOLD_STOP",
            maxHoldHours: 1, hardStop: 0.05, bestPrice: 100, trailActive: false,
            residentStop: {
                symbol, side: "BUY", quantity: 2, originalQuantity: 2, stopPrice: stop.stopPrice,
                clientOrderId: stop.clientOrderId, orderId: 10, protected: true, readBackStatus: "VERIFIED", lastReconciledAt: now,
            },
        };
        replacePosition(-2);
    }
    const stateStore = new MemoryQuality102CausalV1StateStore(root, "LIVE", SHA);

    function replacePosition(quantity: number) {
        position = quantity ? {
            symbol, quantity, entryPrice: 100, markPrice: 100, positionSide: "BOTH",
            unrealizedPnl: 0, pnlPct: 0, notionalUsd: Math.abs(quantity) * 100, leverage: 5, updatedAt: now,
        } : undefined;
    }

    function runner() {
        return new Quality102CausalV1Runner({
            now: () => now,
            config: {
                mode: "LIVE", enabled: true, liveTradingEnabled: true, liveExecutionEnabled: true, operatorArmed: true,
                qaon7EntryEnabled: input.enabled ?? !input.nativeShort, residentStopRequired: true, profitFloorEnabled: !input.nativeShort,
                runtimeCommitSha: SHA, expectedRuntimeCommitSha: SHA, symbols: [symbol],
                maximumGross: QUALITY102_CAUSAL_V1.maximumGross, cryptoGrossCap: QUALITY102_CAUSAL_V1.cryptoGrossCap,
                totalGrossCap: QUALITY102_CAUSAL_V1.totalGrossCap, maximumPositions: QUALITY102_CAUSAL_V1.maximumPositions,
                maxSlippageBps: 35, minimumOrderNotionalUsd: 5, maximumEntryDelayMs: 15 * 60_000,
                maximumDailyLossPct: 7.5,
            },
            logger: { info() {}, warn() {}, error() {} },
            lock: new MemoryLiveRunnerLock(),
            stateStore,
            riskReader: async () => input.risk,
            signalBuilder: (): Quality102CausalV1Signal => ({
                strategyId: "QUALITY102_CAUSAL_V1",
                referenceTs: reference, side: 0, requestedGross: 0, brkEnabled: true,
                dataCutoffTs: reference - QAON7_H, reason: input.priority ?? "QUALITY102_CAUSAL_V4_NO_SIGNAL",
            }),
            marketData: {
                load: async () => ({ candlesBySymbol: {} }),
                loadQaon7ExitEvidence: async (first, before, deadline) => ({
                    bars: Array.from({ length: (before - first) / QAON7_M5 }, (_, i) => ({
                        ts: first + i * QAON7_M5, open: 100, high: candleHigh, low: candleLow, close: 101, volume: 42,
                    })),
                    ...(deadlineAvailable && now >= deadline ? { deadlineOpen: { ts: deadline, open: 101 } } : {}),
                }),
            },
            qaon7Observer: async ({ decisionTs }): Promise<Qaon7HistoryObservation> => ({
                observedTs: decisionTs, sourceDataCutoffTs: reference - QAON7_H,
                status: "PREDICTION_READY", reason: "FIXTURE",
                feature: { entryTs: reference, f: Array(12).fill(0) },
                prediction: { pred: 0.02, agree: 0.7, side: "LONG", trainingCount: 80 },
                orderAuthority: false,
            }),
            qaon7Lifecycle: {
                load: async () => record ? { ...record } : undefined,
                save: async next => { record = { ...next }; },
            },
            residentStopGateway: {
                normalize: async plan => plan,
                openOrders: async () => [...stops.values()].filter(order => order.status === "NEW"),
                place: async plan => {
                    const order = { ...plan, orderId: 10 + stops.size, status: "NEW", executedQuantity: 0, averagePrice: 0 };
                    stops.set(order.clientOrderId, order);
                    return order;
                },
                getOrder: async (_symbol, id) => {
                    const found = stops.get(id);
                    assert.ok(found);
                    return found;
                },
                cancel: async (_symbol, id) => {
                    const found = stops.get(id);
                    assert.ok(found?.reduceOnly);
                    found.status = "CANCELED";
                },
            },
            executor: {
                getAccountSnapshot: async () => ({ availableBalance: 1_000, walletBalance: 1_000, asset: "USDT", updatedAt: now }),
                getPositions: async () => position ? [{ ...position, updatedAt: now }] : [],
                getOpenOrders: async () => input.otherOrder && !stops.size ? [{
                    symbol: input.otherOrder, side: "BUY", orderId: 98, clientOrderId: "other-order", type: "LIMIT",
                    status: "NEW", quantity: 2, executedQuantity: 0, reduceOnly: false, price: 100,
                }] : [...stops.values()].filter(order => order.status === "NEW").flatMap(order => {
                    const signed = { ...order, type: "STOP_MARKET", ...input.signedStopChanges };
                    if (input.otherOrder) {
                        const foreign = { ...signed, symbol: input.otherOrder, orderId: 98, clientOrderId: input.otherClientId ?? "other-order" };
                        return input.omitOwn ? [foreign] : [foreign, signed];
                    }
                    return input.duplicateSignedStop ? [signed, { ...signed }] : [signed];
                }),
                getMarketQuote: async () => ({
                    symbol, bidPrice: 100, askPrice: 100, bidQuantity: 100, askQuantity: 100,
                    midPrice: 100, spreadBps: 0, updatedAt: now,
                }),
                normalizeMarketQuantity: async (symbol, quantity, price) => ({
                    symbol, quantity, quantityText: String(quantity), minQuantity: 0, maxQuantity: 100_000,
                    stepSize: 0.001, minNotional: 5, notional: quantity * price,
                }),
                executeMarket: async command => {
                    commands.push(command);
                    const partial = command.reduceOnly ? input.partialExit : input.partial;
                    const size = partial ? command.quantity / 2 : command.quantity;
                    const status = partial ? partial === "working" ? "PARTIALLY_FILLED" : "EXPIRED" : "FILLED";
                    const result: DirectTradeResult = {
                        ...command,
                        status, requestedQuantity: command.quantity, submittedQuantity: command.quantity,
                        executedQuantity: size, averagePrice: 100, quoteQuantity: size * 100,
                        executionUnknown: false, reconciled: true, updatedAt: now,
                    };
                    replacePosition(command.reduceOnly ? command.quantity - size : size);
                    venueOrders.set(command.clientOrderId, result);
                    return result;
                },
                reconcileOrder: async (symbol, id) => {
                    const stop = stops.get(id);
                    if (stop) return {
                        ...stop, symbol, status: stop.status === "CANCELED" ? "CANCELED" : "NEW",
                        requestId: id, requestedQuantity: stop.quantity, submittedQuantity: stop.quantity,
                        quoteQuantity: 0, executionUnknown: false, reconciled: true, updatedAt: now,
                    };
                    const result = venueOrders.get(id);
                    assert.ok(result, "query only an existing simulated order ID");
                    return result;
                },
            },
        });
    }
    return {
        runner, commands, stops, stateStore,
        time: (stamp: number) => { now = stamp; },
        reference: (stamp: number) => { reference = stamp; },
        extremes: (high: number, low: number) => { candleHigh = high; candleLow = low; },
        provideDeadline: () => { deadlineAvailable = true; },
        lifecycle: () => record,
        settlePartial: () => {
            const entry = commands[0];
            const partial = venueOrders.get(entry.clientOrderId)!;
            partial.status = "FILLED";
            partial.executedQuantity = entry.quantity;
            replacePosition(entry.quantity);
        },
    };
}

test("Q102 keeps the exact resident STOP on a non-base short and can submit the normal reduce-only timeout exit", async () => {
    const t = harness({ nativeShort: true, risk: "SHARED_KILL_SWITCH:HOLD_PROTECTED" });
    const stop = [...t.stops.values()][0];
    const held = await t.runner().tick();
    assert.equal(held.status, "held", held.message);
    assert.equal(t.commands.length, 0);
    assert.equal(t.stops.size, 1);
    assert.equal(t.stops.get(stop.clientOrderId)?.status, "NEW");
    t.time(REFERENCE + QAON7_H + 5_000);
    const exit = await t.runner().tick();
    assert.equal(exit.exitReason, "time", exit.message);
    assert.equal(t.commands.length, 1);
    assert.equal(t.commands[0].side, "BUY");
    assert.equal(t.commands[0].quantity, 2);
    assert.equal(t.commands[0].reduceOnly, true);
    assert.equal((await t.stateStore.load()).position, undefined);
});

test("Q102 verifies held position and records real reconciliation without changing the entry time",async()=>{
 const t=harness({nativeShort:true});
 t.time(REFERENCE+120000);
 const held=await t.runner().tick();
 assert.equal(held.status,"held",held.message);
 const s=await t.stateStore.load();
 assert.equal(s.lastReconciledAt,REFERENCE+120000);
 assert.equal(s.position?.entryTs,REFERENCE);
 assert.equal(t.commands.length,0);
});
test("Q102 own protected reduce-only exit is independent of a separate symbol order",async()=>{
 const t=harness({nativeShort:true,otherOrder:"OTHERUSDT"});
 t.time(REFERENCE+QAON7_H+5000);
 const r=await t.runner().tick();
 assert.equal(r.exitReason,"time",r.message);
 assert.deepEqual(t.commands.map(c=>[c.symbol,c.side,c.reduceOnly]),[["OPUSDT","BUY",true]]);
});
test("Q102 never isolates a competing order for the owned symbol",async()=>{
 const t=harness({nativeShort:true,otherOrder:"OPUSDT"});
 t.time(REFERENCE+QAON7_H+5000);
 await t.runner().tick();assert.equal(t.commands.length,0);
});
test("unattributed exposure cannot open a new Q102 order while flat", async () => {
    const t = harness({ otherOrder: "OTHERUSDT" });
    const r = await t.runner().tick();
    assert.match(r.message ?? "", /UNKNOWN_OPEN_ORDER_OWNERSHIP/);
    assert.equal(t.commands.length, 0);
    assert.equal(t.stops.size, 0);
});
test("a foreign order cannot attest a held snapshot or substitute for a missing Q102 STOP", async () => {
    const t = harness({ nativeShort: true, otherOrder: "OTHERUSDT" });
    t.time(REFERENCE + 120000);
    const before = (await t.stateStore.load()).lastReconciledAt;
    assert.equal((await t.runner().tick()).status, "held");
    assert.equal((await t.stateStore.load()).lastReconciledAt, before);
    for (const extra of [{ omitOwn: true }, { otherClientId: "q102v1-orphan" }, { otherClientId: " " },
        { signedStopChanges: { reduceOnly: false } }]) {
        const u = harness({ nativeShort: true, otherOrder: "OTHERUSDT", ...extra });
        u.time(REFERENCE + QAON7_H + 5000);
        await u.runner().tick();
        assert.equal(u.commands.length, 0);
        assert.equal(u.stops.size, 1);
    }
});
test("Q102 withholds exit when signed STOP ownership or coverage does not match", async () => {
    for (const options of [
        { signedStopChanges: { orderId: 11 } },
        { signedStopChanges: { clientOrderId: "unowned" } },
        { signedStopChanges: { quantity: 1 } },
        { signedStopChanges: { stopPrice: 106 } },
        { signedStopChanges: { reduceOnly: false } },
        { signedStopChanges: { side: "SELL" as const } },
        { duplicateSignedStop: true },
    ]) {
        const t = harness({ nativeShort: true, ...options });
        t.time(REFERENCE + QAON7_H + 5_000);
        const result = await t.runner().tick();
        assert.match(result.message, /Q102_OWNED_RESIDENT_STOP_MISMATCH|UNKNOWN_OPEN_ORDER_OWNERSHIP/);
        assert.equal(t.commands.length, 0);
        assert.equal([...t.stops.values()][0].status, "NEW");
    }
});

test("flat QAON7 enters through Q102, uses 0.75x and attaches STOP5 before managing TP3", async () => {
    const t = harness();
    assert.equal((await t.runner().tick()).status, "completed");
    assert.equal(t.commands.length, 1);
    assert.equal(t.commands[0].quantity, 7.5);
    assert.equal(t.commands[0].reduceOnly, false);
    assert.equal([...t.stops.values()][0].stopPrice, 95);
    assert.equal(t.lifecycle()?.referenceTs, REFERENCE);
    assert.equal(await t.runner().qaon7ExitMonitoringRequired(), true);
    t.extremes(104, 99);
    t.time(REFERENCE + 2 * QAON7_M5 + 5_000);
    const exit = await t.runner().tick();
    assert.equal(exit.exitReason, "qaon7_tp3", exit.message);
    assert.equal(t.commands[1].reduceOnly, true);
    assert.equal([...t.stops.values()][0].status, "CANCELED");
    assert.equal((await t.stateStore.load()).position, undefined);
    assert.equal(await t.runner().qaon7ExitMonitoringRequired(), false);
});

test("entry is withheld when dormant, protected, or a higher route was rejected", async () => {
    for (const input of [
        { enabled: false },
        { risk: "SHARED_KILL_SWITCH:HOLD_PROTECTED" },
        { priority: "QUALITY102_CAUSAL_V4_REV_LONG_RET14_BELOW_24PCT_NO_BACKFILL" },
    ]) {
        const t = harness(input);
        await t.runner().tick();
        assert.equal(t.commands.length, 0);
        assert.equal(t.stops.size, 0);
    }
});

test("H24 waits for the exact venue deadline open while resident STOP remains", async () => {
    const t = harness();
    assert.equal((await t.runner().tick()).status, "completed");
    t.time(REFERENCE + 24 * QAON7_H + 5_000);
    const blocked = await t.runner().tick();
    assert.equal(blocked.message, "QAON7_DEADLINE_OPEN_UNAVAILABLE");
    assert.equal(t.commands.length, 1);
    assert.equal([...t.stops.values()][0].status, "NEW");
    t.provideDeadline();
    const exit = await t.runner().tick();
    assert.equal(exit.exitReason, "time", exit.message);
    assert.equal(t.commands[1].reduceOnly, true);
});

test("same-bar STOP wins and a working partial entry is protected without a replacement entry", async () => {
    const t = harness({ partial: "working" });
    const partial = await t.runner().tick();
    assert.equal(partial.message, "QAON7_PARTIAL_ENTRY_PROTECTED_SAME_ORDER_PENDING");
    assert.equal(t.commands.length, 1);
    const pending = (await t.stateStore.load()).pending;
    assert.equal(pending?.clientOrderId, t.commands[0].clientOrderId);
    assert.equal([...t.stops.values()][0].quantity, 3.75);
    t.settlePartial();
    assert.equal((await t.runner().tick()).status, "completed");
    assert.equal(t.commands.length, 1);
    assert.equal([...t.stops.values()].filter(order => order.status === "NEW")[0].quantity, 7.5);
    t.extremes(104, 94);
    t.time(REFERENCE + 2 * QAON7_M5 + 5_000);
    const exit = await t.runner().tick();
    assert.equal(exit.exitReason, "hard_stop", exit.message);
    assert.equal(t.commands[1].reduceOnly, true);
});

test("only the signed terminal partial amount is held and covered by STOP", async () => {
    const t = harness({ partial: "terminal" });
    const result = await t.runner().tick();
    assert.equal(result.status, "completed", result.message);
    assert.equal(t.commands.length, 1);
    assert.equal((await t.stateStore.load()).pending, undefined);
    assert.equal((await t.stateStore.load()).position?.quantity, 3.75);
    assert.equal([...t.stops.values()][0].quantity, 3.75);
});

test("a partial reduce-only take-profit retains STOP on the signed remainder", async () => {
    const t = harness({ partialExit: true });
    await t.runner().tick();
    t.extremes(104, 99);
    t.time(REFERENCE + 2 * QAON7_M5 + 5_000);
    const exit = await t.runner().tick();
    assert.equal(exit.message, "QAON7_PARTIAL_EXIT_REMAINDER_PROTECTED", exit.message);
    assert.equal(t.commands.length, 2);
    assert.equal(t.commands[1].reduceOnly, true);
    const state = await t.stateStore.load();
    assert.equal(state.pending, undefined);
    assert.equal(state.position?.quantity, 3.75);
    assert.equal([...t.stops.values()].filter(order => order.status === "NEW")[0].quantity, 3.75);
});

test("the 24-hour interval survives a new runner instance and a completed exit", async () => {
    const t = harness();
    await t.runner().tick();
    t.extremes(104, 99);
    t.time(REFERENCE + 2 * QAON7_M5 + 5_000);
    await t.runner().tick();
    t.reference(REFERENCE + 6 * QAON7_H);
    t.time(REFERENCE + 6 * QAON7_H + 5_000);
    assert.equal((await t.runner().tick()).status, "no-change");
    assert.equal(t.commands.length, 2);
});

test("the sealed real-market history joins to closed bars and matches the original forecast", async () => {
    const archive = await loadQaon7AnchoredHistory(QAON7_H1_ASSET, QAON7_H1_ASSET_SHA256);
    const ref = Date.UTC(2025, 9, 1, 1);
    const capped = {
        AVAXUSDT: archive.AVAXUSDT.filter(row => row.timestampMs < ref - 48 * QAON7_H),
        BTCUSDT: archive.BTCUSDT.filter(row => row.timestampMs < ref - 48 * QAON7_H),
    };
    const current = {
        AVAXUSDT: archive.AVAXUSDT.filter(row => row.timestampMs >= ref - 72 * QAON7_H && row.timestampMs < ref),
        BTCUSDT: archive.BTCUSDT.filter(row => row.timestampMs >= ref - 72 * QAON7_H && row.timestampMs < ref),
    };
    const open = archive.AVAXUSDT.find(row => row.timestampMs === ref)!.open;
    const history = { candlesBySymbol: current, entryOpenBySymbol: { AVAXUSDT: { timestampMs: ref, open } } };
    const result = replayAnchoredQaon7(capped, history, ref + 5_000);
    assert.equal(result.prediction?.side, "SHORT");
    assert.equal(result.prediction?.agree, 0.65);
    assert.ok(Math.abs(result.prediction!.pred - (-0.01478647383998979)) < 1e-12);
    current.AVAXUSDT[0] = { ...current.AVAXUSDT[0], baseVolume: current.AVAXUSDT[0].baseVolume! + 1 };
    assert.throws(() => replayAnchoredQaon7(capped, history, ref + 5_000), /QAON7_ANCHORED_HISTORY_SEAM_MISMATCH/);
});
