import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(fileURLToPath(new URL(".", import.meta.url)), "..");
const clientPath = join(root, "lib", "aster-v3-client.ts");
const syncPath = join(root, "lib", "disdex-aster-trade-history-sync.ts");

test("Aster client exposes signed read-only userTrades", () => {
  const source = readFileSync(clientPath, "utf8");
  assert.match(source, /getUserTrades\(/);
  assert.match(source, /\/fapi\/v3\/userTrades/);
});

test("history sync preserves the last good snapshot on partial failure", async () => {
  assert.equal(existsSync(syncPath), true, "history sync module must exist");
  const mod = await import(pathToFileURL(syncPath).href);
  const dir = mkdtempSync(join(tmpdir(), "disdex-history-sync-"));
  const targetPath = join(dir, "snapshot.json");
  const statusPath = join(dir, "status.json");
  const lastGood = JSON.stringify({
    schemaVersion: 2, generatedAt: new Date(1000).toISOString(),
    source: "aster-official-userTrades", venue: "AsterDEX", readOnly: true, tradingMutation: 0,
    symbols: ["BTCUSDT"], entries: [],
  });
  writeFileSync(targetPath, lastGood, "utf8");
  const client = {
    async getUserTrades(symbol: string) {
      if (symbol === "FAILUSDT") throw new Error("PARTIAL_HISTORY_FAILURE");
      return [{ symbol, id: 1, orderId: 10, side: "BUY", positionSide: "BOTH", price: "100", qty: "1", quoteQty: "100", realizedPnl: "0", commission: "0.1", commissionAsset: "USDT", time: 1000 }];
    },
  };
  try {
    await assert.rejects(
      () => mod.syncAsterTradeHistorySnapshot({ client, symbols: ["BTCUSDT", "FAILUSDT"], targetPath, statusPath, now: () => 2000 }),
      /PARTIAL_HISTORY_FAILURE/,
    );
    assert.equal(readFileSync(targetPath, "utf8"), lastGood);
    const status = JSON.parse(readFileSync(statusPath, "utf8"));
    assert.equal(status.status, "preserved");
    assert.equal(status.readOnly, true);
    assert.equal(status.tradingMutation, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("managed history symbols cover all live sleeves", async () => {
  assert.equal(existsSync(syncPath), true, "history sync module must exist");
  const mod = await import(pathToFileURL(syncPath).href);
  const symbols: string[] = mod.managedAsterHistorySymbols({ QUALITY102_CAUSAL_V1_SYMBOLS: "SUIUSDT,OPUSDT" });
  for (const symbol of ["BTCUSDT", "PENGUUSDT", "AAVEUSDT", "SUIUSDT", "METAUSDT", "HYPEUSDT", "TAOUSDT", "TIAUSDT", "JUPUSDT", "DOTUSDT", "RENDERUSDT"]) assert.ok(symbols.includes(symbol), symbol);
});

test("history sync atomically publishes a complete read-only snapshot", async () => {
  assert.equal(existsSync(syncPath), true, "history sync module must exist");
  const mod = await import(pathToFileURL(syncPath).href);
  const dir = mkdtempSync(join(tmpdir(), "disdex-history-sync-ok-"));
  const targetPath = join(dir, "snapshot.json");
  const statusPath = join(dir, "status.json");
  const client = {
    async getUserTrades(symbol: string) {
      return [{ symbol, id: symbol === "BTCUSDT" ? 2 : 1, orderId: 10, side: "BUY", positionSide: "BOTH", price: "100", qty: "1", quoteQty: "100", realizedPnl: "0", commission: "0.1", commissionAsset: "USDT", time: symbol === "BTCUSDT" ? 2000 : 1000 }];
    },
  };
  try {
    const result = await mod.syncAsterTradeHistorySnapshot({ client, symbols: ["BTCUSDT", "ETHUSDT"], targetPath, statusPath, now: () => 3000 });
    const snapshot = JSON.parse(readFileSync(targetPath, "utf8"));
    const status = JSON.parse(readFileSync(statusPath, "utf8"));
    assert.equal(snapshot.schemaVersion, 2);
    assert.equal(snapshot.source, "aster-official-userTrades");
    assert.equal(snapshot.readOnly, true);
    assert.equal(snapshot.tradingMutation, 0);
    assert.deepEqual(snapshot.entries.map((row: { symbol: string }) => row.symbol), ["BTCUSDT", "ETHUSDT"]);
    assert.equal(status.status, "ok");
    assert.equal(result.ordersSent, 0);
    assert.equal(result.cancelsSent, 0);
    assert.equal(result.positionChangesSent, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

function rawFill(id = 1, symbol = "BTCUSDT") {
  return { symbol, id, orderId: 10, side: "BUY" as const, positionSide: "LONG" as const,
    price: "100", qty: "1", quoteQty: "100", realizedPnl: "0", commission: "0.1",
    commissionAsset: "USDT", time: 1000 };
}

test("backfill requests inclusive seven-day slices and splits capped responses", async () => {
  const mod = await import(pathToFileURL(syncPath).href);
  const startTime = Date.parse("2026-04-05T00:00:00Z");
  const week = 7 * 24 * 60 * 60 * 1000;
  const ranges: Array<[number, number]> = [];
  const entries = await mod.fetchAsterHistoryWindow({
    async getUserTrades(symbol: string, input?: { startTime?: number; endTime?: number }) {
      const start = input?.startTime ?? 0, end = input?.endTime ?? 0;
      ranges.push([start, end]);
      const count = end - start + 1 === week ? 1000 : 1;
      return Array.from({ length: count }, (_, i) => ({ ...rawFill(start + i, symbol), time: start }));
    },
  }, "BTCUSDT", startTime, startTime + week);
  assert.deepEqual(ranges, [
    [startTime, startTime + week - 1],
    [startTime, startTime + week / 2 - 1],
    [startTime + week / 2, startTime + week - 1],
    [startTime + week, startTime + week],
  ]);
  assert.equal(entries.length, 3);
});

test("backfill refuses out-of-window fills", async () => {
  const mod = await import(pathToFileURL(syncPath).href);
  await assert.rejects(() => mod.fetchAsterHistoryWindow({
    async getUserTrades() { return [rawFill()]; },
  }, "BTCUSDT", 2000, 3000), /ASTER_HISTORY_FILL_OUTSIDE_WINDOW/);
});

test("backfill reuses the same query after a shared budget lock deferral", async () => {
  const mod = await import(pathToFileURL(syncPath).href);
  const attempts: unknown[] = [];
  const fills = await mod.fetchAsterHistoryWindow({
    async getUserTrades(symbol: string, input?: { limit?: number; startTime?: number; endTime?: number }) {
      attempts.push(input);
      if (attempts.length === 1) throw new Error("ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT");
      return [rawFill(1, symbol)];
    },
  }, "BTCUSDT", 1000, 2000);
  assert.deepEqual(attempts, [attempts[1], attempts[1]]);
  assert.equal(fills.length, 1);
});

test("backfill does not retry a permanent venue error", async () => {
  const mod = await import(pathToFileURL(syncPath).href);
  let calls = 0;
  await assert.rejects(() => mod.fetchAsterHistoryWindow({
    async getUserTrades() { calls += 1; throw new Error("PERMISSION_DENIED"); },
  }, "BTCUSDT", 1000, 2000), /PERMISSION_DENIED/);
  assert.equal(calls, 1);
});

async function withSyncFixture(run: (ctx: {
  mod: typeof import("../lib/disdex-aster-trade-history-sync"); targetPath: string; statusPath: string;
}) => Promise<void>) {
  const mod = await import(pathToFileURL(syncPath).href);
  const dir = mkdtempSync(join(tmpdir(), "disdex-history-merge-"));
  try {
    await run({ mod, targetPath: join(dir, "snapshot.json"), statusPath: join(dir, "status.json") });
  } finally { rmSync(dir, { recursive: true, force: true }); }
}

test("successful empty observation retains old official fills and reports incomplete history", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    await mod.syncAsterTradeHistorySnapshot({ client: { getUserTrades: async () => [rawFill()] },
      symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 2000 });
    const oldRows = JSON.parse(readFileSync(targetPath, "utf8")).entries;
    const result = await mod.syncAsterTradeHistorySnapshot({ client: { getUserTrades: async () => [] },
      symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 3000 });
    const saved = JSON.parse(readFileSync(targetPath, "utf8"));
    assert.deepEqual(saved.entries, oldRows);
    assert.equal(saved.generatedAt, new Date(3000).toISOString());
    assert.equal(saved.historyComplete, false);
    assert.equal(result.entryCount, 1);
    assert.equal(JSON.parse(readFileSync(statusPath, "utf8")).observedEntryCount, 0);
  });
});

test("1000-fill recent window is retained without deleting older fills or inflating a repeat", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    await mod.syncAsterTradeHistorySnapshot({ client: { getUserTrades: async () => [rawFill()] },
      symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 2000 });
    const page = Array.from({ length: 1000 }, (_, index) => rawFill(index + 2));
    for (const at of [3000, 4000]) {
      const result = await mod.syncAsterTradeHistorySnapshot({ client: { getUserTrades: async () => page },
        symbols: ["BTCUSDT"], targetPath, statusPath, now: () => at });
      const saved = JSON.parse(readFileSync(targetPath, "utf8"));
      assert.equal(result.entryCount, 1001);
      assert.equal(saved.entries.filter((row: { id: string }) => row.id === "1").length, 1);
      assert.deepEqual(result.cappedSymbols, ["BTCUSDT"]);
      assert.equal(result.historyComplete, false);
    }
  });
});

test("same order partial fills and same IDs on different symbols remain separate", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    const result = await mod.syncAsterTradeHistorySnapshot({
      client: { getUserTrades: async (symbol: string) => [rawFill(1, symbol), rawFill(2, symbol), rawFill(2, symbol)] },
      symbols: ["BTCUSDT", "HYPEUSDT"], targetPath, statusPath, now: () => 2000,
    });
    assert.equal(result.entryCount, 4);
    assert.equal(new Set(JSON.parse(readFileSync(targetPath, "utf8")).entries.map(
      (row: { symbol: string; id: string }) => row.symbol + ":" + row.id)).size, 4);
  });
});

test("conflicting fill evidence preserves the exact prior snapshot", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    await mod.syncAsterTradeHistorySnapshot({ client: { getUserTrades: async () => [rawFill()] },
      symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 2000 });
    const old = readFileSync(targetPath, "utf8");
    await assert.rejects(() => mod.syncAsterTradeHistorySnapshot({
      client: { getUserTrades: async () => [{ ...rawFill(), price: "101" }] },
      symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 3000,
    }), /CONFLICTING_FILL/);
    assert.equal(readFileSync(targetPath, "utf8"), old);
    assert.equal(JSON.parse(readFileSync(statusPath, "utf8")).status, "preserved");
  });
});

test("an invalid or legacy existing file is preserved rather than certified", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    const legacy = '{"schemaVersion":1,"source":"runtime-trade-ledger","entries":[]}';
    writeFileSync(targetPath, legacy);
    let calls = 0;
    await assert.rejects(() => mod.syncAsterTradeHistorySnapshot({
      client: { getUserTrades: async () => { calls += 1; return []; } },
      symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 2000,
    }), /INVALID_SOURCE/);
    assert.equal(calls, 0);
    assert.equal(readFileSync(targetPath, "utf8"), legacy);
  });
});

test("wrong-symbol and future-time responses cannot publish a new snapshot", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    for (const row of [rawFill(1, "HYPEUSDT"), { ...rawFill(), time: 100_000 }]) {
      await assert.rejects(() => mod.syncAsterTradeHistorySnapshot({
        client: { getUserTrades: async () => [row] },
        symbols: ["BTCUSDT"], targetPath, statusPath, now: () => 2000,
      }), /ASTER_HISTORY_/);
      assert.equal(existsSync(targetPath), false);
      assert.equal(JSON.parse(readFileSync(statusPath, "utf8")).status, "preserved");
    }
  });
});


test("successful acquisition uses completion time even when sequential reads exceed one minute", async () => {
  await withSyncFixture(async ({ mod, targetPath, statusPath }) => {
    let clock = 1000;
    await mod.syncAsterTradeHistorySnapshot({
      client: { getUserTrades: async (symbol: string) => {
        clock += 31_000;
        return [{ ...rawFill(1, symbol), time: clock }];
      } },
      symbols: ["BTCUSDT", "HYPEUSDT"], targetPath, statusPath, now: () => clock,
    });
    const saved = JSON.parse(readFileSync(targetPath, "utf8"));
    const status = JSON.parse(readFileSync(statusPath, "utf8"));
    assert.equal(saved.acquisitionStartedAt, new Date(1000).toISOString());
    assert.equal(saved.generatedAt, new Date(63_000).toISOString());
    assert.equal(status.checkedAt, saved.generatedAt);
    assert.equal(status.acquisitionStartedAt, saved.acquisitionStartedAt);
    assert.equal(saved.entries.length, 2);
    assert.equal(Math.max(...saved.entries.map((row: { time: number }) => row.time)), 63_000);
  });
});
