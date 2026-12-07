import assert from "node:assert/strict";
import test from "node:test";
import { createSyntheticV4Run, resolveV4Window, v4JournalAt, parseV4Run, V4_SYMBOLS, type V4Run } from "../lib/bt-verification/v4-workspace";
import { v4ExportFiles, packV4Zip } from "../lib/bt-verification/v4-storage";

const params = { endDate: "2026-09-30", months: 3 as const, seed: 71, scenario: "range" as const, initialJpy: 10_000, feeBps: 10, slippageBps: 2 };
const create = () => createSyntheticV4Run(params, "test-v4");

test("calendar month boundaries clamp short months without cutting a valid day", () => {
  assert.deepEqual(resolveV4Window("2024-05-30", 3), { startAt: Date.parse("2024-02-29T00:00:00Z"), endAt: Date.parse("2024-05-31T00:00:00Z") });
  assert.throws(() => resolveV4Window("2026-02-30", 3));
});

test("14 synthetic markets have independent reproducible OHLC and cover a full three months", () => {
  const run = create();
  assert.equal(run.symbols.length, 14);
  assert.deepEqual(run.symbols, V4_SYMBOLS);
  assert.deepEqual(run, create());
  const points = run.candles.BTCUSDT;
  assert.equal(points.at(-1)?.at, run.endAt);
  assert.equal(points[0].at, run.startAt + 3_600_000);
  assert.notEqual(points[20].close / points[19].close, run.candles.ETHUSDT[20].close / run.candles.ETHUSDT[19].close);
  assert.equal(run.equity[0].value, params.initialJpy);
});

test("six and twelve calendar months generate all hourly candles", () => {
  for (const months of [6, 12] as const) {
    const run = createSyntheticV4Run({ ...params, months }, "long-v4");
    assert.ok(run.symbols.every(pair => run.candles[pair].length === (run.endAt - run.startAt) / 3_600_000));
    assert.equal(run.equity.at(-1)?.at, run.endAt);
  }
});

test("a symbol-filtered journal never reveals future results or counts a rejected entry as a loss", () => {
  const run = create();
  const trade = run.trades.find(r => r.netJpy !== null && r.netJpy < 0);
  assert.ok(trade && trade.exitAt);
  const before = v4JournalAt(run, trade.firedAt, trade.symbol, "all").find(row => row.id === trade.id);
  assert.equal(before?.outcome, "pending");
  assert.equal(before?.exitAt, null);
  assert.equal(before?.netJpy, null);
  assert.equal(v4JournalAt(run, trade.firedAt, trade.symbol, "loss").find(row => row.id === trade.id), undefined);
  const after = v4JournalAt(run, trade.exitAt, trade.symbol, "loss");
  assert.ok(after.every(row => row.symbol === trade.symbol && row.outcome === "loss"));
  assert.ok(after.some(row => row.id === trade.id));
});

test("import refuses inconsistent or private payloads; missing chart stays missing", () => {
  const run = create();
  const { ETHUSDT: _, ...candles } = run.candles;
  const clean = parseV4Run(JSON.parse(JSON.stringify({ ...run, candles })));
  assert.equal(clean.candles.ETHUSDT, undefined);
  assert.throws(() => parseV4Run({ ...run, apiKey: "fixture-secret" }), /余分/);
  const trade = run.trades[0];
  assert.throws(() => parseV4Run({ ...run, trades: [{...trade, symbol:"FAKEUSDT" }] }));
});

test("export maps both runs to stable IDs and a real ZIP central directory", () => {
  const a = create(), b: V4Run = {...a, id: "second-v4"};
  const files = v4ExportFiles("V4 比較", [a, b]);
  assert.deepEqual(Object.keys(files), ["manifest.json", "summary.csv", "trades.csv", "runs/test-v4/run.json", "runs/second-v4/run.json"]);
  assert.equal(JSON.parse(files["manifest.json"]).runs.length, 2);
  assert.throws(() => v4ExportFiles("V4 比較", [a, a]));
  const zip = packV4Zip(files);
  const view = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
  assert.equal(view.getUint32(0, true), 0x04034b50);
  assert.equal(view.getUint32(zip.length - 22, true), 0x06054b50);
  assert.equal(view.getUint16(zip.length - 12, true), 5);
});
