import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { AsterApiError } from "../lib/aster-v3-client";
import { FileAccountOrderLock } from "../lib/disdex-account-order-lock";
import { createQuality102CausalV1State } from "../lib/disdex-quality102-causal-v1-state";
import { buildSharedCryptoDailyRiskState, SHARED_CRYPTO_STRATEGIES, writeSharedCryptoDailyRisk } from "../lib/disdex-shared-crypto-daily-risk";
import { FetBrk48LiveRunner } from "../lib/fet-brk48-live-runner";
import { emptyFetBrk48State, readFetBrk48State, writeFetBrk48State } from "../lib/fet-brk48-state";

const HOUR = 3_600_000;
const RUNTIME_SHA = "a".repeat(40);

test("FET with an independent Q102 pin preserves Q102 exposure and reconciles only its own order ID", async (t) => {
  const root = await mkdtemp(join(tmpdir(), "fet-q102-peer-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const q102Sha = "b".repeat(40);
  const q102Path = join(root, "q102.json");
  const statePath = join(root, "fet.json");
  const now = Date.UTC(2026, 11, 10, 8);
  const q102 = createQuality102CausalV1State("LIVE", q102Sha);
  q102.position = { symbol: "FETUSDT", side: -1, quantity: 886, entryPrice: 0.2, entryTs: now - HOUR };
  const peerLedger = JSON.stringify(q102);
  await writeFile(q102Path, peerLedger);
  const env = {
    QUALITY102_CAUSAL_V1_STATE_PATH: q102Path,
    DISDEX_Q102_RUNTIME_SHA: q102Sha,
  };
  for (const [key, value] of Object.entries(env)) {
    const previous = process.env[key];
    process.env[key] = value;
    t.after(() => {
      if (previous === undefined) delete process.env[key];
      else process.env[key] = previous;
    });
  }
  const q102Stop = {
    symbol: "FETUSDT", clientOrderId: "q102-stop", type: "STOP_MARKET", side: "BUY",
    quantity: 886, reduceOnly: true, status: "NEW",
  };
  let positions = [{ symbol: "FETUSDT", positionSide: "SHORT", quantity: -886 }];
  const reads: string[][] = [];
  const mutation = async () => assert.fail("The peer position and resident STOP must remain unchanged");
  const runner = new FetBrk48LiveRunner({
    client: { getPositions: async () => positions.map(row => ({ positionAmt: row.quantity })),
      getOpenOrders: async () => [q102Stop] } as any,
    executor: {
      getAccountSnapshot: async () => ({ walletBalance: 1000, asset: "USDT", updatedAt: now }),
      getPositions: async () => positions,
      getOpenOrders: async () => [q102Stop],
      reconcileOrder: async (...identity: string[]) => {
        reads.push(identity);
        return { status: "CANCELED", executionUnknown: false, executedQuantity: 0 };
      },
      executeMarket: mutation,
    } as any,
    adapter: { placeStopMarket: mutation, cancel: mutation, flattenReduceOnly: mutation } as any,
    accountLock: new FileAccountOrderLock(join(root, "account.lock"), 120_000),
    statePath, runtimeSha: RUNTIME_SHA, now: () => now,
  });

  assert.deepEqual(await runner.tick(), { status: "held", message: "FET_SYMBOL_CURRENTLY_OWNED_BY_Q102", ordersSent: 0 });
  process.env.DISDEX_Q102_RUNTIME_SHA = RUNTIME_SHA;
  await assert.rejects(runner.tick(), /QUALITY102_OWNERSHIP_RUNTIME_SHA_MISMATCH/);

  const pending = { ...emptyFetBrk48State(RUNTIME_SHA, now), pending: {
    action: "ENTRY" as const, idempotencyKey: "own-entry", clientOrderId: "fet-entry",
    symbol: "FETUSDT" as const, side: "BUY" as const, quantity: 886, referenceTs: now,
    createdAt: now, updatedAt: now, expectedPrice: 0.2, reason: "BRK48",
    targetGross: 1, entryTs: now, exitTs: now + 24 * HOUR, hardStopPct: 0.08,
  } };
  await writeFetBrk48State(statePath, pending);
  await assert.rejects(runner.tick(), /QUALITY102_OWNERSHIP_RUNTIME_SHA_MISMATCH/);
  assert.equal((await readFetBrk48State(statePath)).pending?.clientOrderId, "fet-entry");
  process.env.DISDEX_Q102_RUNTIME_SHA = q102Sha;
  assert.deepEqual(await runner.tick(), { status: "manual-review", message: "FET_PENDING_Q102_OWNERSHIP_COLLISION", ordersSent: 0 });
  assert.equal((await readFetBrk48State(statePath)).pending?.clientOrderId, "fet-entry");
  assert.equal(await readFile(q102Path, "utf8"), peerLedger);

  positions = [];
  delete q102.position;
  await writeFile(q102Path, JSON.stringify(q102));
  await writeFetBrk48State(statePath, pending);
  assert.deepEqual(await runner.tick(), { status: "held", message: "FET_ENTRY_CANCELED_RECONCILED", ordersSent: 0 });
  assert.equal((await readFetBrk48State(statePath)).pending, undefined);
  assert.deepEqual(reads, Array.from({ length: 3 }, () => ["FETUSDT", "fet-entry"]));
});

test("a flat FET tick defers only Aster read timeouts and resumes on the next successful tick", async (t) => {
  const entryTs = Date.UTC(2026, 8, 20, 5);
  const timeoutMessage = "Aster request timeout after 10000ms";
  const readTimeout = new AsterApiError({ message: timeoutMessage, status: 0 });
  const unknownExecution = new AsterApiError({ message: timeoutMessage, status: 0, executionUnknown: true });

  for (const method of ["getPositions", "getOpenOrders", "getKlines"] as const) {
    await t.test(method, async () => {
      const root = await mkdtemp(join(tmpdir(), "fet-read-timeout-"));
      const statePath = join(root, "state.json");
      let failure: AsterApiError | undefined = readTimeout;
      let concurrentFailure: Error | undefined;
      const read = (name: typeof method, result: unknown[]) => async () => {
        if (name === method && failure) throw failure;
        if (name === "getOpenOrders" && concurrentFailure) throw concurrentFailure;
        return result;
      };
      const runner = new FetBrk48LiveRunner({
        client: {
          getPositions: read("getPositions", []),
          getOpenOrders: read("getOpenOrders", []),
          getKlines: read("getKlines", makeKlines(entryTs, false)),
        } as any,
        executor: {} as any,
        adapter: {} as any,
        statePath,
        runtimeSha: RUNTIME_SHA,
        accountLock: { acquire: async () => assert.fail("flat reads must not acquire the account lock") } as any,
        now: () => entryTs + 30_000,
      });

      try {
        assert.deepEqual(await runner.tick(), {
          status: "blocked", message: "FET_FLAT_ASTER_READ_TIMEOUT", ordersSent: 0,
        });
        assert.equal((await readFetBrk48State(statePath, RUNTIME_SHA)).lastEvaluationDecisionTs, undefined);

        failure = unknownExecution;
        await assert.rejects(runner.tick(), (error) => error === unknownExecution);
        if (method === "getPositions") {
          failure = readTimeout;
          concurrentFailure = new AsterApiError({ message: "Invalid credentials", status: 401 });
          await assert.rejects(runner.tick(), (error) => error === concurrentFailure);
          concurrentFailure = undefined;
        }

        failure = undefined;
        assert.deepEqual(await runner.tick(), {
          status: "no-signal", message: "FET_NO_BRK48_SIGNAL", ordersSent: 0,
        });
      } finally {
        await rm(root, { recursive: true, force: true });
      }
    });
  }
});

function makeKlines(entryTs: number, signalEnabled = true) {
  const rows: any[] = [];
  const start = entryTs - 80 * HOUR;
  for (let i = 0; i < 80; i += 1) {
    const openTs = start + i * HOUR;
    const closeTs = openTs + HOUR - 1;
    const isSignal = signalEnabled && openTs === entryTs - HOUR;
    rows.push([
      openTs,
      "100",
      isSignal ? "111" : "105",
      "95",
      isSignal ? "110" : "100",
      isSignal ? "130" : "100",
      closeTs,
    ]);
  }
  return rows;
}

test("FET live runner enters once, protects, survives restart, and exits after 24h", async () => {
  const root = await mkdtemp(join(tmpdir(), "fet-live-runner-"));
  const statePath = join(root, "state.json");
  const riskPath = join(root, "risk.json");
  const lockPath = join(root, "account.lock");
  const killPath = join(root, "kill-switch-missing.json");

  const entryTs = Date.UTC(2026, 8, 20, 5, 0, 0, 0);
  let now = entryTs + 30_000;
  const positions: any[] = [];
  const openOrders: any[] = [];
  const tradeCalls: any[] = [];
  const orderResults = new Map<string, any>();
  let liveMarkPrice = 110;

  const oldKill = process.env.DISDEX_SHARED_KILL_SWITCH_FILE;
  const oldLegacy = process.env.DISDEX_V96_KILL_SWITCH_FILE;
  process.env.DISDEX_SHARED_KILL_SWITCH_FILE = killPath;
  delete process.env.DISDEX_V96_KILL_SWITCH_FILE;

  try {
    await writeSharedCryptoDailyRisk(riskPath, buildSharedCryptoDailyRiskState({
      accountScope: "ASTER_FUTURES",
      utcDay: new Date(now).toISOString().slice(0, 10),
      strategyIds: [...SHARED_CRYPTO_STRATEGIES],
      lossPct: 0,
      maximumLossPct: 7.5,
      tripped: false,
      updatedAt: now,
      realizedPnl: 0,
      unrealizedPnl: 0,
      fees: 0,
      funding: 0,
      netDailyPnl: 0,
      referenceEquity: 100,
      sourceComplete: true,
    }));

    const executor: any = {
      getAccountSnapshot: async () => ({
        walletBalance: 100,
        availableBalance: 100,
        asset: "USDT",
        updatedAt: now,
      }),
      getPositions: async () => positions.map((row) => ({ ...row, updatedAt: now, markPrice: liveMarkPrice })),
      getOpenOrders: async () => openOrders.map((row) => ({ ...row })),
      getMarketQuote: async () => ({
        symbol: "FETUSDT",
        bidPrice: 110,
        askPrice: 111,
        midPrice: 110.5,
        spreadBps: 9,
        bidQuantity: 1000,
        askQuantity: 1000,
        updatedAt: now,
      }),
      normalizeMarketQuantity: async (_symbol: string, quantity: number, price: number) => ({
        quantity,
        quantityText: quantity.toFixed(6),
        notional: quantity * price,
      }),
      executeMarket: async (input: any) => {
        tradeCalls.push({ ...input });
        const result = {
          requestId: input.requestId,
          clientOrderId: input.clientOrderId,
          symbol: input.symbol,
          side: input.side,
          status: "FILLED",
          executedQuantity: input.quantity,
          averagePrice: input.expectedPrice,
          quoteQuantity: input.quantity * input.expectedPrice,
          reduceOnly: Boolean(input.reduceOnly),
          executionUnknown: false,
          updatedAt: now,
        };
        orderResults.set(input.clientOrderId, result);
        if (!input.reduceOnly && input.side === "BUY") {
          positions.splice(0, positions.length, {
            symbol: "FETUSDT",
            quantity: input.quantity,
            entryPrice: input.expectedPrice,
            markPrice: input.expectedPrice,
            notionalUsd: input.quantity * input.expectedPrice,
            unrealizedPnl: 0,
            positionSide: "LONG",
            updatedAt: now,
          });
        } else if (input.reduceOnly && input.side === "SELL") {
          positions.splice(0, positions.length);
        }
        return result;
      },
      reconcileOrder: async (_symbol: string, clientOrderId: string) => orderResults.get(clientOrderId) || {
        symbol: "FETUSDT",
        clientOrderId,
        status: "NEW",
        executedQuantity: 0,
        averagePrice: 0,
        quoteQuantity: 0,
        side: "BUY",
        reduceOnly: false,
        executionUnknown: false,
      },
    };

    const adapter: any = {
      executor,
      normalizeStopPrice: async (_symbol: string, requested: number) => ({ price: requested, text: requested.toFixed(6) }),
      placeStopMarket: async (input: any) => {
        openOrders.push({
          symbol: input.symbol,
          clientOrderId: input.clientOrderId,
          status: "NEW",
          side: input.side,
          type: "STOP_MARKET",
          reduceOnly: true,
          quantity: input.quantity,
          executedQuantity: 0,
          stopPrice: input.stopPrice,
        });
        return { acknowledged: true, orderId: "1" };
      },
      openOrders: async () => openOrders.map((row) => ({ ...row })),
      getOpenOrders: async () => openOrders.map((row) => ({ ...row })),
      queryOrderSameId: async (_symbol: string, clientOrderId: string) => {
        const open = openOrders.find((row) => row.clientOrderId === clientOrderId);
        return open ? { ...open } : orderResults.get(clientOrderId) || null;
      },
      cancel: async (clientOrderId: string) => {
        const index = openOrders.findIndex((row) => row.clientOrderId === clientOrderId);
        if (index >= 0) openOrders.splice(index, 1);
      },
      flattenReduceOnly: async (input: any) => {
        tradeCalls.push({ ...input, reduceOnly: true, failsafe: true });
        positions.splice(0, positions.length);
      },
    };

    let signalEnabled = false;
    const scopedVenueReads: Array<{ kind: string; symbol?: string }> = [];
    const client: any = {
      getPositions: async (symbol?: string) => {
        scopedVenueReads.push({ kind: "positions", symbol });
        return positions
          .filter((row) => !symbol || row.symbol === symbol)
          .map((row) => ({ symbol: row.symbol, positionAmt: String(row.quantity) }));
      },
      getOpenOrders: async (symbol?: string) => {
        scopedVenueReads.push({ kind: "openOrders", symbol });
        return openOrders.filter((row) => !symbol || row.symbol === symbol).map((row) => ({ ...row }));
      },
      getKlines: async () => makeKlines(entryTs, signalEnabled),
    };

    const deps: any = {
      client,
      executor,
      adapter,
      statePath,
      runtimeSha: RUNTIME_SHA,
      accountLock: new FileAccountOrderLock(lockPath, 120_000),
      sharedRiskPath: riskPath,
      maxSlippageBps: 20,
      minimumOrderNotionalUsd: 5,
      now: () => now,
    };

    const blocker = await deps.accountLock.acquire("TEST_BLOCKER", "ASTER_FUTURES");
    assert.ok(blocker, "test must hold the shared account lock");
    const idle = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(idle.status, "no-signal");
    assert.equal(idle.ordersSent, 0);
    assert.equal(tradeCalls.length, 0);
    assert.deepEqual(scopedVenueReads.slice(0, 2), [
      { kind: "positions", symbol: "FETUSDT" },
      { kind: "openOrders", symbol: "FETUSDT" },
    ]);
    await blocker.release();
    const idleState = await readFetBrk48State(statePath, RUNTIME_SHA);
    assert.equal(idleState.runtimeCommitSha, RUNTIME_SHA);
    assert.ok(idleState.updatedAt > 0);

    signalEnabled = true;
    now += 1_000;
    const candidateBlocker = await deps.accountLock.acquire("TEST_CANDIDATE_BLOCKER", "ASTER_FUTURES");
    assert.ok(candidateBlocker, "candidate test must hold the shared account lock");
    const blockedCandidate = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(blockedCandidate.status, "locked");
    assert.equal(blockedCandidate.message, "FET_ACCOUNT_ORDER_LOCK_BUSY");
    assert.equal(blockedCandidate.ordersSent, 0);
    assert.equal(tradeCalls.length, 0);
    await candidateBlocker.release();

    now += 1_000;
    const first = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(first.status, "entered");
    assert.equal(first.ordersSent, 1);
    assert.equal(tradeCalls.length, 1);
    assert.equal(tradeCalls[0].side, "BUY");
    assert.equal(tradeCalls[0].requireVenueMargin5xCross, true);
    assert.equal(openOrders.length, 1);
    assert.equal(openOrders[0].type, "STOP_MARKET");
    assert.equal(openOrders[0].reduceOnly, true);
    assert.ok(openOrders[0].quantity > 0);

    const afterEntry = await readFetBrk48State(statePath, RUNTIME_SHA);
    assert.ok(afterEntry.position);
    assert.equal(afterEntry.position?.quantity, openOrders[0].quantity);
    assert.equal(afterEntry.position?.protectionMode, "INITIAL_HARD_STOP");
    assert.equal(afterEntry.position?.hardStop, 111 * 0.95);
    assert.equal(afterEntry.pending, undefined);

    // A fresh runner instance must reconcile the same state and must not enter twice.
    now += 60_000;
    const restarted = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(restarted.status, "held");
    assert.equal(restarted.message, "FET_POSITION_HELD_PROTECTED");
    assert.equal(tradeCalls.length, 1);
    assert.equal(openOrders.length, 1);

    // Crossing +5% arms the +3.0% profit floor exactly once. The old -5% STOP
    // is canceled, the replacement is read back, and the upgraded protection
    // persists in state for restart recovery.
    liveMarkPrice = 111 * 1.051;
    now += 30_000;
    const armed = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(armed.status, "held");
    assert.equal(armed.message, "FET_PROFIT_FLOOR_ARMED_3P0_AFTER_5P0");
    assert.equal(armed.ordersSent, 1);
    assert.equal(tradeCalls.length, 1);
    assert.equal(openOrders.length, 1);
    assert.equal(openOrders[0].stopPrice, 111 * 1.03);
    const upgradedStopClientOrderId = openOrders[0].clientOrderId;

    const armedState = await readFetBrk48State(statePath, RUNTIME_SHA);
    assert.equal(armedState.position?.protectionMode, "PROFIT_FLOOR_3P0");
    assert.equal(armedState.position?.hardStop, 111 * 1.03);
    assert.equal(armedState.position?.stopClientOrderId, upgradedStopClientOrderId);
    assert.ok((armedState.position?.profitFloorArmedAt || 0) > 0);
    assert.equal(armedState.position?.profitFloorTriggerPrice, 111 * 1.05);

    now += 30_000;
    const armedRestart = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(armedRestart.status, "held");
    assert.equal(armedRestart.message, "FET_POSITION_HELD_PROTECTED");
    assert.equal(armedRestart.ordersSent, 0);
    assert.equal(openOrders.length, 1);
    assert.equal(openOrders[0].clientOrderId, upgradedStopClientOrderId);
    assert.equal(openOrders[0].stopPrice, 111 * 1.03);

    now = entryTs + 24 * HOUR + 1_000;
    await writeSharedCryptoDailyRisk(riskPath, buildSharedCryptoDailyRiskState({
      accountScope: "ASTER_FUTURES",
      utcDay: new Date(now).toISOString().slice(0, 10),
      strategyIds: [...SHARED_CRYPTO_STRATEGIES],
      lossPct: 0,
      maximumLossPct: 7.5,
      tripped: false,
      updatedAt: now,
      realizedPnl: 0,
      unrealizedPnl: 0,
      fees: 0,
      funding: 0,
      netDailyPnl: 0,
      referenceEquity: 100,
      sourceComplete: true,
    }));
    const exited = await new FetBrk48LiveRunner(deps).tick();
    assert.equal(exited.status, "exited");
    assert.equal(tradeCalls.length, 2);
    assert.equal(tradeCalls[1].side, "SELL");
    assert.equal(tradeCalls[1].reduceOnly, true);
    assert.equal(positions.length, 0);
    assert.equal(openOrders.length, 0);

    const finalState = await readFetBrk48State(statePath, RUNTIME_SHA);
    assert.equal(finalState.position, undefined);
    assert.equal(finalState.pending, undefined);
  } finally {
    if (oldKill === undefined) delete process.env.DISDEX_SHARED_KILL_SWITCH_FILE;
    else process.env.DISDEX_SHARED_KILL_SWITCH_FILE = oldKill;
    if (oldLegacy === undefined) delete process.env.DISDEX_V96_KILL_SWITCH_FILE;
    else process.env.DISDEX_V96_KILL_SWITCH_FILE = oldLegacy;
    await rm(root, { recursive: true, force: true });
  }
});
