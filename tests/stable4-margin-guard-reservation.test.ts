import { strict as assert } from "node:assert";
import { test } from "node:test";

import { QUALITY102_CAUSAL_V1 } from "../config/disdexQuality102CausalV1Runtime";
import { FreshMarginGuardPreOrderRejection } from "../lib/direct-trade-executor";
import { Quality102CausalV1Runner } from "../lib/disdex-quality102-causal-v1-runner";
import { MemoryQuality102CausalV1StateStore, type Quality102CausalV1State } from "../lib/disdex-quality102-causal-v1-state";

for (const failure of ["local-rejection", "unknown-after-send"] as const) {
    test(`Q102 ${failure} preserves exact reservation and venue ID semantics across restart`, async () => {
        const clientOrderId = "q102v1-margin-guard-test";
        const reservationId = "q102-test-reservation";
        const state: Quality102CausalV1State = {
            version: 1, strategyId: "QUALITY102_CAUSAL_V1", mode: "LIVE",
            runtimeCommitSha: "a".repeat(40), updatedAt: 1000, failures: [],
            pending: {
                idempotencyKey: "margin-guard-test", clientOrderId, phase: "planned",
                symbol: "AVAXUSDT", side: "BUY", quantity: 2, reduceOnly: false,
                referenceTs: 1000, createdAt: 1000, updatedAt: 1000, targetGross: 1,
            },
        };
        const store = new MemoryQuality102CausalV1StateStore(state);
        const readIds: string[] = [];
        const released: string[] = [];
        let sends = 0;
        let venueStatus = "UNKNOWN";
        const dependencies = {
            config: {
                symbols: ["AVAXUSDT"], mode: "LIVE", maximumPositions: 1,
                maximumGross: QUALITY102_CAUSAL_V1.maximumGross,
                cryptoGrossCap: QUALITY102_CAUSAL_V1.cryptoGrossCap,
                totalGrossCap: QUALITY102_CAUSAL_V1.totalGrossCap,
            },
            now: () => 3000, stateStore: store,
            logger: { info: () => {}, error: () => {}, warn: () => {} },
            executor: {
                normalizeMarketQuantity: async () => ({ quantity: 2, notional: 20 }),
                executeMarket: async () => {
                    if (failure === "local-rejection") throw new FreshMarginGuardPreOrderRejection(new Error("Guard read failed"));
                    sends++;
                    throw new Error("venue response lost");
                },
                reconcileOrder: async (_symbol: string, id: string) => {
                    readIds.push(id);
                    return { symbol: "AVAXUSDT", clientOrderId, side: "BUY", status: venueStatus,
                        executionUnknown: venueStatus === "UNKNOWN", executedQuantity: 0, reconciled: true };
                },
            },
        };
        const lock = {
            reserve: async () => ({ reservationId }),
            releaseReservation: async (id: string) => { released.push(id); },
        };
        const runner = new Quality102CausalV1Runner(dependencies as never) as any;
        runner.validatePendingExecutionWindow = async () => ({ expectedPrice: 10, equity: 100 });
        const decision = await runner.executePending(await store.load(), lock);
        if (failure === "local-rejection") {
            assert.equal(decision.message, "Q102_PREORDER_MARGIN_GUARD_BLOCKED");
            assert.equal(decision.ordersSent, 0);
            assert.equal((await store.load()).pending, undefined);
            assert.equal(sends, 0);
            assert.deepEqual(released, [reservationId]);
            assert.deepEqual(readIds, []);
            return;
        }
        const restarted = new Quality102CausalV1Runner(dependencies as never) as any;
        assert.equal((await store.load()).pending?.reservationId, reservationId);
        assert.deepEqual(released, []);
        await restarted.reconcilePending(await store.load(), lock);
        assert.equal((await store.load()).pending?.phase, "submitted");
        assert.deepEqual(released, []);
        venueStatus = "EXPIRED";
        await restarted.reconcilePending(await store.load(), lock);
        assert.deepEqual(readIds, [clientOrderId, clientOrderId]);
        assert.deepEqual(released, [reservationId]);
        assert.equal((await store.load()).pending, undefined);
        assert.equal(sends, 1);
    });
}
