import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { FileAccountOrderLock } from "../lib/disdex-account-order-lock";
import { Q102EntryIssuanceJournal } from "../lib/disdex-q102-entry-issuance";
import { emptyPendingExposureRegistry, readPendingExposureRegistry, upsertPendingExposure } from "../lib/disdex-pending-exposure-registry";

import { QUALITY102_CAUSAL_V1 } from "../config/disdexQuality102CausalV1Runtime";
import {
    Quality102CausalV1Runner,
    type Quality102CausalV1AccountLock,
    type Quality102CausalV1RunnerConfig,
} from "../lib/disdex-quality102-causal-v1-runner";
import {
    createQuality102CausalV1State,
    MemoryQuality102CausalV1StateStore,
    type Quality102CausalV1State,
} from "../lib/disdex-quality102-causal-v1-state";
import { MemoryLiveRunnerLock } from "../lib/live-runner-state";
import type {
    DirectAccountSnapshot,
    DirectMarketQuote,
    DirectOpenOrder,
    DirectPosition,
    DirectTradeCommand,
    DirectTradeExecutor,
    DirectTradeResult,
    NormalizedOrderQuantity,
} from "../lib/direct-trade-executor";
import type { Quality102CausalV1History, Quality102CausalV1Signal } from "../lib/disdex-quality102-causal-v1-signal";

const NOW = Date.UTC(2026, 8, 4, 12);
const SHA = "0123456789abcdef0123456789abcdef01234567";
const HISTORY: Quality102CausalV1History = {
    candlesBySymbol: {
        FETUSDT: Array.from({ length: 181 * 24 }, (_, index) => ({
            timestampMs: NOW - (181 * 24 - index) * 3_600_000,
            open: 100,
            high: 101,
            low: 99,
            close: 100,
            quoteVolume: 1000,
        })),
    },
};

class FakeExecutor implements DirectTradeExecutor {
    calls = { account: 0, positions: 0, orders: 0, quote: 0, normalize: 0, execute: 0, reconcile: 0 };
    account: DirectAccountSnapshot = { availableBalance: 1000, walletBalance: 1000, asset: "USDT", updatedAt: NOW - 1000 };
    positions: DirectPosition[] = [];
    openOrders: DirectOpenOrder[] = [];
    quote: DirectMarketQuote = { symbol: "FETUSDT", bidPrice: 99, askPrice: 101, bidQuantity: 100, askQuantity: 100, midPrice: 100, spreadBps: 200, updatedAt: NOW - 1000 };
    quoteResponses: DirectMarketQuote[] = [];
    executeResult: DirectTradeResult = {
        requestId: "",
        clientOrderId: "",
        symbol: "FETUSDT",
        side: "BUY",
        status: "FILLED",
        requestedQuantity: 5,
        submittedQuantity: 5,
        executedQuantity: 5,
        averagePrice: 101,
        quoteQuantity: 505,
        executionUnknown: false,
        reconciled: false,
    };

    async getAccountSnapshot() { this.calls.account += 1; return this.account; }
    async getPositions() { this.calls.positions += 1; return this.positions; }
    async getOpenOrders() { this.calls.orders += 1; return this.openOrders; }
    async getMarketQuote(symbol: string) {
        this.calls.quote += 1;
        const next = this.quoteResponses.length ? this.quoteResponses.shift()! : this.quote;
        return { ...next, symbol };
    }
    async normalizeMarketQuantity(symbol: string, requestedQuantity: number, referencePrice: number): Promise<NormalizedOrderQuantity> {
        this.calls.normalize += 1;
        return { symbol, quantity: requestedQuantity, quantityText: String(requestedQuantity), minQuantity: 0, maxQuantity: 1e9, stepSize: 0.001, minNotional: 5, notional: requestedQuantity * referencePrice };
    }
    async executeMarket(command: DirectTradeCommand) {
        this.calls.execute += 1;
        this.executeResult = { ...this.executeResult, requestId: command.requestId, clientOrderId: command.clientOrderId, symbol: command.symbol, side: command.side, requestedQuantity: command.quantity, submittedQuantity: command.quantity, executedQuantity: command.quantity };
        if (!command.reduceOnly) {
            this.positions = [{ symbol: command.symbol, quantity: command.quantity, entryPrice: command.expectedPrice, markPrice: command.expectedPrice, unrealizedPnl: 0, pnlPct: 0, notionalUsd: command.quantity * command.expectedPrice, positionSide: "BOTH", leverage: 1, updatedAt: NOW - 500 }];
        } else {
            this.positions = [];
        }
        return this.executeResult;
    }
    async reconcileOrder(symbol: string, clientOrderId: string) {
        this.calls.reconcile += 1;
        return { ...this.executeResult, symbol, clientOrderId, status: "UNKNOWN" as const, executionUnknown: true, reconciled: true, executedQuantity: 0, error: "not found" };
    }
}

function config(overrides: Partial<Quality102CausalV1RunnerConfig> = {}): Quality102CausalV1RunnerConfig {
    return {
        mode: "LIVE",
        enabled: true,
        liveTradingEnabled: true,
        liveExecutionEnabled: true,
        operatorArmed: true,
        runtimeCommitSha: SHA,
        expectedRuntimeCommitSha: SHA,
        symbols: ["FETUSDT"],
        maximumGross: QUALITY102_CAUSAL_V1.maximumGross,
        cryptoGrossCap: QUALITY102_CAUSAL_V1.cryptoGrossCap,
        totalGrossCap: QUALITY102_CAUSAL_V1.totalGrossCap,
        maximumPositions: QUALITY102_CAUSAL_V1.maximumPositions,
        maxSlippageBps: 35,
        minimumOrderNotionalUsd: 5,
        maximumEntryDelayMs: 2 * 3_600_000,
        maximumDailyLossPct: 7.5,
        ...overrides,
    };
}

function state(mode: "LIVE" | "SHADOW" = "LIVE", pending?: Quality102CausalV1State["pending"], reconciled = true): Quality102CausalV1State {
    return {
        ...createQuality102CausalV1State(mode, mode === "LIVE" ? SHA : ""),
        ...(pending ? { pending } : {}),
        ...(reconciled && mode === "LIVE" ? { initialDaemonReconciliation: { runtimeCommitSha: SHA, completedAt: NOW - 1000 } } : {}),
    };
}

function signal(overrides: Partial<Quality102CausalV1Signal> = {}): Quality102CausalV1Signal {
    return {
        strategyId: "QUALITY102_CAUSAL_V1",
        referenceTs: NOW - 3_600_000,
        side: 1,
        symbol: "FETUSDT",
        family: "HIGH_VOL",
        requestedGross: 0.5,
        reason: "NATURAL_SIGNAL",
        dataCutoffTs: NOW - 3_600_000,
        hardStop: 0.1,
        maxHoldHours: 72,
        brkEnabled: false,
        ...overrides,
    };
}

function deps(executor: FakeExecutor, initial: Quality102CausalV1State, cfg: Partial<Quality102CausalV1RunnerConfig> = {},
    customSignal = signal, lock: Quality102CausalV1AccountLock = new MemoryLiveRunnerLock()) {
    let loads = 0;
    return {
        runner: new Quality102CausalV1Runner({
            marketData: { load: async () => { loads += 1; return HISTORY; } },
            executor,
            stateStore: new MemoryQuality102CausalV1StateStore(initial, initial.mode, SHA),
            lock,
            config: config(cfg),
            now: () => NOW,
            riskReader: async () => undefined,
            signalBuilder: () => customSignal(),
            logger: { info: () => undefined, warn: () => undefined, error: () => undefined },
        }),
        loads,
    };
}

async function verifyIssuedAdditiveEntry() {
    const root = await mkdtemp(join(tmpdir(), "q102-entry-issuance-test-"));
    const originalClock = Date.now;
    const originalSha = process.env.DISDEX_RELEASE_SHA;
    Date.now = () => NOW;
    process.env.DISDEX_RELEASE_SHA = SHA;
    try {
        const registry = join(root, "pending.json");
        const journal = new Q102EntryIssuanceJournal(join(root, "state.json"), registry);
        const lock = new FileAccountOrderLock(join(root, "account.lock"), 120_000, registry);
        const writeRegistry = async (document = emptyPendingExposureRegistry(NOW)) => {
            await writeFile(registry, JSON.stringify(document), { mode: 0o600 });
        };
        await writeRegistry();
        const fake = new FakeExecutor();
        const peer: DirectPosition = { symbol: "PENGUUSDT", quantity: 1, entryPrice: 100, markPrice: 100,
            notionalUsd: 100, unrealizedPnl: 0, pnlPct: 0, positionSide: "BOTH", leverage: 5, updatedAt: NOW - 1000 };
        const stop: DirectOpenOrder = { symbol: peer.symbol, clientOrderId: "recv8-aaaaaaaaaaaaaaaa", side: "SELL",
            status: "NEW", type: "STOP_MARKET", reduceOnly: true, quantity: 1, executedQuantity: 0 };
        fake.positions = [peer];
        fake.openOrders = [stop];
        const stateStore = new MemoryQuality102CausalV1StateStore(state(), "LIVE", SHA);
        let held = false;
        const newRunner = () => new Quality102CausalV1Runner({
            marketData: { load: async () => HISTORY },
            executor: fake,
            stateStore,
            config: config(),
            lock,
            entryIssuance: journal,
            now: () => NOW,
            riskReader: async () => held ? "HOLD_PROTECTED" : undefined,
            signalBuilder: ({ sleeveOccupancy }) => signal(sleeveOccupancy.basePositionActive
                ? { side: 0, reason: "QUALITY102_CAUSAL_V4_BASE_NOT_IDLE" } : {}),
            logger: { info: () => undefined, warn: () => undefined, error: () => undefined },
        });
        const runner = newRunner();
        fake.openOrders = [];
        assert.equal((await runner.tick()).message, "QUALITY102_CAUSAL_V4_BASE_NOT_IDLE");
        assert.equal(fake.calls.execute, 0);
        await stateStore.save(state());
        fake.openOrders = [stop];
        held = true;
        assert.equal((await runner.tick()).message, "HOLD_PROTECTED");
        assert.equal(fake.calls.execute, 0);
        held = false;
        await upsertPendingExposure({ reservationId: "peer-fet", strategyId: "FET_BRK48_RESIDUAL",
            sleeve: "CRYPTO", symbol: "FETUSDT", side: "LONG", gross: 0.75, notionalUsd: 750, createdAt: NOW }, registry);
        assert.equal((await runner.tick()).message, "Q102_SHARED_SLOT_OR_SYMBOL_RESERVED");
        assert.equal(fake.calls.execute, 0);
        await writeRegistry();
        fake.positions = [{ ...peer, quantity: 29, notionalUsd: 2900 }];
        fake.openOrders = [{ ...stop, quantity: 29 }];
        assert.equal((await runner.tick()).ordersSent, 0);
        assert.equal(fake.calls.execute, 0);
        await stateStore.save(state());
        fake.positions = [peer];
        fake.openOrders = [stop];
        let originalOrder: DirectTradeCommand | undefined;
        fake.executeMarket = async command => {
            assert.equal(command.reduceOnly, false);
            assert.equal(command.symbol, "FETUSDT");
            assert.equal(await journal.hasActive(), true, "issue must be durable before the call");
            assert.deepEqual(fake.positions, [peer]);
            assert.deepEqual(fake.openOrders, [stop]);
            originalOrder = command;
            fake.calls.execute++;
            return { ...fake.executeResult, clientOrderId: command.clientOrderId, symbol: command.symbol,
                side: command.side, status: "UNKNOWN", executionUnknown: true, executedQuantity: 0 };
        };
        await runner.tick();
        assert.equal(fake.calls.execute, 1, "a protected different symbol with spare capacity reaches the executor");
        const pending = (await stateStore.load()).pending!;
        assert.equal(pending.phase, "submitted");
        const identity = await journal.requireOrder(pending, SHA);
        const before = await readPendingExposureRegistry(registry);
        const row = before.entries.find(item => item.reservationId === identity.reservationId)!;

        // A v1 peer rewrite discards all extra identity fields. Its stable v1
        // fields survive and the independent issue still identifies the order.
        await writeFile(registry, JSON.stringify({ ...before, entries: [{
            ...row, generation: 17, issuer: "newer-projection", clientOrderId: pending.clientOrderId,
        }] }));
        await upsertPendingExposure({ reservationId: "old-peer", strategyId: "FET_BRK48_RESIDUAL",
            sleeve: "CRYPTO", symbol: "ACHUSDT", side: "LONG", gross: 0.1, notionalUsd: 100, createdAt: NOW }, registry);
        const rewritten = JSON.parse(await readFile(registry, "utf8"));
        assert.equal(rewritten.entries.find((item: { reservationId: string }) => item.reservationId === identity.reservationId).generation, undefined);
        assert.equal(await journal.assertSharedReservation(identity, NOW, false), "PENDING");
        await assert.rejects(journal.requireOrder({ ...pending, clientOrderId: pending.clientOrderId + "x" }, SHA),
            /Q102_ISSUED_RESERVATION_ORDER_MISMATCH/);

        fake.reconcileOrder = async (symbol, clientOrderId) => {
            assert.equal(symbol, originalOrder?.symbol);
            assert.equal(clientOrderId, originalOrder?.clientOrderId, "restart must look up the original order");
            fake.calls.reconcile++;
            return { ...fake.executeResult, symbol, clientOrderId, side: pending.side, status: "REJECTED",
                executionUnknown: false, executedQuantity: 0, reconciled: true };
        };
        await writeRegistry({ ...before, entries: [{ ...row, createdAt: row.createdAt - 1 }] });
        assert.equal((await newRunner().tick()).message, "Q102_ISSUED_RESERVATION_SHARED_IDENTITY_MISMATCH");
        assert.equal((await readPendingExposureRegistry(registry)).entries[0].status, "PENDING");
        assert.equal(await journal.hasActive(), true);
        await writeRegistry();
        assert.equal((await newRunner().tick()).message, "Q102_ISSUED_RESERVATION_SHARED_IDENTITY_MISMATCH");
        assert.equal(await journal.hasActive(), true, "a rollback that drops the whole reservation cannot clear the independent issue");
        await writeRegistry(before);
        assert.match((await newRunner().tick()).message, /REJECTED_NO_RETRY/);
        assert.equal((await readPendingExposureRegistry(registry)).entries[0].status, "RELEASED");
        assert.equal(await journal.hasActive(), false);
        assert.equal(fake.calls.execute, 1);
        assert.deepEqual(fake.positions, [peer]);
        assert.deepEqual(fake.openOrders, [stop]);
    } finally {
        Date.now = originalClock;
        if (originalSha === undefined) delete process.env.DISDEX_RELEASE_SHA;
        else process.env.DISDEX_RELEASE_SHA = originalSha;
        await rm(root, { recursive: true });
    }
}

async function run(): Promise<void> {
    const runnerSource = readFileSync(resolve("lib/disdex-quality102-causal-v1-runner.ts"), "utf8");
    assert.match(
        runnerSource,
        /flattenExisting:\s*kill\.action === "FLATTEN_MANAGED"/,
        "Q102 shared Kill Switch must flatten existing positions only for hard FLATTEN_MANAGED",
    );
    assert.match(
        runnerSource,
        /existing protected Q102 position is retained during recovery grace/,
        "Q102 HOLD_PROTECTED must preserve existing protected positions while blocking new exposure",
    );
    assert.match(
        runnerSource,
        /reduceV12DynamicResidualForCoreConflict/,
        "Q102 Core entry must be able to reclaim lower-priority V12 Dynamic residual capacity",
    );
    assert.match(
        runnerSource,
        /unmanagedOpenOrders/,
        "Q102 entry must distinguish managed protective orders from conflicting orders",
    );
    {
        const fake = new FakeExecutor();
        assert.doesNotThrow(() => deps(fake, state(), { symbols: ["AVAXUSDT"] }, () => signal({ symbol: "AVAXUSDT" })));
    }

    {
        const fake = new FakeExecutor();
        fake.positions = [{ symbol: "AVAXUSDT", quantity: 1, entryPrice: 100, markPrice: 100, unrealizedPnl: 0, pnlPct: 0, notionalUsd: 100, positionSide: "BOTH", leverage: 1, updatedAt: NOW - 500 }];
        const built = deps(fake, state(), { symbols: ["AVAXUSDT"] }, () => signal({ side: 0, symbol: undefined, requestedGross: 0, reason: "BASE_IDLE_TEST" }));
        const result = await built.runner.tick();
        assert.equal(result.status, "no-change");
        assert.equal(fake.calls.execute, 0);
    }

    {
        const fake = new FakeExecutor();
        const initial = state();
        initial.updatedAt = NOW - 5_000;
        initial.lastProcessedReferenceTs = NOW - 3_600_000;
        const built = deps(fake, initial, { symbols: ["FETUSDT"] }, () => signal({
            referenceTs: NOW,
            side: 0,
            symbol: undefined,
            requestedGross: 0,
            reason: "QUALITY102_CAUSAL_V4_NO_SIGNAL",
        }));
        const result = await built.runner.tick();
        assert.equal(result.status, "no-change");
        const saved = await (built.runner as unknown as { dependencies: { stateStore: { load(): Promise<Quality102CausalV1State> } } }).dependencies.stateStore.load();
        assert.equal(saved.lastProcessedReferenceTs, NOW);
        assert.equal(saved.updatedAt, NOW);
        assert.equal(fake.calls.execute, 0);
    }

    {
        const fake = new FakeExecutor();
        const built = deps(fake, state("SHADOW"), { mode: "SHADOW", enabled: true, liveTradingEnabled: false, liveExecutionEnabled: false, operatorArmed: false });
        const result = await built.runner.tick();
        assert.equal(result.status, "shadow");
        assert.equal(fake.calls.account + fake.calls.positions + fake.calls.orders + fake.calls.quote + fake.calls.normalize + fake.calls.execute + fake.calls.reconcile, 0);
    }

    {
        const fake = new FakeExecutor();
        const built = deps(fake, state(), { operatorArmed: false });
        await assert.rejects(() => built.runner.tick(), /OPERATOR_ARM_REQUIRED/);
        assert.equal(fake.calls.execute, 0);
    }

    {
        const fake = new FakeExecutor();
        fake.account = { ...fake.account, updatedAt: NOW - 10 * 60_000 };
        const built = deps(fake, state());
        const result = await built.runner.tick();
        assert.equal(result.status, "blocked-local");
        assert.match(result.message, /STALE_OR_INVALID/);
        assert.equal(fake.calls.execute, 0);
    }

    {
        const fake = new FakeExecutor();
        fake.quote = { ...fake.quote, bidQuantity: 0 };
        const built = deps(fake, state());
        const result = await built.runner.tick();
        assert.equal(result.status, "blocked-local");
        assert.match(result.message, /entry quote is stale or invalid/i);
        assert.equal(fake.calls.execute, 0);
    }

    {
        const fake = new FakeExecutor();
        const pending = { idempotencyKey: "pending", clientOrderId: "q102v1-pending", phase: "submitted" as const, symbol: "FETUSDT", side: "BUY" as const, quantity: 5, reduceOnly: false, referenceTs: NOW - 3_600_000, createdAt: NOW - 1000, updatedAt: NOW - 1000, hardStop: 0.1 };
        const built = deps(fake, state("LIVE", pending));
        const result = await built.runner.tick();
        assert.equal(result.status, "manual-review");
        assert.equal(fake.calls.reconcile, 1);
        assert.equal(fake.calls.execute, 0);
    }

    {
        const fake = new FakeExecutor();
        fake.quoteResponses = [
            { ...fake.quote, updatedAt: NOW - 1000 },
            { ...fake.quote, updatedAt: NOW - 10 * 60_000 },
        ];
        const built = deps(fake, state());
        const result = await built.runner.tick();
        assert.equal(result.status, "blocked-local");
        assert.equal(result.message, "Q102_PENDING_QUOTE_STALE_OR_INVALID_RETRYABLE_NO_ORDER");
        assert.equal(fake.calls.execute, 0);
        const saved = await (built.runner as unknown as { dependencies: { stateStore: { load(): Promise<Quality102CausalV1State> } } }).dependencies.stateStore.load();
        assert.equal(saved.pending, undefined);
        assert.equal(saved.lastProcessedReferenceTs, undefined);
        assert.match(saved.failures.at(-1)?.message || "", /RETRYABLE_NO_ORDER/);
    }

    {
        const fake = new FakeExecutor();
        const order: string[] = [];
        let held = false;
        const lock: Quality102CausalV1AccountLock = {
            acquire: async (ownerId) => {
                held = true;
                return {
                    ownerId,
                    acquiredAt: NOW,
                    reserve: async () => {
                        assert.equal(held, true, "entry reservation must own the account lock");
                        order.push("reserve");
                        return { reservationId: "fixture-1" };
                    },
                    releaseReservation: async () => {
                        assert.equal(held, true, "reservation release must own the account lock");
                        order.push("release-reservation");
                    },
                    release: async () => {
                        held = false;
                        order.push("release-lock");
                    },
                };
            },
        };
        const send = fake.executeMarket.bind(fake);
        fake.executeMarket = async (command) => {
            assert.equal(held, true, "submission must own the account lock");
            order.push("submit");
            return send(command);
        };
        const built = deps(fake, state(), {}, signal, lock);
        const result = await built.runner.tick();
        assert.equal(result.status, "completed");
        assert.deepEqual(order, ["reserve", "submit", "release-reservation", "release-lock"]);
        assert.equal(result.ordersSent, 1);
        assert.equal(fake.calls.execute, 1);
        const saved = await (built.runner as unknown as { dependencies: { stateStore: { load(): Promise<Quality102CausalV1State> } } }).dependencies.stateStore.load();
        assert.equal(saved.position?.symbol, "FETUSDT");
        assert.equal(saved.position?.hardStop, 0.1);
        assert.equal(saved.position?.trailActive, false);
    }

    {
        const fake = new FakeExecutor();
        fake.positions = [{
            symbol: "PENGUUSDT",
            quantity: 1,
            entryPrice: 100,
            markPrice: 100,
            unrealizedPnl: 0,
            pnlPct: 0,
            notionalUsd: 100,
            positionSide: "BOTH",
            leverage: 5,
            updatedAt: NOW - 1000,
        }];
        fake.openOrders = [
            { symbol: "PENGUUSDT", clientOrderId: "recv8-aaaaaaaaaaaaaaaa", side: "SELL", status: "NEW", type: "STOP_MARKET", reduceOnly: true, quantity: 0.5, executedQuantity: 0 },
            { symbol: "PENGUUSDT", clientOrderId: "recv8-bbbbbbbbbbbbbbbb", side: "SELL", status: "NEW", type: "STOP_MARKET", reduceOnly: true, quantity: 0.5, executedQuantity: 0 },
        ];
        const built = deps(fake, state());
        const result = await built.runner.tick();
        assert.equal(result.status, "completed");
        assert.equal(fake.calls.execute, 1);
    }

    {
        const fake = new FakeExecutor();
        const built = deps(fake, state("LIVE", undefined, false));
        const result = await built.runner.tick();
        assert.equal(result.status, "held");
        assert.match(result.message, /INITIAL_DAEMON_RECONCILIATION_PASS/);
        assert.equal(fake.calls.execute, 0);
        const saved = await (built.runner as unknown as { dependencies: { stateStore: { load(): Promise<Quality102CausalV1State> } } }).dependencies.stateStore.load();
        assert.equal(saved.initialDaemonReconciliation?.runtimeCommitSha, SHA);
        assert.equal(saved.updatedAt, NOW);
    }

    {
        const fake = new FakeExecutor();
        fake.executeResult = { ...fake.executeResult, executionUnknown: true, error: "venue response was ambiguous" };
        const built = deps(fake, state());
        const result = await built.runner.tick();
        assert.equal(result.status, "manual-review");
        assert.equal(fake.calls.execute, 1);
        const saved = await (built.runner as unknown as { dependencies: { stateStore: { load(): Promise<Quality102CausalV1State> } } }).dependencies.stateStore.load();
        assert.equal(saved.pending?.phase, "manual_review");
    }

    {
        const fake = new FakeExecutor();
        const built = deps(fake, state(), { runtimeCommitSha: "f".repeat(40) });
        await assert.rejects(() => built.runner.tick(), /RUNTIME_SHA_MISMATCH/);
    }

    await verifyIssuedAdditiveEntry();
    console.log("QUALITY102_CAUSAL_V1_RUNNER_SELFTEST_PASS", JSON.stringify({ realOrders: 0, testOrders: 0, syntheticOrders: 0 }));
}

run().catch((error) => { console.error(error); process.exitCode = 1; });
