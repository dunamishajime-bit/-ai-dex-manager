import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtemp, mkdir, readFile, readdir, rm, stat, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";

import {
  assertRecoveryReadOnlyRequest,
  initialRecoveryState,
  persistRecoveryState,
  readBoundedJson,
  readRecoveryInputs,
  readRecoveryState,
  resolvePinnedHypeUnit,
  resolvePinnedV4Sha,
  runRecoveryCycle,
  validateRecoveryConfig,
  type RecoveryConfig,
  type RecoveryDependencies,
  type RecoveryInputs,
  type RecoveryState,
} from "../lib/trade-fill-recovery-worker";
import { processTradeFillNotificationSpool, tradeFillNotificationKey,
  type TradeFillNotificationEvent } from "../lib/trade-fill-notification";
import type { RecoveryOrderCandidate } from "../lib/trade-fill-recovery";

// All venue responses are synthetic. IO is confined to unique temporary
// directories; these tests never construct an Aster client or mail transport.
const HYPE_SHA = "a8808a1f5b9295ca4bbb00d3fb16c4faefe89084";
const V4_SHA = "c23a63e8e89c9869869c42de1df0a90d9261b23b";
const PLAN = "b".repeat(64);
const BASELINE = Date.UTC(2026, 11, 8);
const NOW = BASELINE + 60_000;
const FILL_TIME = BASELINE + 10_000;

function productionConfig(): RecoveryConfig {
  return {
    schema: "disdex-trade-fill-recovery-config/v1",
    baselineAt: BASELINE,
    statePath: "/var/lib/disdex/shared/trade-fill-notifications/recovery-state.json",
    spoolPath: "/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl",
    maxQueriesPerCycle: 4,
    pollIntervalMs: 15_000,
    hype: {
      sourceSha: HYPE_SHA, planSha256: PLAN,
      journalPath: `/var/lib/disdex/hype-h48/live/${HYPE_SHA}/journal.json`,
      stopIntentDirectory: `/var/lib/disdex/hype-h48/stop8/${HYPE_SHA}`,
    },
    v4: { sourceSha: V4_SHA, executionPath: "/var/lib/disdex/v12-v4/orders.json" },
  };
}

function candidate(index = 1, overrides: Partial<RecoveryOrderCandidate> = {}): RecoveryOrderCandidate {
  const legId = `offline-worker-owned-leg-${index}`;
  const clientOrderId = "v12-v4-" + createHash("sha256")
    .update(JSON.stringify([V4_SHA, legId, "STOP", 0])).digest("hex").slice(0, 28);
  return {
    runner: "V4", strategyId: "V12_V4", sourceSha: V4_SHA, identitySourceSha: V4_SHA,
    symbol: "BTCUSDT", clientOrderId, action: "STOP", side: "SELL", reduceOnly: true,
    quantity: 2, notBefore: BASELINE - 3_000, notBeforeClock: "LOCAL", ownerUpdatedAt: BASELINE + 1_000,
    expectedOrderType: "STOP_MARKET", expectedStopPrice: 92,
    venueOrderId: String(9000 + index), legId, sequence: 0, evidence: ["V4_DURABLE_INTENT"],
    ...overrides,
  };
}

function inputs(candidates: RecoveryOrderCandidate[]): RecoveryInputs {
  return { candidates, issues: [], revisions: { HYPE: "1", V4: "1" } };
}

function signedOrder(c: RecoveryOrderCandidate, overrides: Record<string, unknown> = {}) {
  return {
    symbol: c.symbol, clientOrderId: c.clientOrderId, orderId: c.venueOrderId,
    side: c.side, type: c.expectedOrderType, reduceOnly: c.reduceOnly, positionSide: "BOTH",
    status: "FILLED", origQty: "2", executedQty: "2", avgPrice: "100", cumQuote: "200",
    stopPrice: "92", time: BASELINE - 2_000, updateTime: FILL_TIME,
    ...overrides,
  };
}

function executionDocument(candidates = [candidate()]) {
  const legs: Record<string, unknown> = {};
  const intents: Record<string, unknown> = {};
  for (const c of candidates) {
    legs[c.legId!] = {
      id: c.legId,
      candidate: { symbol: c.symbol, effectiveSide: "LONG", route: "OFFLINE_FIXTURE" },
      qty: c.quantity, requestedQty: c.quantity, entryNotional: 200, reservationUsd: 0,
      entryTs: BASELINE - 3_600_000, status: "OPEN", exitRemainingQty: 0,
      realizedUsd: 0, feesUsd: 0, fundingUsd: 0,
    };
    intents[c.clientOrderId] = {
      clientOrderId: c.clientOrderId, legId: c.legId, action: c.action, sequence: c.sequence,
      stage: "ACKNOWLEDGED", createdAt: c.notBefore, updatedAt: BASELINE + 1_000,
      venueOrderId: c.venueOrderId,
      command: { legId: c.legId, action: c.action, sequence: c.sequence, symbol: c.symbol,
        positionSide: "LONG", quantity: c.quantity, price: c.expectedStopPrice ?? 100, signalTs: BASELINE - 3_600_000 },
    };
  }
  return {
    schema: 2, releaseSha: V4_SHA, revision: 1, legacyReleaseShas: [],
    state: {
      initial: { equityUsd: 1000, foreign: [], holdProtected: false }, foreign: [],
      foreignBasisEquityUsd: 1000, equityUsd: 1000, equityPeakUsd: 1000, maxDrawdown: 0,
      prices: { BTCUSDT: 100 }, legs, journal: [], cooldown: {},
    },
    intents, protections: {},
  };
}

async function json(path: string, value: unknown) {
  await mkdir(dirname(path), { recursive: true });
  await writeFile(path, JSON.stringify(value) + "\n", "utf8");
}

type Fixture = { root: string; config: RecoveryConfig; readSpool: () => Promise<TradeFillNotificationEvent[]> };
async function fixture(run: (f: Fixture) => Promise<void>) {
  const root = await mkdtemp(join(tmpdir(), "disdex-fill-recovery-worker-offline-"));
  const config: RecoveryConfig = {
    ...productionConfig(), statePath: join(root, "state.json"), spoolPath: join(root, "inbox.jsonl"),
    hype: { ...productionConfig().hype, journalPath: join(root, "hype", "journal.json"),
      stopIntentDirectory: join(root, "hype", "stops") },
    v4: { sourceSha: V4_SHA, executionPath: join(root, "v4", "orders.json") },
  };
  await json(config.hype.journalPath, {
    schema: "disdex-h48-native-execution-journal/v1", sourceSha: HYPE_SHA, revision: 1,
    mode: "FLAT", pending: null, position: null,
    research: { schema: "disdex-h48-r4-wsig-research-sequence/v1", sourceSha: HYPE_SHA },
  });
  await mkdir(config.hype.stopIntentDirectory, { recursive: true });
  await json(config.v4.executionPath, executionDocument());
  const readSpool = async () => (await readFile(config.spoolPath, "utf8")).trim().split("\n")
    .filter(Boolean).map(line => JSON.parse(line) as TradeFillNotificationEvent);
  try { await run({ root, config, readSpool }); }
  finally { await rm(root, { recursive: true, force: true }); }
}

async function readThenRun(config: RecoveryConfig, dependencies: RecoveryDependencies) {
  // Same order as the CLI: source files and durable state are accepted before
  // any venue dependency is invoked. Do not validate temp paths as production.
  const source = await readRecoveryInputs(config, dependencies.now?.() ?? NOW);
  const state = await readRecoveryState(config);
  return runRecoveryCycle(config, source, state, dependencies);
}

test("valid ownership files produce candidates without any transport", async () => {
  await fixture(async ({ config }) => {
    const source = await readRecoveryInputs(config, NOW);
    assert.deepEqual(source.issues, []);
    assert.deepEqual(source.candidates, [candidate()]);
    assert.deepEqual(source.revisions, { HYPE: "1", V4: "1" });
    assert.deepEqual(await readRecoveryState(config), initialRecoveryState(config));
  });
});

test("a pinned V4 successor follows the current ledger without repeating an already queued fill", async () => {
  await fixture(async ({ config, readSpool }) => {
    const first = await readThenRun(config, { now: () => NOW, getOrder: async () => signedOrder(candidate()) });
    assert.equal(first.queued, 1);
    const currentConfig = { ...config, v4SourceBinding: "ACTIVE_PIN" as const };
    const saved = await readRecoveryState(currentConfig);
    assert.equal(Object.keys(saved.orders).length, 1);
    for (const successor of ["1".repeat(40), "2".repeat(40)]) {
      const journal = { ...executionDocument(), releaseSha: successor, legacyReleaseShas: [V4_SHA] };
      await json(config.v4.executionPath, journal);
      assert.equal((await readRecoveryInputs(config, NOW)).issues[0].reason, "V4_SCOPE_MISMATCH");
      const recovery = await readRecoveryInputs(currentConfig, NOW, async () => successor);
      assert.deepEqual(recovery.issues, []);
      assert.deepEqual(recovery.candidates, [candidate(1, { sourceSha: successor })]);
      const result = await runRecoveryCycle(currentConfig, recovery, saved, {
        now: () => NOW, getOrder: async () => { throw Error("unchanged terminal checkpoint was queried"); },
        persist: async () => { throw Error("unchanged terminal checkpoint was rewritten"); },
      });
      assert.equal(result.queried, 0);
      assert.equal(result.errors, 0);
      assert.equal(result.pendingCandidates, 0);
    }
    assert.equal((await readSpool()).length, 1);
  });
});

test("a new V4 order retains the same checkpoint through later runtime changes", async () => {
  await fixture(async ({ config, readSpool }) => {
    const anchored = { ...config, v4SourceBinding: "ACTIVE_PIN" as const };
    const issuer = "3".repeat(40);
    const first = candidate(2, { sourceSha: issuer, identitySourceSha: issuer });
    first.clientOrderId = "v12-v4-" + createHash("sha256")
      .update(JSON.stringify([issuer, first.legId, first.action, first.sequence])).digest("hex").slice(0, 28);
    const rollingState = initialRecoveryState(anchored);
    await json(config.v4.executionPath, { ...executionDocument([first]), releaseSha: issuer });
    const read = await readRecoveryInputs(anchored, NOW, async () => issuer);
    const result = await runRecoveryCycle(anchored, read, rollingState, {
      now: () => NOW, getOrder: async () => signedOrder(first),
    });
    assert.equal(result.queued, 1);
    const next = "4".repeat(40);
    await json(config.v4.executionPath, { ...executionDocument([first]), releaseSha: next, legacyReleaseShas: [issuer] });
    const later = await readRecoveryInputs(anchored, NOW, async () => next);
    assert.deepEqual(later.candidates, [{ ...first, sourceSha: next }]);
    const noRepeat = await runRecoveryCycle(anchored, later, await readRecoveryState(anchored), {
      now: () => NOW, getOrder: async () => { throw Error("known fill was reread"); },
    });
    assert.equal(noRepeat.queried, 0);
    assert.equal(noRepeat.errors, 0);
    assert.equal((await readSpool()).length, 1);
  });
});

test("a missing or changing installed pin holds only V4 recovery and avoids stale fallback", async () => {
  await fixture(async ({ config }) => {
    const anchored = { ...config, v4SourceBinding: "ACTIVE_PIN" as const };
    const missing = await readRecoveryInputs(anchored, NOW, async () => { throw Error("private failure detail"); });
    assert.deepEqual(missing.issues, [{ runner: "V4", reason: "V4_RUNTIME_SOURCE_UNAVAILABLE" }]);
    assert.equal(missing.revisions.HYPE, "1");
    let reads = 0;
    const moving = await readRecoveryInputs(anchored, NOW, async () => ++reads === 1 ? V4_SHA : "5".repeat(40));
    assert.deepEqual(moving.candidates, []);
    assert.deepEqual(moving.issues, [{ runner: "V4", reason: "V4_RUNTIME_PIN_CHANGED" }]);
    const disagree = await readRecoveryInputs(anchored, NOW, async () => "5".repeat(40));
    assert.deepEqual(disagree.candidates, []);
    assert.deepEqual(disagree.issues, [{ runner: "V4", reason: "V4_SCOPE_MISMATCH", retryable: false }]);
  });
});

test("production pin resolution requires matching owner and one exact active service", () => {
  const unit = `disdex-v12-v4@${V4_SHA}.service`;
  const pin = { sha: V4_SHA, serviceUnit: unit, releaseRoot: `/home/deploy/disdex-trading/releases/${V4_SHA}` };
  const manifest = { schema: "disdex-runner-pin-manifest/v1", target: "professional-dismanager.net",
    runners: { V12_V4: pin } };
  assert.equal(resolvePinnedV4Sha(manifest, [unit]), V4_SHA);
  assert.throws(() => resolvePinnedV4Sha(manifest, []), /PIN_MISMATCH/);
  assert.throws(() => resolvePinnedV4Sha(manifest, [unit, "disdex-v12-v4@duplicate.service"]), /PIN_MISMATCH/);
  assert.throws(() => resolvePinnedV4Sha({ ...manifest, target: "invalid" }, [unit]), /PIN_DOCUMENT/);
  assert.throws(() => resolvePinnedV4Sha({ ...manifest,
    runners: { V12_V4: { ...pin, sha: "6".repeat(40) } } }, [unit]), /PIN_MISMATCH/);
});

test("an HYPE replacement retains the archived ledger and its notification checkpoint", async () => {
  await fixture(async ({ root, config }) => {
    const state = initialRecoveryState(config);
    state.orders["f".repeat(64)] = {
      terminal: true, checkedAt: NOW, nextCheckAt: NOW, fingerprint: "existing", lastQueuedKey: "sent",
    };
    await persistRecoveryState(config.statePath, state);
    const newSource = "e".repeat(40);
    const next = {
      ...config,
      hypeArchive: config.hype,
      hype: {
        sourceSha: newSource, planSha256: PLAN,
        journalPath: join(root, "new-hype", "journal.json"),
        stopIntentDirectory: join(root, "new-hype", "stops"),
      },
    };
    await json(next.hype.journalPath, {
      schema: "disdex-h48-native-execution-journal/v1", sourceSha: newSource, revision: 2,
      mode: "FLAT", pending: null, position: null,
      research: { schema: "disdex-h48-r4-wsig-research-sequence/v1", sourceSha: newSource },
    });
    assert.deepEqual(await readRecoveryState(next), state);
    const sources = await readRecoveryInputs(next, NOW);
    assert.equal(sources.revisions.HYPE, "2");
    assert.equal(sources.revisions.HYPE_ARCHIVE, "1");
    assert.deepEqual(sources.issues, []);
    await writeFile(config.hype.journalPath, "{corrupt", "utf8");
    await assert.rejects(() => readRecoveryInputs(next, NOW), SyntaxError);
  });
});

test("the live HYPE pin follows the new journal while both historical sources and checkpoints survive", async () => {
  await fixture(async ({ root, config }) => {
    const retired = "e".repeat(40), active = "d".repeat(40);
    const source = (sourceSha: string) => ({ sourceSha, planSha256: PLAN,
      journalPath: join(root, sourceSha, "journal.json"), stopIntentDirectory: join(root, sourceSha, "stops") });
    for (const [sha, revision] of [[retired, 2], [active, 3]] as const) {
      await json(source(sha).journalPath, {
        schema: "disdex-h48-native-execution-journal/v1", sourceSha: sha, revision,
        mode: "FLAT", pending: null, position: null,
        research: { schema: "disdex-h48-r4-wsig-research-sequence/v1", sourceSha: sha },
      });
    }
    const next: RecoveryConfig = { ...config, hype: source(active), hypeArchive: config.hype,
      hypePredecessors: [source(retired)], hypeSourceBinding: "ACTIVE_PIN" };
    assert.equal(initialRecoveryState(next).sourceIdentity, initialRecoveryState(config).sourceIdentity);
    const read = await readRecoveryInputs(next, NOW, undefined, async () => source(active));
    assert.equal(read.revisions.HYPE, "3");
    assert.equal(read.revisions.HYPE_ARCHIVE, "1");
    assert.equal(read.revisions.HYPE_ARCHIVE_2, "2");
    assert.equal(read.revisions.HYPE_ARCHIVE_3, undefined);
    assert.deepEqual(read.issues, []);
    let reads = 0;
    const moved = await readRecoveryInputs(next, NOW, undefined,
      async () => source(++reads === 1 ? active : retired));
    assert.equal(moved.revisions.HYPE, "unavailable");
    assert.equal(moved.revisions.HYPE_ARCHIVE_3, undefined);
    assert.equal(moved.revisions.V4, read.revisions.V4);
    assert.deepEqual(moved.issues, [{ runner: "HYPE", reason: "HYPE_RUNTIME_PIN_CHANGED" }]);
  });
});

test("HYPE pin verification rejects a missing or duplicate process and mismatched release", () => {
  const unit = `disdex-hype-long@${HYPE_SHA}.service`;
  const release = `/home/deploy/disdex-trading/releases/${HYPE_SHA}`;
  const pin = { sha: HYPE_SHA, serviceUnit: unit, releaseRoot: release };
  const manifest = { schema: "disdex-runner-pin-manifest/v2", target: "professional-dismanager.net",
    runners: { HYPE_TREND_LONG: pin } };
  assert.deepEqual(resolvePinnedHypeUnit(manifest, [unit]), { sourceSha: HYPE_SHA, unit, release });
  assert.throws(() => resolvePinnedHypeUnit(manifest, []), /HYPE_RUNTIME_PIN_MISMATCH/);
  assert.throws(() => resolvePinnedHypeUnit(manifest, [unit, unit]), /HYPE_RUNTIME_PIN_MISMATCH/);
  assert.throws(() => resolvePinnedHypeUnit({ ...manifest, runners: {
    HYPE_TREND_LONG: { ...pin, releaseRoot: "/wrong" },
  } }, [unit]), /HYPE_RUNTIME_PIN_MISMATCH/);
});

test("the real durable enqueue reaches the temp spool before its queued checkpoint is persisted", async () => {
  await fixture(async ({ config, readSpool }) => {
    const source = await readRecoveryInputs(config, NOW);
    const state = initialRecoveryState(config);
    const timeline: string[] = [];
    await persistRecoveryState(config.statePath, state);
    const result = await runRecoveryCycle(config, source, state, {
      now: () => NOW,
      getOrder: async (symbol, cid) => {
        timeline.push("getOrder");
        assert.equal(symbol, candidate().symbol); assert.equal(cid, candidate().clientOrderId);
        return signedOrder(candidate());
      },
      persist: async checkpoint => {
        timeline.push("persist-after-enqueue");
        const queued = await readSpool();
        assert.equal(queued.length, 1);
        assert.equal(Object.values(checkpoint.orders)[0].lastQueuedKey, tradeFillNotificationKey(queued[0]));
        assert.deepEqual((await readRecoveryState(config)).orders, {});
        await persistRecoveryState(config.statePath, checkpoint);
      },
    });
    assert.equal(result.queried, 1); assert.equal(result.queued, 1); assert.equal(result.errors, 0);
    assert.deepEqual(timeline, ["getOrder", "persist-after-enqueue"]);
    const saved = await readRecoveryState(config);
    assert.equal(Object.values(saved.orders)[0].terminal, true);
    assert.equal(Object.values(saved.orders)[0].status, "FILLED");
    assert.equal(saved.updatedAt, NOW);
    assert.equal((await readdir(dirname(config.statePath))).filter(name => name.startsWith(".fill-recovery-")).length, 0);
    if (process.platform !== "win32") assert.equal((await stat(config.statePath)).mode & 0o777, 0o600);
  });
});

test("enqueue rejection cannot commit lastQueuedKey or terminal and retries after the persisted delay", async () => {
  await fixture(async ({ config, readSpool }) => {
    let clock = NOW;
    let reads = 0;
    const getOrder = async () => { reads++; return signedOrder(candidate()); };
    const first = await readThenRun(config, {
      now: () => clock, getOrder, enqueue: async () => { throw Error("offline queue rejection"); },
    });
    assert.equal(first.queued, 0); assert.equal(first.errors, 1);
    const failed = await readRecoveryState(config);
    const checkpoint = Object.values(failed.orders)[0];
    assert.equal(checkpoint.terminal, false);
    assert.equal(checkpoint.lastQueuedKey, undefined);
    assert.equal(checkpoint.reason, "FILL_QUEUE_FAILED");
    assert.equal(checkpoint.nextCheckAt, NOW + config.pollIntervalMs);
    await assert.rejects(readFile(config.spoolPath), { code: "ENOENT" });
    const early = await readThenRun(config, { now: () => clock, getOrder });
    assert.equal(early.queried, 0); assert.equal(reads, 1);
    clock = checkpoint.nextCheckAt;
    const retried = await readThenRun(config, { now: () => clock, getOrder });
    assert.equal(retried.queried, 1); assert.equal(retried.queued, 1); assert.equal(retried.errors, 0);
    assert.equal((await readSpool()).length, 1);
    assert.equal(Object.values((await readRecoveryState(config)).orders)[0].terminal, true);
  });
});

test("a fresh worker reload skips a terminal same-fingerprint fill without another API call", async () => {
  await fixture(async ({ config, readSpool }) => {
    await readThenRun(config, { now: () => NOW, getOrder: async () => signedOrder(candidate()) });
    const second = await readThenRun(config, {
      now: () => NOW + 600_000, getOrder: async () => assert.fail("terminal replay cannot query again"),
      enqueue: async () => assert.fail("terminal replay cannot enqueue again"),
    });
    assert.equal(second.queried, 0); assert.equal(second.queued, 0); assert.equal(second.pendingCandidates, 0);
    assert.equal((await readSpool()).length, 1);
  });
});

test("polled nonterminal fills dedupe their cumulative facts but enqueue a later completed quantity", async () => {
  await fixture(async ({ config, readSpool }) => {
    let clock = NOW;
    const partial = () => signedOrder(candidate(), { status: "PARTIALLY_FILLED", executedQty: "1", cumQuote: "100" });
    await readThenRun(config, { now: () => clock, getOrder: async () => partial() });
    clock += config.pollIntervalMs;
    const same = await readThenRun(config, { now: () => clock, getOrder: async () => partial() });
    assert.equal(same.queried, 1); assert.equal(same.queued, 0); assert.equal(same.skipped, 1);
    clock += config.pollIntervalMs;
    const full = await readThenRun(config, { now: () => clock, getOrder: async () => signedOrder(candidate()) });
    assert.equal(full.queued, 1);
    assert.deepEqual((await readSpool()).map(e => [e.status, e.executedQuantity]), [["PARTIALLY_FILLED", 1], ["FILLED", 2]]);
  });
});

test("queue-success/state-failure replay is safely deduped by the consumer", async () => {
  await fixture(async ({ root, config, readSpool }) => {
    await persistRecoveryState(config.statePath, initialRecoveryState(config));
    await assert.rejects(readThenRun(config, {
      now: () => NOW, getOrder: async () => signedOrder(candidate()),
      persist: async () => { throw Error("offline state-write rejection"); },
    }), /offline state-write rejection/);
    assert.equal((await readSpool()).length, 1);
    assert.deepEqual((await readRecoveryState(config)).orders, {});
    await readThenRun(config, { now: () => NOW, getOrder: async () => signedOrder(candidate()) });
    const spool = await readSpool();
    assert.equal(spool.length, 2);
    assert.equal(tradeFillNotificationKey(spool[0]), tradeFillNotificationKey(spool[1]));
    const delivered: TradeFillNotificationEvent[] = [];
    const result = await processTradeFillNotificationSpool({
      env: { NODE_ENV: "test" }, spoolPath: config.spoolPath, statePath: join(root, "consumer-state.json"), lockPath: join(root, "consumer.lock"),
      send: async item => { delivered.push(item); },
    });
    assert.equal(result.sent, 1); assert.equal(result.skipped, 1); assert.equal(delivered.length, 1);
  });
});

test("triggered V4 STOPs are recovered and delivered once while a proven unfilled entry is retired", async () => {
  await fixture(async ({ root, config, readSpool }) => {
    const stops = [
      candidate(1, { symbol: "INJUSDT" }),
      candidate(2, { symbol: "NEARUSDT", side: "BUY" }),
    ];
    const entry = candidate(3, {
      symbol: "AAVEUSDT", action: "ENTRY", expectedOrderType: "MARKET",
      reduceOnly: false, expectedStopPrice: undefined, venueOrderId: undefined,
    });
    entry.clientOrderId = "v12-v4-" + createHash("sha256")
      .update(JSON.stringify([V4_SHA, entry.legId, "ENTRY", 0])).digest("hex").slice(0, 28);
    const document = executionDocument([...stops, entry]);
    Object.assign(document.state.legs[stops[1].legId!] as object, {
      candidate: { symbol: "NEARUSDT", effectiveSide: "SHORT", route: "OFFLINE_FIXTURE" },
    });
    Object.assign((document.intents[stops[1].clientOrderId] as { command: object }).command, { positionSide: "SHORT" });
    Object.assign(document.state.legs[entry.legId!] as object, { status: "CANCELLED", qty: 0, entryNotional: 0 });
    Object.assign(document.intents[entry.clientOrderId] as object, { stage: "TERMINAL" });
    const terminal = { type: "ENTRY_TERMINAL", eventId: "offline-terminal", ts: BASELINE + 1_000, id: entry.legId };
    await json(config.v4.executionPath, { ...document, state: { ...document.state, journal: [] } });
    assert.equal((await readRecoveryInputs(config, NOW)).candidates.find(c => c.symbol === "AAVEUSDT")?.cancelledEntryAt, undefined);
    await json(config.v4.executionPath, { ...document, state: { ...document.state, journal: [terminal] } });
    assert.equal((await readRecoveryInputs(config, NOW)).candidates.find(c => c.symbol === "AAVEUSDT")?.cancelledEntryAt, terminal.ts);

    let orderReads = 0;
    let tradeReads = 0;
    const deps: RecoveryDependencies = {
      now: () => NOW,
      getOrder: async (symbol, cid) => {
        orderReads++;
        if (symbol === entry.symbol) {
          assert.equal(cid, entry.clientOrderId);
          throw Object.assign(new Error("offline absent order"), { code: -2013 });
        }
        const stop = stops.find(c => c.symbol === symbol)!;
        assert.equal(cid, stop.clientOrderId);
        return signedOrder(stop, { type: "MARKET", origType: "STOP_MARKET" });
      },
      getUserTrades: async (symbol, window) => {
        tradeReads++;
        const stop = stops.find(c => c.symbol === symbol);
        if (!stop) {
          assert.deepEqual(window, { startTime: entry.notBefore - 2_000, endTime: terminal.ts + 2_000, limit: 100 });
          return [];
        }
        assert.ok(window.startTime <= FILL_TIME && FILL_TIME <= window.endTime);
        return [{ id: 71, orderId: stop.venueOrderId, symbol, side: stop.side,
          positionSide: "BOTH", qty: "2", price: "100", time: FILL_TIME }];
      },
    };
    const first = await readThenRun(config, deps);
    assert.deepEqual([first.queued, first.errors, first.pendingCandidates], [2, 0, 0]);
    const state = await readRecoveryState(config);
    assert.ok(Object.values(state.orders).some(row => row.terminal && row.reason === "SIGNED_CANCELLED_ENTRY_NO_EXECUTION"));
    const next = await readThenRun(config, { ...deps, now: () => NOW + 60_000 });
    assert.deepEqual([next.queued, next.queried, orderReads, tradeReads], [0, 0, 3, 3]);
    const events = await readSpool();
    assert.deepEqual(events.map(e => e.symbol).sort(), ["INJUSDT", "NEARUSDT"]);
    for (const event of events) {
      assert.equal(event.eventType, "EXIT_FILL");
      assert.equal(event.metadata?.verifiedTradeCount, 1);
    }
    const delivered: string[] = [];
    const consumer: Parameters<typeof processTradeFillNotificationSpool>[0] = {
      env: { NODE_ENV: "test" }, spoolPath: config.spoolPath, statePath: join(root, "consumer-state.json"),
      lockPath: join(root, "consumer.lock"), send: async (event: TradeFillNotificationEvent) => { delivered.push(event.symbol); },
    };
    assert.equal((await processTradeFillNotificationSpool(consumer)).sent, 2);
    assert.equal((await processTradeFillNotificationSpool(consumer)).sent, 0);
    assert.deepEqual(delivered.sort(), ["INJUSDT", "NEARUSDT"]);
  });
});

test("triggered STOP evidence fails closed for wrong, duplicate, missing or truncated trade rows", async () => {
  const stop = candidate();
  const fill = { id: 71, orderId: stop.venueOrderId, symbol: stop.symbol, side: stop.side,
    positionSide: "BOTH", qty: "2", price: "100", time: FILL_TIME };
  for (const trades of [[], [{ ...fill, orderId: "9999" }], [{ ...fill, side: "BUY" }],
    [{ ...fill, qty: "1" }, { ...fill, qty: "1" }], Array.from({ length: 100 }, (_, i) => ({ ...fill, id: i + 1 }))]) {
    const config = productionConfig();
    const result = await runRecoveryCycle(config, inputs([stop]), initialRecoveryState(config), {
      now: () => NOW, getOrder: async () => signedOrder(stop, { type: "MARKET", origType: "STOP_MARKET" }),
      getUserTrades: async () => trades, persist: async () => undefined,
      enqueue: async () => assert.fail("unverified STOP must never enqueue"),
    });
    assert.deepEqual([result.errors, result.queued, result.pendingCandidates], [1, 0, 1]);
  }
});

test("non-empty or malformed signed trades cannot retire a missing V4 entry", async () => {
  const entry = candidate(3, {
    symbol: "AAVEUSDT", action: "ENTRY", expectedOrderType: "MARKET", reduceOnly: false,
    venueOrderId: undefined, cancelledEntryAt: BASELINE + 1_000,
  });
  const config = productionConfig();
  for (const trades of [[{ id: 71 }], { error: "unavailable" }]) {
    const result = await runRecoveryCycle(config, inputs([entry]), initialRecoveryState(config), {
      now: () => NOW, getOrder: async () => { throw Object.assign(new Error("offline absent order"), { code: -2013 }); },
      getUserTrades: async () => trades, persist: async () => undefined,
      enqueue: async () => assert.fail("unconfirmed entry must never enqueue"),
    });
    assert.deepEqual([result.queued, result.errors, result.pendingCandidates], [0, 1, 1]);
    assert.deepEqual(result.reasons, ["SIGNED_CANCELLED_ENTRY_WINDOW_UNRESOLVED"]);
  }
});

test("baseline and sourceIdentity mismatches stop before getOrder", async () => {
  for (const change of [
    (s: RecoveryState) => ({ ...s, baselineAt: BASELINE - 1 }),
    (s: RecoveryState) => ({ ...s, sourceIdentity: "0".repeat(64) }),
  ]) {
    await fixture(async ({ config }) => {
      await json(config.statePath, change(initialRecoveryState(config)));
      let calls = 0;
      await assert.rejects(readThenRun(config, { now: () => NOW,
        getOrder: async () => { calls++; throw Error("must not query"); },
      }), /FILL_RECOVERY_STATE_IDENTITY/);
      assert.equal(calls, 0);
    });
  }
  await fixture(async ({ config }) => {
    await persistRecoveryState(config.statePath, initialRecoveryState(config));
    const changed = { ...config, hype: { ...config.hype, planSha256: "c".repeat(64) } };
    await assert.rejects(readRecoveryState(changed), /FILL_RECOVERY_STATE_IDENTITY/);
  });
});

test("the query cap is respected and untouched candidates are visited on the next cycle", async () => {
  await fixture(async ({ config }) => {
    config.maxQueriesPerCycle = 2;
    const candidates = [1, 2, 3, 4, 5].map(index => candidate(index));
    const state = initialRecoveryState(config);
    const lookedUp: string[] = [];
    const getOrder = async (_symbol: string, cid: string) => {
      lookedUp.push(cid);
      const c = candidates.find(item => item.clientOrderId === cid)!;
      return signedOrder(c, { status: "NEW", executedQty: "0", avgPrice: "0", cumQuote: "0" });
    };
    const first = await runRecoveryCycle(config, inputs(candidates), state, { now: () => NOW, getOrder });
    assert.equal(first.queried, 2); assert.equal(lookedUp.length, 2);
    const second = await runRecoveryCycle(config, inputs(candidates), await readRecoveryState(config), { now: () => NOW, getOrder });
    assert.equal(second.queried, 2); assert.equal(new Set(lookedUp).size, 4);
    const third = await runRecoveryCycle(config, inputs(candidates), await readRecoveryState(config), { now: () => NOW, getOrder });
    assert.equal(third.queried, 1); assert.equal(new Set(lookedUp).size, 5);
  });
});

test("a future notBefore candidate neither consumes query budget nor creates a checkpoint", async () => {
  await fixture(async ({ config }) => {
    config.maxQueriesPerCycle = 1;
    const future = candidate(1, { notBefore: NOW + 1, ownerUpdatedAt: NOW + 1 });
    const eligible = candidate(2);
    const calls: string[] = [];
    const state = initialRecoveryState(config);
    const result = await runRecoveryCycle(config, inputs([future, eligible]), state, {
      now: () => NOW, getOrder: async (_symbol, cid) => { calls.push(cid); return signedOrder(eligible); },
      enqueue: async () => undefined,
    });
    assert.deepEqual(calls, [eligible.clientOrderId]);
    assert.equal(result.queried, 1);
    assert.equal(Object.keys(state.orders).length, 1);
    assert.equal(result.pendingCandidates, 1);
  });
});

test("only terminal plus the same fingerprint is permanently skipped; changed ownership evidence is rechecked", async () => {
  await fixture(async ({ config }) => {
    const c = candidate();
    const original = initialRecoveryState(config);
    await runRecoveryCycle(config, inputs([c]), original, {
      now: () => NOW, getOrder: async () => signedOrder(c, { status: "NEW", executedQty: "0", avgPrice: "0", cumQuote: "0" }),
    });
    for (const terminal of [false, true]) {
      for (const changed of [false, true]) {
        const state = structuredClone(original);
        Object.values(state.orders)[0].terminal = terminal;
        Object.values(state.orders)[0].nextCheckAt = NOW + 300_000;
        const next = changed ? { ...c, ownerUpdatedAt: BASELINE + 2_000 } : c;
        let queries = 0;
        const result = await runRecoveryCycle(config, inputs([next]), state, {
          now: () => NOW, getOrder: async () => {
            queries++;
            return signedOrder(next, { status: "NEW", executedQty: "0", avgPrice: "0", cumQuote: "0" });
          },
        });
        assert.equal(queries, changed ? 1 : 0, JSON.stringify({ terminal, changed }));
        assert.equal(result.queried, queries);
      }
    }
    const restored = await readRecoveryState(config);
    const current = Object.values(restored.orders)[0];
    current.terminal = true;
    const changed = { ...c, ownerUpdatedAt: BASELINE + 3_000 };
    let queued = 0;
    const delivered = await runRecoveryCycle(config, inputs([changed]), restored, {
      now: () => NOW, getOrder: async () => signedOrder(changed), enqueue: async () => { queued++; },
    });
    assert.equal(delivered.queried, 1); assert.equal(queued, 1);
    const another = { ...changed, ownerUpdatedAt: BASELINE + 4_000 };
    const replayed = await runRecoveryCycle(config, inputs([another]), await readRecoveryState(config), {
      now: () => NOW, getOrder: async () => signedOrder(another), enqueue: async () => assert.fail("identical fill facts already queued"),
    });
    assert.equal(replayed.queried, 1); assert.equal(replayed.queued, 0); assert.equal(replayed.skipped, 1);
  });
});

test("the cycle stops after the time budget and on a venue rate-limit response", async () => {
  await fixture(async ({ config }) => {
    const candidates = [candidate(1), candidate(2), candidate(3)];
    let clock = NOW;
    const timed = await runRecoveryCycle(config, inputs(candidates), initialRecoveryState(config), {
      now: () => clock,
      getOrder: async (_symbol, cid) => { clock += 35_001; return signedOrder(candidates.find(c => c.clientOrderId === cid)!); },
      enqueue: async () => undefined,
    });
    assert.equal(timed.queried, 1);
    for (const [err, reason, count] of [
      [Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:5042"), "LOCAL_RATE_BUDGET_DEFERRED", 1],
      [Error("ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT"), "LOCAL_RATE_BUDGET_DEFERRED", 1],
      [Error("read unavailable"), "SIGNED_READ_FAILED", 2],
    ] as const) {
      let attempts = 0;
      const saved = initialRecoveryState(config);
      const result = await runRecoveryCycle(config, inputs(candidates.slice(0,2)), saved, {
        now: () => NOW, getOrder: async () => { attempts++; throw err; }, persist: async () => {},
      });
      assert.equal(attempts, count);
      assert.equal(result.errors, count);
      assert.equal(result.queued, 0);
      assert.equal(result.reasons[0], reason);
      assert.ok(Object.values(saved.orders).every(row=>!row.terminal && row.reason === reason));
    }
    const exhausted = await runRecoveryCycle(config, inputs(candidates), initialRecoveryState(config),
      {now:()=>NOW, getOrder:async()=>assert.fail("no time for a request"),persist:async()=>{}}, NOW-25_000);
    assert.equal(exhausted.queried,0);
    assert.ok(exhausted.reasons.includes("CYCLE_BUDGET_EXHAUSTED"));
    const state = initialRecoveryState(config);
    let requests = 0;
    const limited = await runRecoveryCycle(config, inputs(candidates), state, {
      now: () => NOW, getOrder: async () => { requests++; throw Object.assign(Error("offline rate limit"), { status: 429 }); },
      enqueue: async () => assert.fail("rate-limited response is not a fill"),
    });
    assert.deepEqual(limited.reasons, ["VENUE_RATE_LIMIT_DEFERRED"]);
    assert.equal(requests, 1); assert.equal(limited.queried, 1); assert.equal(limited.errors, 1);
    assert.equal(Object.values(state.orders)[0].reason, "VENUE_RATE_LIMIT_DEFERRED");
    assert.equal(Object.values(state.orders)[0].terminal, false);
  });
});

test("the worker uses only the injected getOrder transport capability", async () => {
  await fixture(async ({ config }) => {
    let calls = 0;
    const target: RecoveryDependencies = {
      now: () => NOW,
      getOrder: async (symbol, cid) => {
        calls++; assert.equal(symbol, "BTCUSDT"); assert.equal(cid, candidate().clientOrderId);
        return signedOrder(candidate());
      },
      enqueue: async () => undefined,
    };
    const deps = new Proxy(target, { get(object, key, receiver) {
      assert.ok(["now", "getOrder", "enqueue", "persist"].includes(String(key)), `forbidden capability: ${String(key)}`);
      return Reflect.get(object, key, receiver);
    } });
    await readThenRun(config, deps);
    assert.equal(calls, 1);
  });
});

test("the actual CLI request guard accepts only explicit GET for orders and symbol-scoped bounded trades", () => {
  const allowed = "https://fapi.asterdex.com/fapi/v3/order?symbol=BTCUSDT&origClientOrderId=offline";
  for (const input of [allowed, new URL(allowed), new Request(allowed)]) {
    assert.doesNotThrow(() => assertRecoveryReadOnlyRequest(input, { method: "GET" }));
  }
  for (const method of [undefined, "POST", "DELETE", "PUT", "PATCH", "get", "HEAD"]) {
    assert.throws(() => assertRecoveryReadOnlyRequest(allowed, method ? { method } : undefined), /NON_READONLY_REQUEST_FORBIDDEN/);
  }
  for (const url of [
    "https://fapi.asterdex.com/fapi/v3/openOrders", "https://fapi.asterdex.com/fapi/v3/allOrders",
    "https://fapi.asterdex.com/fapi/v3/userTrades?symbol=BTCUSDT",
    "https://fapi.asterdex.com/fapi/v3/order/", "https://fapi.asterdex.com/fapi/v3/%6frder",
    "http://fapi.asterdex.com/fapi/v3/order", "https://fapi.asterdex-testnet.com/fapi/v3/order",
    "https://fapi.asterdex.com.attacker.invalid/fapi/v3/order", "https://fapi.asterdex.com:444/fapi/v3/order",
    "https://user@fapi.asterdex.com/fapi/v3/order", "https://user:password@fapi.asterdex.com/fapi/v3/order",
  ]) assert.throws(() => assertRecoveryReadOnlyRequest(url, { method: "GET" }), /NON_READONLY_REQUEST_FORBIDDEN/);
  const trades = `https://fapi.asterdex.com/fapi/v3/userTrades?symbol=BTCUSDT&startTime=${BASELINE}&endTime=${NOW}&limit=100`;
  assert.doesNotThrow(() => assertRecoveryReadOnlyRequest(trades, { method: "GET" }));
  assert.throws(() => assertRecoveryReadOnlyRequest(trades, { method: "POST" }), /NON_READONLY_REQUEST_FORBIDDEN/);
  assert.throws(() => assertRecoveryReadOnlyRequest(trades, { method: "GET", body: "offline" }), /NON_READONLY_REQUEST_FORBIDDEN/);
  assert.throws(() => assertRecoveryReadOnlyRequest(trades.replace("limit=100", "limit=1000"),
    { method: "GET" }), /NON_READONLY_REQUEST_FORBIDDEN/);
});

test("production config bounds query count, cadence, baseline, write locations and exact source paths", () => {
  const valid = productionConfig();
  assert.deepEqual(validateRecoveryConfig(valid, NOW), valid);
  for (const [patch, reason] of [
    [{ baselineAt: NOW + 1 }, "CONFIG_BASELINE"], [{ baselineAt: 0 }, "CONFIG_BASELINE"],
    [{ maxQueriesPerCycle: 0 }, "CONFIG_QUERY_LIMIT"], [{ maxQueriesPerCycle: 13 }, "CONFIG_QUERY_LIMIT"],
    [{ pollIntervalMs: 14_999 }, "CONFIG_INTERVAL"], [{ pollIntervalMs: 300_001 }, "CONFIG_INTERVAL"],
    [{ spoolPath: "/var/lib/disdex/shared/other-inbox.jsonl" }, "CONFIG_WRITE_SCOPE"],
    [{ statePath: "/var/lib/disdex/shared/elsewhere.json" }, "CONFIG_WRITE_SCOPE"],
    [{ statePath: "/var/lib/disdex/shared/trade-fill-notifications/../state.json" }, "CONFIG_PATH"],
    [{ hype: { ...valid.hype, journalPath: "/var/lib/disdex/hype-h48/journal.json" } }, "CONFIG_SOURCE_SCOPE"],
    [{ v4: { ...valid.v4, executionPath: "/var/lib/disdex/v12-v4/other.json" } }, "CONFIG_SOURCE_SCOPE"],
  ] as const) assert.throws(() => validateRecoveryConfig({ ...valid, ...patch }, NOW), new RegExp(reason));
});

test("invalid JSON in either ownership input prevents every API call", async () => {
  for (const target of ["hype", "v4"] as const) {
    await fixture(async ({ config }) => {
      await writeFile(target === "hype" ? config.hype.journalPath : config.v4.executionPath, "{invalid-json", "utf8");
      let calls = 0;
      await assert.rejects(readThenRun(config, { now: () => NOW,
        getOrder: async () => { calls++; throw Error("API must not run"); },
      }), SyntaxError);
      assert.equal(calls, 0);
    });
  }
});

test("unsafe STOP filenames and mismatched filename ownership prevent every API call", async () => {
  for (const filename of ["not-an-owned-stop.json", "a".repeat(40) + ".json"]) {
    await fixture(async ({ config }) => {
      await json(join(config.hype.stopIntentDirectory, filename), { positionId: `H48|HYPEUSDT|${BASELINE}` });
      let calls = 0;
      await assert.rejects(readThenRun(config, { now: () => NOW,
        getOrder: async () => { calls++; throw Error("API must not run"); },
      }), /FILL_RECOVERY_STOP_FILENAME/);
      assert.equal(calls, 0);
    });
  }
});

test("bounded JSON rejects oversized files and directories", async () => {
  await fixture(async ({ root, config }) => {
    await assert.rejects(readBoundedJson(config.v4.executionPath, 16), /FILL_RECOVERY_INPUT_FILE/);
    await assert.rejects(readBoundedJson(root), /FILL_RECOVERY_INPUT_FILE/);
  });
});

test("an ownership-file symlink is rejected before getOrder", async t => {
  await fixture(async ({ root, config }) => {
    const target = join(root, "real-journal.json");
    await writeFile(target, await readFile(config.hype.journalPath));
    await rm(config.hype.journalPath);
    try { await symlink(target, config.hype.journalPath, "file"); }
    catch (error) {
      if (process.platform === "win32" && ["EPERM", "EACCES"].includes(String((error as NodeJS.ErrnoException).code))) {
        t.skip("Windows account cannot create file symlinks; Linux CI covers this boundary"); return;
      }
      throw error;
    }
    let calls = 0;
    await assert.rejects(readThenRun(config, { now: () => NOW,
      getOrder: async () => { calls++; throw Error("API must not run"); },
    }), /FILL_RECOVERY_INPUT_FILE/);
    assert.equal(calls, 0);
  });
});

test("malformed checkpoints and a state symlink cannot be accepted or replaced", async t => {
  await fixture(async ({ root, config }) => {
    const bad = initialRecoveryState(config);
    bad.orders["a".repeat(64)] = { checkedAt: NOW, nextCheckAt: NOW, terminal: false } as never;
    await json(config.statePath, bad);
    await assert.rejects(readRecoveryState(config), /FILL_RECOVERY_STATE_CHECKPOINT/);
    const target = join(root, "real-state.json");
    const valid = initialRecoveryState(config);
    await json(target, valid);
    await rm(config.statePath);
    try { await symlink(target, config.statePath, "file"); }
    catch (error) {
      if (process.platform === "win32" && ["EPERM", "EACCES"].includes(String((error as NodeJS.ErrnoException).code))) {
        t.skip("Windows account cannot create file symlinks; Linux CI covers this boundary"); return;
      }
      throw error;
    }
    await assert.rejects(readRecoveryState(config), /FILL_RECOVERY_INPUT_FILE/);
    await assert.rejects(persistRecoveryState(config.statePath, valid), /FILL_RECOVERY_STATE_SYMLINK/);
    assert.deepEqual(JSON.parse(await readFile(target, "utf8")), valid);
  });
});

test("unsubmitted HYPE exits back off to six hours without becoming terminal and journal evidence wakes them immediately", async () => {
  await fixture(async ({ config }) => {
    config.pollIntervalMs = 30_000;
    const entryTs = BASELINE - 48 * 3_600_000;
    const positionId = `H48|HYPEUSDT|${entryTs}`;
    const clientOrderId = "h48x-" + createHash("sha256")
      .update(`${HYPE_SHA}|${positionId}|EXIT`).digest("hex").slice(0, 30);
    const hypeExit: RecoveryOrderCandidate = {
      runner: "HYPE", strategyId: "HYPE_LONG", sourceSha: HYPE_SHA, identitySourceSha: HYPE_SHA,
      symbol: "HYPEUSDT", clientOrderId, action: "EXIT", side: "SELL", reduceOnly: true,
      quantity: 2, notBefore: BASELINE, expectedOrderType: "MARKET", positionId, planSha256: PLAN,
      evidence: ["HYPE_STOP8_INTENT"],
    };
    let clock = NOW;
    let requests = 0;
    const deps: RecoveryDependencies = {
      now: () => clock,
      getOrder: async (symbol, cid) => {
        requests++; assert.equal(symbol, "HYPEUSDT"); assert.equal(cid, clientOrderId);
        throw Object.assign(Error("offline order not yet submitted"), { code: -2013 });
      },
      enqueue: async () => assert.fail("an absent order cannot produce a fill"),
    };
    const delays: number[] = [];
    for (let attempt = 1; attempt <= 12; attempt++) {
      const result = await runRecoveryCycle(config, inputs([hypeExit]), await readRecoveryState(config), deps);
      assert.equal(result.queried, 1); assert.equal(result.queued, 0); assert.equal(result.pendingCandidates, 1);
      const row = Object.values((await readRecoveryState(config)).orders)[0];
      assert.equal(result.deferredNotVisible, 1);
      assert.equal(row.reason, "ORDER_NOT_YET_VISIBLE");
      assert.equal(row.errors, attempt); assert.equal(row.terminal, false); assert.equal(row.lastQueuedKey, undefined);
      const delay = row.nextCheckAt - clock;
      assert.ok(delay > 0 && delay <= 6 * 3_600_000);
      delays.push(delay);
      if (attempt < 12) clock = row.nextCheckAt;
    }
    assert.deepEqual(delays.slice(0, 4), [30_000, 60_000, 120_000, 240_000]);
    for (let index = 1; index < 10; index++) assert.equal(delays[index], delays[index - 1] * 2);
    assert.deepEqual(delays.slice(-2), [6 * 3_600_000, 6 * 3_600_000]);
    const deferredUntil = Object.values((await readRecoveryState(config)).orders)[0].nextCheckAt;
    clock += 1;
    const waiting = await runRecoveryCycle(config, inputs([hypeExit]), await readRecoveryState(config), deps);
    assert.equal(waiting.queried, 0); assert.equal(requests, 12);

    // The new journal evidence changes the fingerprint while the six-hour
    // delay is still outstanding. It must immediately regain the normal cap.
    const journalExit = { ...hypeExit, evidence: ["HYPE_STOP8_INTENT", "HYPE_EXECUTION_JOURNAL"] };
    assert.ok(deferredUntil - clock > 300_000);
    const awakened = await runRecoveryCycle(config, inputs([journalExit]), await readRecoveryState(config), deps);
    assert.equal(awakened.queried, 1); assert.equal(requests, 13); assert.equal(awakened.queued, 0);
    const urgent = Object.values((await readRecoveryState(config)).orders)[0];
    assert.equal(urgent.nextCheckAt - clock, 300_000);
    assert.equal(urgent.terminal, false); assert.equal(urgent.lastQueuedKey, undefined);
    clock = urgent.nextCheckAt;
    await runRecoveryCycle(config, inputs([journalExit]), await readRecoveryState(config), deps);
    const retried = Object.values((await readRecoveryState(config)).orders)[0];
    assert.equal(retried.nextCheckAt - clock, 300_000);
    assert.equal(retried.terminal, false); assert.equal(requests, 14);
    await assert.rejects(readFile(config.spoolPath), { code: "ENOENT" });
  });
});
