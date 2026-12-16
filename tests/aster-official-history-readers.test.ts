import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";
import {
  ASTER_HISTORY_FRESH_MS, ASTER_OFFICIAL_HISTORY_SOURCE, DEFAULT_ASTER_HISTORY_PATH,
  historyTimestampIsFresh, loadOfficialHistorySnapshot, mergeOfficialHistoryFills,
  officialHistoryPath, validateOfficialHistorySnapshot,
} from "../lib/aster-official-history-snapshot";
import { buildAsterTradeHistoryResponse, historyEntriesFromSnapshot, loadAsterTradeHistory } from "../lib/server/aster-trade-history";
import { loadLivePerformanceAnalytics } from "../lib/server/live-performance-analytics";
import { verifiedManualCloses } from "../lib/server/manual-close-history";
import { formatTradeHistoryAttributionLabel } from "../lib/trade-history-attribution";

const NOW = Date.UTC(2026, 11, 7, 3, 0, 0);
function fill(id = "1", overrides: Record<string, unknown> = {}) {
  return { id, orderId: "10", symbol: "BTCUSDT", side: "BUY", positionSide: "LONG",
    price: 100, quantity: 1, quoteQuantity: 100, realizedPnl: 0,
    commission: 0.1, commissionAsset: "USDT", time: NOW - 2000,
    executedAt: new Date(NOW - 2000).toISOString(), ...overrides };
}
function snapshot(entries: unknown[] = [fill()], at = NOW - 1000) {
  return { schemaVersion: 2, source: ASTER_OFFICIAL_HISTORY_SOURCE, venue: "AsterDEX",
    readOnly: true, tradingMutation: 0, generatedAt: new Date(at).toISOString(),
    symbols: ["BTCUSDT", "HYPEUSDT"], entries };
}
async function withFiles(run: (paths: {
  historyPath: string; fillSpoolPath: string; marginGuardPath: string; equityHistoryPath: string;
}) => Promise<void>) {
  const directory = mkdtempSync(join(tmpdir(), "disdex-official-readers-"));
  const paths = { historyPath: join(directory, "official.json"), fillSpoolPath: join(directory, "fills.jsonl"),
    marginGuardPath: join(directory, "guard.json"), equityHistoryPath: join(directory, "equity.json") };
  writeFileSync(paths.fillSpoolPath, "");
  writeFileSync(paths.marginGuardPath, "{}");
  writeFileSync(paths.equityHistoryPath, "[]");
  try { await run(paths); } finally { rmSync(directory, { recursive: true, force: true }); }
}

test("official path is independent of cwd and honors the existing explicit override", () => {
  assert.equal(officialHistoryPath({}), DEFAULT_ASTER_HISTORY_PATH);
  assert.equal(officialHistoryPath({ DISDEX_GIT_HISTORY_SNAPSHOT_PATH: "  /controlled/official.json " }), "/controlled/official.json");
});

test("15-minute freshness boundary is inclusive without promoting failed/future observations", () => {
  assert.equal(historyTimestampIsFresh(new Date(NOW - ASTER_HISTORY_FRESH_MS).toISOString(), NOW), true);
  assert.equal(historyTimestampIsFresh(new Date(NOW - ASTER_HISTORY_FRESH_MS - 1).toISOString(), NOW), false);
  for (const value of [null, false, "", "invalid", NOW + 60_001, NaN, Infinity]) {
    assert.equal(historyTimestampIsFresh(value, NOW), false);
  }
});

test("source schema, mutation flags and unsafe financial identities fail validation", () => {
  const base = snapshot();
  for (const invalid of [
    { ...base, schemaVersion: 1 }, { ...base, source: "runtime-trade-ledger" },
    { ...base, readOnly: false }, { ...base, tradingMutation: 1 },
    { ...base, generatedAt: true }, { ...base, generatedAt: new Date(NOW + 60_001).toISOString() },
    { ...base, entries: [fill("1", { time: true })] },
    { ...base, entries: [fill("1", { price: Infinity })] },
    { ...base, entries: [fill("1", { quantity: false })] },
    { ...base, entries: [fill("1", { id: Number.MAX_SAFE_INTEGER + 1 })] },
    { ...base, entries: [fill("1", { executedAt: new Date(NOW).toISOString() })] },
    { ...base, entries: [fill("1", { symbol: "UNLISTEDUSDT" })] },
  ]) assert.throws(() => validateOfficialHistorySnapshot(invalid, NOW), /ASTER_HISTORY_/);
});

test("duplicate fills are idempotent; conflicting evidence is rejected", () => {
  assert.equal(mergeOfficialHistoryFills([fill()], [fill()]).length, 1);
  assert.equal(mergeOfficialHistoryFills([fill()], [fill("2"), fill("1", { symbol: "HYPEUSDT" })]).length, 3);
  assert.throws(() => mergeOfficialHistoryFills([fill()], [fill("1", { realizedPnl: 1 })]), /CONFLICTING_FILL/);
});

test("reader retains stale rows and the actual data timestamp", async () => {
  await withFiles(async paths => {
    const at = NOW - 2 * ASTER_HISTORY_FRESH_MS;
    const data = snapshot([fill("1", { time: at - 1000, executedAt: new Date(at - 1000).toISOString() })], at);
    writeFileSync(paths.historyPath, JSON.stringify(data));
    const result = await loadOfficialHistorySnapshot({ path: paths.historyPath, now: NOW });
    assert.equal(result.historyFresh, false);
    assert.equal(result.snapshot?.entries.length, 1);
    assert.equal(result.snapshot?.generatedAt, data.generatedAt);
    assert.equal(result.checkedAt, new Date(NOW).toISOString());
    assert.equal(result.historyComplete, false);
  });
});

test("missing, malformed and relative snapshots are unavailable without a fabricated refresh timestamp", async () => {
  await withFiles(async paths => {
    for (const content of [undefined, "not-json", JSON.stringify({ ...snapshot(), source: "runtime-trade-ledger" })]) {
      if (content !== undefined) writeFileSync(paths.historyPath, content);
      const official = await loadAsterTradeHistory({ historyPath: paths.historyPath, now: NOW });
      assert.equal(official.source, "unavailable");
      assert.equal(official.refreshedAt, null);
      assert.equal(official.entries.length, 0);
      assert.equal(buildAsterTradeHistoryResponse(official, null).localTradeCount, null);
    }
    assert.equal((await loadOfficialHistorySnapshot({ path: "data/trade-history-git.json", now: NOW })).snapshot, null);
  });
});

test("trade-history and performance share the official file and make no signed requests", async () => {
  await withFiles(async paths => {
    const saved = snapshot([fill(), fill("2", { orderId: "11", side: "SELL", realizedPnl: 10,
      price: 110, quoteQuantity: 110, time: NOW - 1500, executedAt: new Date(NOW - 1500).toISOString() })]);
    writeFileSync(paths.historyPath, JSON.stringify(saved));
    const fetchBefore = globalThis.fetch;
    let requests = 0;
    globalThis.fetch = async () => { requests += 1; throw new Error("NETWORK_NOT_ALLOWED"); };
    try {
      const [official, performance] = await Promise.all([
        loadAsterTradeHistory({ historyPath: paths.historyPath, now: NOW }),
        loadLivePerformanceAnalytics({ ...paths, now: NOW }),
      ]);
      assert.equal(requests, 0);
      assert.equal(official.entries.length, performance.totals.fillCount);
      assert.equal(official.refreshedAt, performance.generatedAt);
      assert.equal(official.historyFresh, true);
      assert.equal(performance.historyFresh, true);
      assert.equal(performance.totals.realizedPnlUsd, 10);
      assert.ok(official.entries.every(row => row.positionVerified === false));
      assert.equal(official.entries.find(row => row.tradeId === "2")?.tradeStatus, "closed");
    } finally { globalThis.fetch = fetchBefore; }
  });
});

test("valid empty official history is not replaced by 13 legacy rows; aliases preserve the API shape", async () => {
  await withFiles(async paths => {
    writeFileSync(paths.historyPath, JSON.stringify(snapshot([])));
    const result = buildAsterTradeHistoryResponse(await loadAsterTradeHistory({ historyPath: paths.historyPath, now: NOW }), 13);
    assert.equal(result.source, "aster");
    assert.equal(result.historySource, result.source);
    assert.equal(result.officialSource, "aster");
    assert.equal(result.officialTradeCount, 0);
    assert.equal(result.localTradeCount, 13);
    assert.deepEqual(result.entries, []);
    assert.equal(result.historyComplete, false);
    assert.match(result.historyNotice, /過去の全約定が0件/);
  });
});

test("operation analytics can use exactly the observation already validated by its caller", async () => {
  await withFiles(async paths => {
    writeFileSync(paths.historyPath, JSON.stringify(snapshot()));
    const observed = await loadOfficialHistorySnapshot({ path: paths.historyPath, now: NOW });
    writeFileSync(paths.historyPath, "now-invalid");
    const performance = await loadLivePerformanceAnalytics({ ...paths, now: NOW, historyObservation: observed });
    assert.equal(performance.totals.fillCount, 1);
    assert.equal(performance.generatedAt, observed.snapshot?.generatedAt);
    assert.equal(performance.sourceAvailable, true);
  });
});

test("fresh history does not refresh an older balance or margin observation", async () => {
  await withFiles(async paths => {
    writeFileSync(paths.historyPath, JSON.stringify({ ...snapshot(),
      account: { walletBalance: 500, availableBalance: 400, observedAt: new Date(NOW - ASTER_HISTORY_FRESH_MS - 1).toISOString() } }));
    writeFileSync(paths.marginGuardPath, JSON.stringify({
      totalMarginBalanceUsd: 700, availableBalanceUsd: 600, checkedAt: NOW - ASTER_HISTORY_FRESH_MS - 1 }));
    const performance = await loadLivePerformanceAnalytics({ ...paths, now: NOW });
    assert.equal(performance.historyFresh, true);
    assert.equal(performance.totals.fillCount, 1);
    assert.equal(performance.balance.currentAssetUsd, null);
    assert.equal(performance.balance.availableBalanceUsd, null);
    assert.equal(performance.balance.source, "UNAVAILABLE");
  });
});

test("one-way same-direction partial entries retain FIFO direction before a close", () => {
  const saved = validateOfficialHistorySnapshot(snapshot([
    fill("1", { positionSide: "BOTH" }),
    fill("2", { positionSide: "BOTH" }),
    fill("3", { positionSide: "BOTH", side: "SELL", quantity: 2, quoteQuantity: 220,
      price: 110, realizedPnl: 20, time: NOW - 1500, executedAt: new Date(NOW - 1500).toISOString() }),
  ]), NOW);
  const entries = historyEntriesFromSnapshot(saved);
  const close = entries.find(row => row.tradeId === "3")!;
  assert.equal(close.positionSide, "LONG");
  assert.equal(close.tradeStatus, "closed");
  assert.equal(close.entryPriceUsd, 100);
  assert.equal(close.realizedPnlUsd, 20);
  assert.equal(close.positionVerified, false);
});

test("same order ID from a different symbol does not transfer explicit strategy ownership", () => {
  const saved = validateOfficialHistorySnapshot(snapshot(), NOW);
  const entries = historyEntriesFromSnapshot(saved, new Map([["10", {
    symbol: "HYPEUSDT", orderId: "10", strategyId: "HYPE_LONG", reason: "HYPE_LONG",
  }]]));
  assert.notEqual(entries[0].strategyId, "HYPE");
  assert.notEqual(entries[0].attribution?.evidence, "explicit");
});

test("a different AAVE fill at the audited manual close time cannot inherit the manual label", () => {
  const executedAt = new Date(1796857387800).toISOString();
  const value = snapshot([
    fill("110", { orderId: "210", symbol: "AAVEUSDT", side: "SELL", positionSide: "BOTH",
      price: 90.63, quantity: 0.4, quoteQuantity: 36.252, time: 1796846428050 }),
    fill("111", { orderId: "211", symbol: "AAVEUSDT", side: "BUY", positionSide: "BOTH",
      price: 92.43, quantity: 0.4, quoteQuantity: 36.972, realizedPnl: -0.72,
      time: 1796857387800, executedAt }),
  ]) as Parameters<typeof historyEntriesFromSnapshot>[0];
  const close = historyEntriesFromSnapshot(value).find(row => row.executedAt === executedAt);
  assert.equal(close?.tradeStatus, "closed");
  assert.equal(close?.exitCause, "UNKNOWN");
});

test("both history and analytics show every signed manual partial fill once, even without its opening fill", async () => {
  const orderId = "90071992547409931234";
  const fills = [
    fill("1000", { orderId, side: "BUY", positionSide: "BOTH", quantity: 0.25, quoteQuantity: 25, realizedPnl: -0.5, commission: 0.01 }),
    fill("1001", { orderId, side: "BUY", positionSide: "BOTH", quantity: 0.75, quoteQuantity: 75, realizedPnl: 0, commission: 0.03 }),
  ];
  const value = validateOfficialHistorySnapshot(snapshot(fills), NOW);
  const proof = {
    schema: "stable4-dd-owner-manual-close/v1", runner: "V4", symbol: "BTCUSDT", orderId, side: "BUY",
    fills: fills.map(row => ({ fillId: row.id, atMs: row.time, quantity: row.quantity, price: row.price })),
  };
  const manualCloses = verifiedManualCloses(value.entries, { ownerProof: proof });
  const history = historyEntriesFromSnapshot(value, undefined, manualCloses);
  assert.equal(history.length, 2);
  assert.deepEqual(history.map(row => row.orderId), [orderId, orderId]);
  for (const close of history) {
    assert.equal(close.tradeStatus, "closed");
    assert.equal(close.exitCause, "MANUAL");
    assert.equal(close.positionSide, "SHORT");
    assert.equal(close.exitPriceUsd, 100);
    assert.equal(close.entryPriceUsd, undefined);
    assert.equal(formatTradeHistoryAttributionLabel(close), "手動決済");
  }
  await withFiles(async paths => {
    writeFileSync(paths.historyPath, JSON.stringify(value));
    const analytics = await loadLivePerformanceAnalytics({ ...paths, now: NOW, manualCloses });
    assert.equal(analytics.totals.fillCount, 2);
    assert.equal(analytics.totals.exitCount, 2);
    assert.equal(analytics.totals.netPnlUsd, -0.54);
    assert.ok(analytics.trades.every(row =>
      row.exitCause === "MANUAL" && row.eventType === "EXIT_FILL" && row.executionPriceUsd === 100 &&
      row.variant === "手動決済" && row.logic === "V12",
    ));
  });
  assert.equal(verifiedManualCloses(value.entries, { ownerProof: { ...proof, orderId: "90071992547409931235" } }).size, 0);
  assert.equal(verifiedManualCloses(value.entries.slice(0, 1), { ownerProof: proof }).size, 0);
});

test("operator evidence and legacy V4 evidence require exact venue identities", () => {
  const entry = fill("2101", { side: "BUY", positionSide: "BOTH", time: NOW - 3000, executedAt: new Date(NOW - 3000).toISOString() });
  const close = fill("2102", { orderId: "20", side: "SELL", positionSide: "BOTH", realizedPnl: 1 });
  const value = validateOfficialHistorySnapshot(snapshot([entry, close]), NOW);
  const hash = (x: string) => createHash("sha256").update(x).digest("hex");
  const identity = (row: ReturnType<typeof fill>) => ({
    orderSha256: hash(row.orderId), fillSha256: hash(row.id), side: row.side, atMs: row.time,
    quantity: row.quantity, price: row.price,
  });
  const operatorProof = { schema: "stable4-dd-operator-round-trips/v1",
    trades: [{ symbol: "BTCUSDT", opening: identity(entry), closing: identity(close) }] };
  const operatorMatch = verifiedManualCloses(value.entries, { operatorProof });
  assert.deepEqual([...operatorMatch.keys()], ["BTCUSDT:2102"]);
  const v4Journal = { schema: 2, state: {
    legs: { leg: { candidate: { effectiveSide: "LONG" } } },
    journal: [
      { type: "EXIT_REQUEST", id: "leg", eventId: "external-exit-request:BTCUSDT:20" },
      { type: "EXIT_FILL", id: "leg", eventId: "venue-exit:BTCUSDT:2102", actualFillTs: close.time, qty: close.quantity, price: close.price },
    ],
  } };
  assert.equal(verifiedManualCloses(value.entries, { v4Journal }).get("BTCUSDT:2102")?.ownerStrategyId, "V12_V4");
  assert.equal(verifiedManualCloses(value.entries, { v4Journal: {
    ...v4Journal, state: { ...v4Journal.state, journal: v4Journal.state.journal.slice(1) },
  } }).size, 0);
});

test("only the writer's committed, fully filled external reduction becomes a manual close", () => {
  const value = validateOfficialHistorySnapshot(snapshot([fill("3101", { positionSide: "BOTH", side: "SELL" })]), NOW);
  const key = "BTCUSDT|10";
  const prior = NOW - 5000;
  const privateBook = {
    schema: "stable4-live-private-book/v1",
    committedLedger: { liveEvidence: { status: "RECONCILED", externalReconciliationSince: prior } },
    externalReconciliation: { since: prior, settledKeys: [key] },
    externalOrders: { [key]: { symbol: "BTCUSDT", orderId: "10", side: "SELL", reduceOnly: true, executedQty: "1" } },
    fills: { "BTCUSDT:3101": { ...value.entries[0], id: 3101, qty: "1" } },
  };
  assert.deepEqual([...verifiedManualCloses(value.entries, { privateBook }).keys()], ["BTCUSDT:3101"]);
  assert.equal(verifiedManualCloses(value.entries, { privateBook: {
    ...privateBook, externalReconciliation: { since: prior, settledKeys: [] },
  } }).size, 0);
});

test("breakeven exits keep exit count and win-rate without spool attribution", async () => {
  for (const positionSide of ["LONG", "SHORT", "BOTH"]) {
    await withFiles(async paths => {
      const entrySide = positionSide === "SHORT" ? "SELL" : "BUY";
      const exitSide = entrySide === "BUY" ? "SELL" : "BUY";
      const rows = [
        { side: entrySide, price: 100, pnl: 0 },
        { side: exitSide, price: 100, pnl: 0 },
        { side: entrySide, price: 100, pnl: 0 },
        { side: exitSide, price: positionSide === "SHORT" ? 90 : 110, pnl: 10 },
      ].map((row, index) => fill(String(index + 1), {
        orderId: String(8_000_000 + index), positionSide, side: row.side,
        price: row.price, quoteQuantity: row.price, realizedPnl: row.pnl,
        time: NOW - 5000 + index * 1000, executedAt: new Date(NOW - 5000 + index * 1000).toISOString(),
      }));
      writeFileSync(paths.historyPath, JSON.stringify(snapshot(rows)));
      const analytics = await loadLivePerformanceAnalytics({ ...paths, now: NOW });
      assert.equal(analytics.totals.exitCount, 2, positionSide);
      assert.equal(analytics.totals.wins, 1, positionSide);
      assert.equal(analytics.totals.winRatePct, 50, positionSide);
      assert.equal(analytics.trades.find(row => row.id === "2")?.eventType, "EXIT_FILL", positionSide);
      assert.equal(analytics.trades.find(row => row.id === "1")?.eventType, "ENTRY_FILL", positionSide);
      assert.ok(analytics.trades.every(row => row.attributed === false && row.logic === "UNATTRIBUTED"), positionSide);
    });
  }
});

test("non-stable commission is not treated as an equal USD amount", async () => {
  await withFiles(async paths => {
    writeFileSync(paths.historyPath, JSON.stringify(snapshot([
      fill("1", { commissionAsset: "BNB", commission: 0.25 }),
      fill("2", { orderId: "12", commissionAsset: "USDT", commission: 0.1,
        side: "SELL", realizedPnl: 10, price: 110, quoteQuantity: 110,
        time: NOW - 1500, executedAt: new Date(NOW - 1500).toISOString() }),
    ])));
    const analytics = await loadLivePerformanceAnalytics({ ...paths, now: NOW });
    assert.equal(analytics.trades.find(row => row.id === "1")?.commissionUsd, 0);
    assert.equal(analytics.totals.commissionUsd, 0.1);
    assert.equal(analytics.totals.netPnlUsd, 9.9);
    assert.equal(analytics.sourceIncomplete, true);
  });
});
