import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { PenguDualLsV2PortfolioRunner, penguForeignOrderConflictsWithAction } from "../lib/pengu-dual-ls-v2-portfolio-runner";
import { createPenguDualLsV2RunnerState, MemoryPenguDualLsV2RunnerStateStore } from "../lib/pengu-dual-ls-v2-runner-state";
import type { DirectOpenOrder, DirectPosition } from "../lib/direct-trade-executor";

// No exchange client or executor is created. Model only the admission condition.
const otherOrder = [{ symbol: "BTCUSDT" }];
const sameSymbolOrder = [{ symbol: "PENGUUSDT" }];
assert.equal(penguForeignOrderConflictsWithAction([], "PENGUUSDT", false), false);
assert.equal(penguForeignOrderConflictsWithAction(otherOrder, "PENGUUSDT", false), true,
    "Unmanaged cross-sleeve order must block new exposure");
assert.equal(penguForeignOrderConflictsWithAction(otherOrder, "PENGUUSDT", true), false,
    "A foreign BTC order must not suppress existing PENGU reduce-only exit");
assert.equal(penguForeignOrderConflictsWithAction(sameSymbolOrder, "PENGUUSDT", true), true,
    "Unmanaged same-symbol order must still fail closed");
assert.equal(penguForeignOrderConflictsWithAction([{ symbol: "penguusdt" }], "PENGUUSDT", true), true,
    "Same-symbol checking must not depend on symbol casing");

const code = readFileSync(resolve("lib/pengu-dual-ls-v2-portfolio-runner.ts"), "utf8");
assert.match(code, /quality102Ownership\?\.pending && !state\.position/,
    "Q102 pending ownership must block new PENGU entries, not existing position exit evaluation");
assert.match(code, /if \(!state\.position && quality102OpenOrder\)/,
    "Foreign Q102 orders must not prevent existing PENGU exit evaluation");
assert.match(code, /if \(!state\.position && nonQuality102OpenOrders\.length > 0\)/,
    "Global foreign open order hold must affect entries only");
assert.match(code, /if \(state\.position && conflictingSameSymbolOrder\)/,
    "Unknown PENGUUSDT orders must remain a hard conflict");
assert.match(code, /penguForeignOrderConflictsWithAction\(unmanagedOrders, SYMBOL, pending\.reduceOnly\)/,
    "Pre-submit must independently distinguish entry from reduce-only exit");
assert.match(code, /if \(!reduceOnly\) return openOrders\.length > 0/,
    "No global open-order bypass is permitted for entries");
assert.match(code, /const protectionBlocked = await this\.protectOrdinaryPosition\(state\)/,
    "Venue-resident stop protection must remain present before exit evaluation");
assert.match(code, /if \(state\.pending\) return await this\.reconcilePending\(state\)/,
    "Existing submitted orders must still reconcile first");
assert.match(code, /advancePenguShortV20TimedStops\(/,
    "SHORT_V20 timing must remain reachable after foreign entry gating");

async function verifyCrossRunnerStop() {
    const now = Date.UTC(2026, 11, 10);
    const position: DirectPosition = {
        symbol: "AAVEUSDT", positionSide: "BOTH", quantity: -0.4, entryPrice: 95, markPrice: 95,
        unrealizedPnl: 0, pnlPct: 0, notionalUsd: 38, leverage: 5, updatedAt: now,
    };
    const stop: DirectOpenOrder = {
        symbol: position.symbol, clientOrderId: "v12-v4-" + "a".repeat(28), side: "BUY", status: "NEW",
        type: "STOP_MARKET", stopPrice: 97.88, reduceOnly: true, quantity: 0.4, executedQuantity: 0,
    };
    let submitted = 0;
    async function neverSubmit() {
        submitted++;
        throw new Error("No order may be sent from this fixture");
    }
    async function tick(openOrders: DirectOpenOrder[], positions = [position]) {
        const runner = new PenguDualLsV2PortfolioRunner({
            config: {
                mode: "LIVE", enabled: true, liveExecutionEnabled: true, productionConfigLiveEnabled: true,
                maximumGross: 1, longGross: 1, shortGross: 1, cashReservePct: 0.2,
                maxSlippageBps: 20, minimumOrderNotionalUsd: 5, maxTransactionRetries: 1,
                maximumEntryDelayMs: 300_000, portfolioGrossCap: 3, maximumDailyLossPct: 7.5,
            },
            marketData: { load: async () => ({ pengu1h: [], btc1h: [], penguFunding: [] }) },
            executor: {
                getAccountSnapshot: async () => ({ asset: "USDT", availableBalance: 100, walletBalance: 100, updatedAt: now }),
                getPositions: async () => positions,
                getOpenOrders: async () => openOrders,
                getMarketQuote: neverSubmit,
                normalizeMarketQuantity: neverSubmit,
                executeMarket: neverSubmit,
                reconcileOrder: neverSubmit,
            },
            lock: { acquire: async ownerId => ({ ownerId, acquiredAt: now, release: async () => {} }) },
            stateStore: new MemoryPenguDualLsV2RunnerStateStore(createPenguDualLsV2RunnerState("LIVE")),
            now: () => now,
        });
        return runner.tick();
    }

    const baseline = await tick([]);
    assert.equal(baseline.status, "no-change");
    assert.deepEqual(await tick([stop]), baseline, "A uniquely matched V4 resident STOP must allow PENGU to evaluate its signal");
    for (const orders of [
        [{ ...stop, reduceOnly: false }],
        [{ ...stop, side: "SELL" as const }],
        [{ ...stop, quantity: 0.3 }],
        [{ ...stop, clientOrderId: "foreign-order" }],
        [stop, { ...stop, clientOrderId: "v12-v4-" + "b".repeat(28) }],
    ]) {
        const result = await tick(orders);
        assert.equal(result.status, "held");
        assert.match(result.message, /account unmanaged open order/);
    }
    assert.equal((await tick([stop], [])).status, "held", "No matching position means there is no verified resident STOP");
    const sameSymbol = "PENGUUSDT";
    assert.equal((await tick([{ ...stop, symbol: sameSymbol }], [{ ...position, symbol: sameSymbol }])).status, "manual-review");
    assert.equal(submitted, 0);
}

verifyCrossRunnerStop().then(() => {
    console.log("PENGU_REDUCE_ONLY_FOREIGN_ORDER_GATE_SELFTEST_PASS");
    console.log("newOrdersSent=0 cancelsSent=0 positionChangesSent=0");
}).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
