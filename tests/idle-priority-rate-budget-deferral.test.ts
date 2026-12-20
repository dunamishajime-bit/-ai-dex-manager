import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { IdlePriorityShortRunner, classifyIdleFlatRateBudgetDeferral, classifyIdleProtectedPositionRateBudgetDeferral } from "../lib/idle-priority-short-runner";

const flat = {
  schema: "disdex-idle-priority-state/v2",
  runtimeSha: "a".repeat(40),
  updatedAt: 1,
  positions: [],
  pending: null,
  manualReview: null,
  lastAcceptedBySymbol: {},
  failures: [],
} as any;

test("flat Idle defers exact Aster rate-budget saturation without manual review", () => {
  assert.equal(
    classifyIdleFlatRateBudgetDeferral(flat, new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:5007")),
    "IDLE_RATE_BUDGET_DEFERRED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:5007",
  );
  assert.equal(classifyIdleFlatRateBudgetDeferral(flat, new Error("other")), undefined);
});

test("rate-budget deferral never masks exposure, pending, or an existing manual review", () => {
  const error = new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:5007");
  assert.equal(classifyIdleFlatRateBudgetDeferral({ ...flat, positions: [{ symbol: "DOTUSDT" }] }, error), undefined);
  assert.equal(classifyIdleFlatRateBudgetDeferral({ ...flat, pending: { action: "ENTRY" } }, error), undefined);
  assert.equal(classifyIdleFlatRateBudgetDeferral({ ...flat, manualReview: "operator review" }, error), undefined);
});

test("protected Idle positions remain held, without manual review, during exact Aster rate-budget saturation", () => {
  const protectedPosition = {
    symbol: "DOTUSDT",
    route: "IDLE_DOT_MOMENTUM_SHORT_BTCREL",
    side: "SHORT",
    signalTs: 3_600_000,
    entryTs: 7_200_000,
    exitTs: 93_600_000,
    entryPrice: 100,
    quantity: 1,
    holdHours: 24,
    gross: 1,
    stopPrice: 110,
    takeProfitPrice: 75,
    stopClientOrderId: "stop",
    takeProfitClientOrderId: "tp",
    protectionVerified: true,
  };
  assert.equal(
    classifyIdleProtectedPositionRateBudgetDeferral(
      { ...flat, positions: [protectedPosition] },
      new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:5007"),
    ),
    "IDLE_PROTECTED_POSITION_RATE_BUDGET_DEFERRED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:5007",
  );
  assert.equal(
    classifyIdleProtectedPositionRateBudgetDeferral(
      { ...flat, positions: [{ ...protectedPosition, protectionVerified: false }] },
      new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:5007"),
    ),
    undefined,
  );
});

const NONCE_REVIEW = "IDLE_RUNNER_FAIL_CLOSED:ASTER_NONCE_LOCK_BUSY";

test("flat Idle retries a nonce lock timeout from the signed read without saving manual review", async () => {
  const state = structuredClone(flat);
  const runner = new IdlePriorityShortRunner({
    runtime: { enabled: true, mode: "SHADOW" },
    marketData: { async load() { return {}; } },
    stateStore: { async load() { return state; }, async save() { assert.fail("unexpected state write"); } },
    lock: { async acquire() { return { async release() {} }; } },
    executor: {
      async getAccountSnapshot() { throw new Error("ASTER_NONCE_LOCK_BUSY"); },
      async getPositions() { return []; },
      async getOpenOrders() { return []; },
    },
  } as unknown as ConstructorParameters<typeof IdlePriorityShortRunner>[0]);
  const result = await runner.tick();
  assert.equal(result.status, "held");
  assert.equal(result.message, "IDLE_SIGNED_READ_NONCE_BUSY");
  assert.equal(result.ordersSent, 0);
  assert.equal(state.manualReview, null);
});

test("flat nonce review clears only after signed reads and pending reconciliation, without an order in that tick", async () => {
  const root = await mkdtemp(join(tmpdir(), "idle-nonce-read-recovery-"));
  try {
    const pendingExposurePath = join(root, "pending.json");
    const writePending = (entries: unknown[]) => writeFile(pendingExposurePath, JSON.stringify({
      schema: "disdex-pending-exposure/v1", accountScope: "ASTER_FUTURES", updatedAt: 100, entries,
    }));
    const state = { ...structuredClone(flat), manualReview: NONCE_REVIEW };
    let writes = 0;
    let venueReady = false;
    let unrelatedPosition = false;
    const runner = new IdlePriorityShortRunner({
      runtime: { enabled: true, mode: "SHADOW", pendingExposurePath },
      marketData: { async load() { assert.fail("must complete recovery before loading signals"); } },
      stateStore: { async load() { return state; }, async save(after: typeof state) { writes++; Object.assign(state, after); } },
      lock: { async acquire() { return { async release() {} }; } },
      executor: {
        async getPositions() {
          if (!venueReady) throw new Error("ASTER_NONCE_LOCK_BUSY");
          return unrelatedPosition ? [{ symbol: "INJUSDT", quantity: 3.5 }] : [];
        },
        async getOpenOrders() { return []; },
      },
      now: () => 123,
    } as unknown as ConstructorParameters<typeof IdlePriorityShortRunner>[0]);
    await writePending([]);
    assert.equal((await runner.tick()).status, "held");
    venueReady = true;
    await writePending([{
      reservationId: "idle-test", strategyId: "IDLE_PRIORITY_SHORT", sleeve: "CRYPTO", symbol: "DOTUSDT",
      side: "SHORT", gross: 1, notionalUsd: 100, status: "UNKNOWN", createdAt: 99, updatedAt: 100,
    }]);
    assert.equal((await runner.tick()).status, "held");
    assert.equal(state.manualReview, NONCE_REVIEW);
    assert.equal(writes, 0);
    await writePending([]);
    unrelatedPosition = true;
    const result = await runner.tick();
    assert.equal(result.message, "IDLE_SIGNED_READ_NONCE_RECOVERED");
    assert.equal(result.ordersSent + result.cancelsSent + result.positionChangesSent, 0);
    assert.equal(state.manualReview, null);
    assert.equal(writes, 1);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
