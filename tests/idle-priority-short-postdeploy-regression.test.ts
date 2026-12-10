import assert from "node:assert/strict";
import test from "node:test";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { IdlePriorityShortRunner, coreAndSidecarExposure } from "../lib/idle-priority-short-runner";
import { emptyIdleState, type IdlePending, type IdleState } from "../lib/idle-priority-short-state";
import type { IdleSignal } from "../lib/idle-priority-short-signal";

const SHA = "a".repeat(40);
const now = 1_800_000_000_000;

function position(symbol: string, notionalUsd: number, quantity = -1) {
    return {
        symbol,
        quantity,
        entryPrice: 100,
        markPrice: 100,
        unrealizedPnl: 0,
        pnlPct: 0,
        notionalUsd,
        positionSide: "BOTH",
        leverage: 5,
        updatedAt: now,
    } as any;
}

function signal(symbol: "TAOUSDT" | "TIAUSDT" | "DOTUSDT" | "JUPUSDT" | "RENDERUSDT", decisionTs: number): IdleSignal {
    return {
        accepted: true,
        symbol,
        route: ({
            TAOUSDT: "IDLE_TAO_BREAKDOWN_SHORT_RELWEAK2",
            TIAUSDT: "IDLE_TIA_BREAKDOWN_SHORT_VOLCAP100",
            DOTUSDT: "IDLE_DOT_MOMENTUM_SHORT_BTCREL",
            JUPUSDT: "IDLE_JUP_RELATIVE_SHORT",
            RENDERUSDT: "IDLE_RENDER_RELATIVE_SHORT",
        } as const)[symbol],
        side: "SHORT",
        holdHours: symbol === "TIAUSDT" || symbol === "DOTUSDT" ? 24 : 12,
        reason: "fixture",
        features: {
            decisionTs,
            signalTs: decisionTs - 3_600_000,
            ret12: -0.04,
            ret24: -0.05,
            btc24: -0.01,
            rel24: -0.04,
            atrRatio: 0.01,
            volumeRatio: 2,
            breakoutLong24: false,
            breakoutShort24: true,
            breakdown24: true,
        },
    };
}

function runner(overrides: Record<string, any> = {}) {
    const stateStore = {
        saved: undefined as IdleState | undefined,
        async save(state: IdleState) { this.saved = structuredClone(state); },
        async load() { return this.saved || emptyIdleState(SHA, now); },
    };
    const dependencies: any = {
        marketData: { async load() { throw new Error("not-used"); } },
        executor: {},
        adapter: {},
        client: {},
        stateStore,
        lock: {},
        runtime: {
            runtimeSha: SHA,
            mode: "LIVE",
            enabled: true,
            maximumSlippageBps: 20,
        },
        now: () => now,
        logger: { info() {}, warn() {}, error() {} },
        ...overrides,
    };
    return { instance: new IdlePriorityShortRunner(dependencies), dependencies, stateStore };
}

test("Idle ownership is durable-state backed; same symbol owned by another strategy is baseline exposure", () => {
    const rows = [
        position("DOTUSDT", 100),
        position("TIAUSDT", 100),
        position("HYPEUSDT", 20, 1),
    ];
    const exposure = coreAndSidecarExposure(rows, 100, new Set(["DOTUSDT"]));
    assert.equal(exposure.cryptoGross, 2.2);
    assert.equal(exposure.baselineOpenPositions, 1, "TIA is not Idle-owned merely because it is an Idle universe symbol");
    assert.equal(exposure.nonBaselineCryptoExposure, 0.2);
});

test("an unknown non-flat venue row is a baseline blocker, not an Idle-owned position", () => {
    const exposure = coreAndSidecarExposure([position("SUSHIUSDT", 100)], 100);
    assert.equal(exposure.baselineOpenPositions, 1);
    assert.equal(exposure.totalGross, 1);
    assert.equal(exposure.nonBaselineCryptoExposure, 0);
});

test("per-symbol cooldown is not global and is exactly 12h", () => {
    const { instance } = runner();
    const r = instance as any;
    const state = emptyIdleState(SHA, now);
    const t = 1_776_538_800_000;
    const render = signal("RENDERUSDT", t);
    const tao = signal("TAOUSDT", t);
    assert.equal(r.candidateLifecycleAllows(state, render), true);
    r.markCandidateLifecycle(state, render);
    assert.equal(r.candidateLifecycleAllows(state, tao), true, "same-timestamp different symbol must remain eligible");
    assert.equal(r.candidateLifecycleAllows(state, signal("RENDERUSDT", t + 11 * 3_600_000)), false);
    assert.equal(r.candidateLifecycleAllows(state, signal("RENDERUSDT", t + 12 * 3_600_000)), true);
});

test("venue STOP fill on the paused TIA symbol is reconciled as a normal exit and surviving TP is cancelled", async () => {
    const cancelled: string[] = [];
    const stopId = "idle-stop-fixture";
    const tpId = "idle-tp-fixture";
    const { instance, stateStore } = runner({
        executor: {
            async reconcileOrder(_symbol: string, id: string) {
                return id === stopId
                    ? { status: "FILLED", executedQuantity: 1, executionUnknown: false }
                    : { status: "NEW", executedQuantity: 0, executionUnknown: false };
            },
        },
        adapter: { async cancel(id: string) { cancelled.push(id); } },
    });
    const state = emptyIdleState(SHA, now);
    state.positions = [{
        symbol: "TIAUSDT",
        route: "IDLE_TIA_BREAKDOWN_SHORT_VOLCAP100",
        side: "SHORT",
        signalTs: now - 5 * 3_600_000,
        entryTs: now - 4 * 3_600_000,
        exitTs: now + 20 * 3_600_000,
        entryPrice: 100,
        quantity: 1,
        holdHours: 24,
        gross: 1,
        stopPrice: 110,
        takeProfitPrice: 75,
        stopClientOrderId: stopId,
        takeProfitClientOrderId: tpId,
        protectionVerified: true,
    }];
    const changed = await (instance as any).reconcileVenueProtectiveFills(state, [], [{
        symbol: "TIAUSDT", clientOrderId: tpId, quantity: 1, executedQuantity: 0, status: "NEW", reduceOnly: true,
    }]);
    assert.equal(changed, true);
    assert.equal(state.positions.length, 0);
    assert.equal(state.lastDecision?.reason, "EXIT:HARD_STOP_VENUE_RECONCILED");
    assert.deepEqual(cancelled, [tpId]);
    assert.equal(stateStore.saved?.positions.length, 0);
});

test("an existing TIA EXIT pending can reconcile after restart without an exposure reservation", async () => {
    const cancelled: string[] = [];
    const { instance } = runner({
        executor: {
            async reconcileOrder() { return { status: "FILLED", executedQuantity: 1, executionUnknown: false }; },
            async getPositions() { return []; },
        },
        adapter: { async cancel(id: string) { cancelled.push(id); } },
    });
    const state = emptyIdleState(SHA, now);
    state.positions = [{
        symbol: "TIAUSDT", route: "IDLE_TIA_BREAKDOWN_SHORT_VOLCAP100", side: "SHORT",
        signalTs: now - 4 * 3_600_000, entryTs: now - 3 * 3_600_000, exitTs: now + 9 * 3_600_000,
        entryPrice: 100, quantity: 1, holdHours: 12, gross: 1, stopPrice: 110, takeProfitPrice: 75,
        stopClientOrderId: "stop", takeProfitClientOrderId: "tp", protectionVerified: true,
    }];
    state.pending = {
        action: "EXIT", phase: "submitted", symbol: "TIAUSDT", route: "IDLE_TIA_BREAKDOWN_SHORT_VOLCAP100",
        clientOrderId: "exit", idempotencyKey: "exit", quantity: 1, expectedPrice: 101,
        signalTs: now - 4 * 3_600_000, decisionTs: now, holdHours: 12,
        createdAt: now - 1_000, updatedAt: now - 1_000, reason: "FIXED_HOLD_EXIT",
    } satisfies IdlePending;
    const lock = { async releaseReservation() { throw new Error("EXIT must not require reservation"); } };
    const result = await (instance as any).reconcilePending(state, lock);
    assert.equal(result.status, "completed");
    assert.equal(state.pending, null);
    assert.equal(state.positions.length, 0);
    assert.deepEqual(cancelled.sort(), ["stop", "tp"]);
});

test("unprotected filled entry is safety-closed with BUY ask reference", async () => {
    let expectedPrice = 0;
    const { instance } = runner({
        executor: {
            async getMarketQuote() { return { bidPrice: 100, askPrice: 101, updatedAt: now }; },
            async executeMarket(command: any) {
                expectedPrice = command.expectedPrice;
                assert.equal(command.side, "BUY");
                assert.equal(command.reduceOnly, true);
                return { status: "FILLED", executedQuantity: 1, executionUnknown: false };
            },
            async getPositions() { return []; },
        },
        adapter: { async cancel() {} },
    });
    const state = emptyIdleState(SHA, now);
    const pending: IdlePending = {
        action: "ENTRY", phase: "submitted", symbol: "JUPUSDT", route: "IDLE_JUP_RELATIVE_SHORT",
        clientOrderId: "entry", idempotencyKey: "entry", reservationId: "reservation",
        quantity: 1, expectedPrice: 100, signalTs: now - 3_600_000, decisionTs: now,
        holdHours: 12, createdAt: now - 1_000, updatedAt: now - 1_000, reason: "fixture",
    };
    state.pending = pending;
    const result = await (instance as any).safetyCloseUnprotectedEntry(
        state,
        pending,
        position("JUPUSDT", 100, -1),
        { async releaseReservation() {}, async document() {} },
        "IDLE_PROTECTION_READBACK_FAILED",
    );
    assert.equal(expectedPrice, 101);
    assert.equal(result.status, "manual-review");
    assert.equal(state.pending, null);
    assert.match(String(state.manualReview), /SAFETY_CLOSED/);
});


test("open formal position short-circuits baseline snapshot clocks and refreshes durable Idle decision", async () => {
    const pendingPath = join(tmpdir(), `idle-pending-missing-${process.pid}-${Date.now()}.json`);
    const { instance, stateStore } = runner({
        executor: {
            async getMarketQuote() {
                return { symbol: "TAOUSDT", bidPrice: 99.9, askPrice: 100, bidQuantity: 100, askQuantity: 100, midPrice: 99.95, spreadBps: 10, updatedAt: now };
            },
        },
        runtime: {
            runtimeSha: SHA,
            mode: "LIVE",
            enabled: true,
            maximumSlippageBps: 20,
            pendingExposurePath: pendingPath,
            decisionPath: "/definitely/not/read/decision.json",
            v12DecisionPath: "/definitely/not/read/v12.json",
            q102DecisionPath: "/definitely/not/read/q102.json",
            penguStatePath: "/definitely/not/read/pengu.json",
            fetStatePath: "/definitely/not/read/fet.json",
            v52StatePath: "/definitely/not/read/v52.json",
        },
    });
    const state = emptyIdleState(SHA, now);
    const result = await (instance as any).enter(
        state,
        signal("TAOUSDT", now),
        { walletBalance: 100, availableBalance: 100 },
        [position("AVAXUSDT", 50, 1)],
        { async document() {} },
        { cryptoGross: 0, stockGross: 0, byStrategyGross: {} },
    );
    assert.equal(result.status, "no-change");
    assert.equal(result.message, "IDLE_BASELINE_NOT_IDLE");
    assert.equal(stateStore.saved?.lastDecision?.reason, "BASELINE_OPEN_OR_PENDING");
    assert.equal(stateStore.saved?.lastDecision?.decisionTs, now);
});

test("an unavailable volume denominator holds entries and keeps owned exit processing", async (t) => {
    const { mkdtemp, readFile, rm } = await import("node:fs/promises");
    const root = await mkdtemp(join(process.cwd(), ".idle-volume-regression-"));
    t.after(() => rm(root, { recursive: true, force: true }));
    const HOUR = 3_600_000;
    const decisionTs = Math.floor(now / HOUR) * HOUR;
    const rows = (quoteVolume: number) => Array.from({ length: 80 }, (_, i) => ({
        ts: decisionTs - (80 - i) * HOUR, open: 100, high: 101, low: 98, close: 100, quoteVolume,
    }));
    let exitChecks = 0;
    let submitted = 0;
    const details = join(root, "decision-details.json");
    const { instance, stateStore } = runner({
        marketData: {
            async load() {
                return { decisionTs, btc: rows(100), symbols: { TAOUSDT: rows(0), JUPUSDT: rows(100) }, residualSymbols: {} };
            },
        },
        executor: {
            async getAccountSnapshot() { return { walletBalance: 100 }; },
            async getPositions() { return [{
                symbol: "JUPUSDT", quantity: -1, positionSide: "BOTH",
            }]; },
            async getOpenOrders() { return ["stop-fixture", "tp-fixture"].map(clientOrderId => ({
                symbol: "JUPUSDT", clientOrderId, quantity: 1, status: "NEW", reduceOnly: true,
            })); },
            async getMarketQuote() { exitChecks++; return { updatedAt: now, bidPrice: 98, askPrice: 100 }; },
            async executeMarket() { submitted++; throw new Error("test fixture must not submit"); },
        },
        runtime: { runtimeSha: SHA, mode: "SHADOW", enabled: true, decisionDetailsPath: details,
            pendingExposurePath: join(root, "pending.json") },
        lock: { async acquire() { return { async release() {} }; } },
    });
    const state = emptyIdleState(SHA, now);
    state.positions = [{
        symbol: "JUPUSDT", route: "IDLE_JUP_RELATIVE_SHORT", side: "SHORT",
        signalTs: decisionTs - HOUR, entryTs: decisionTs, exitTs: now + HOUR,
        entryPrice: 100, quantity: 1, holdHours: 12, gross: 0.5,
        stopPrice: 115, takeProfitPrice: 80, stopClientOrderId: "stop-fixture",
        takeProfitClientOrderId: "tp-fixture", protectionVerified: true,
    }];
    await stateStore.save(state);
    const result = await instance.tick();
    assert.deepEqual([result.status, result.message], ["held", "IDLE_MARKET_VOLUME_UNAVAILABLE:TAOUSDT"]);
    assert.equal(exitChecks, 1, "existing position still passes ownership and exit inspection");
    assert.equal(submitted, 0);
    assert.equal(stateStore.saved?.manualReview, null);
    assert.equal(stateStore.saved?.positions[0].stopClientOrderId, "stop-fixture");
    assert.equal(JSON.parse(await readFile(details, "utf8")).finalReason, "IDLE_MARKET_VOLUME_UNAVAILABLE:TAOUSDT");
});

test("a temporary TIA entry pause keeps other symbols running and preserves the owned TIA exit", async (t) => {
    const { mkdtemp, readFile, rm } = await import("node:fs/promises");
    const root = await mkdtemp(join(process.cwd(), ".idle-tia-entry-pause-"));
    t.after(() => rm(root, { recursive: true, force: true }));
    const hour = 3_600_000;
    const decisionTs = Math.floor(now / hour) * hour;
    const rows = (quoteVolume: number) => Array.from({ length: 80 }, (_, i) => ({
        ts: decisionTs - (80 - i) * hour, open: 100, high: 102, low: 98, close: 100, quoteVolume,
    }));
    const tia = rows(100);
    tia[tia.length - 1] = {
        ...tia[tia.length - 1], high: 101, low: 89, close: 90, quoteVolume: 200,
    };
    const { computeIdlePriorityFeatures, evaluateIdlePriorityShort } = await import("../lib/idle-priority-short-signal");
    assert.equal(evaluateIdlePriorityShort("TIAUSDT", computeIdlePriorityFeatures(decisionTs, tia, rows(100))).accepted, true);

    const detailsPath = join(root, "decision-details.json");
    let tiaRows = rows(0);
    let ownedTia = false;
    let jupRows = rows(100);
    const { instance, stateStore } = runner({
        marketData: {
            async load() {
                return { decisionTs, btc: rows(100), symbols: { TIAUSDT: tiaRows, JUPUSDT: jupRows, TAOUSDT: rows(100) }, residualSymbols: {} };
            },
        },
        executor: {
            async getAccountSnapshot() { return { walletBalance: 100 }; },
            async getPositions() { return ownedTia ? [position("TIAUSDT", 100)] : []; },
            async getOpenOrders() {
                return ownedTia ? ["tia-stop", "tia-tp"].map(clientOrderId => ({
                    symbol: "TIAUSDT", clientOrderId, quantity: 1, status: "NEW", reduceOnly: true,
                })) : [];
            },
            async getMarketQuote(symbol: string) {
                assert.equal(symbol, "TIAUSDT");
                assert.equal(ownedTia, true, "the paused entry must not request a quote");
                return { updatedAt: now, bidPrice: 112, askPrice: 113 };
            },
            async executeMarket() { assert.fail("read-only regression must not submit"); },
        },
        runtime: { runtimeSha: SHA, mode: "SHADOW", enabled: true, decisionDetailsPath: detailsPath,
            pendingExposurePath: join(root, "pending.json") },
        lock: { async acquire() { return { async release() {} }; } },
    });
    const noEntry = async () => {
        const actual = await instance.tick();
        assert.deepEqual([actual.status, actual.message, actual.ordersSent], ["no-change", "IDLE_NO_GENERIC_CANDIDATE", 0]);
        const details = JSON.parse(await readFile(detailsPath, "utf8"));
        assert.deepEqual(details.symbols.map((row: { symbol: string }) => row.symbol), ["JUPUSDT", "TAOUSDT"]);
        assert.equal(stateStore.saved?.lastDecision?.decisionTs, decisionTs);
    };
    await t.test("zero TIA volume does not block an ordinary JUP decision", noEntry);
    await t.test("TIA satisfying the entry signal remains excluded", async () => {
        tiaRows = tia;
        await noEntry();
    });
    await t.test("the new-entry pause allows the existing TIA STOP exit decision", async () => {
        ownedTia = true;
        const state = emptyIdleState(SHA, now);
        state.positions = [{
            symbol: "TIAUSDT", route: "IDLE_TIA_BREAKDOWN_SHORT_VOLCAP100", side: "SHORT",
            signalTs: decisionTs - hour, entryTs: decisionTs, exitTs: now + hour,
            entryPrice: 100, quantity: 1, holdHours: 24, gross: 1,
            stopPrice: 110, takeProfitPrice: 75, stopClientOrderId: "tia-stop",
            takeProfitClientOrderId: "tia-tp", protectionVerified: true,
        }];
        await stateStore.save(state);
        const actual = await instance.tick();
        assert.deepEqual([actual.status, actual.message, actual.ordersSent], ["shadow", "IDLE_SHADOW_EXIT:TIAUSDT:HARD_STOP", 0]);
        assert.equal(stateStore.saved?.positions[0].stopClientOrderId, "tia-stop");
        ownedTia = false;
        await stateStore.save(emptyIdleState(SHA, now));
    });
    await t.test("unavailable non-TIA volume and stale non-TIA data still block entries", async () => {
        jupRows = rows(0);
        const unavailable = await instance.tick();
        assert.deepEqual([unavailable.status, unavailable.message, unavailable.ordersSent],
            ["held", "IDLE_MARKET_VOLUME_UNAVAILABLE:JUPUSDT", 0]);
        jupRows = rows(100).slice(0, -1);
        const stale = await instance.tick();
        assert.notEqual(stale.status, "no-change");
        assert.match(stale.message, /IDLE_INSUFFICIENT_EXACT_CLOSED_H1_HISTORY/);
        assert.equal(stale.ordersSent, 0);
    });
});
