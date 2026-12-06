import assert from "node:assert/strict";
import {replayQaon7FromQuality102History} from "../lib/disdex-q102-qaon7-runtime-path";
import type {Quality102CausalV1History} from "../lib/disdex-quality102-causal-v1-signal";

const H = 3_600_000;
const start = Math.floor(1_700_000_000_000 / (6 * H)) * 6 * H;
const rows = Array.from({length: 225 * 24 + 1}, (_, index) => {
  const ts = start + index * H;
  const close = 100 + index * 0.01 + Math.sin(index / 11) * 0.4;
  return {timestampMs: ts, open: close - 0.1, high: close + 0.25, low: close - 0.25, close, baseVolume: 1000 + (index % 17), quoteVolume: 100_000};
});
const history: Quality102CausalV1History = {
  candlesBySymbol: {
    AVAXUSDT: rows,
    BTCUSDT: rows.map((row, index) => ({...row, close: 20_000 + index * 2, open: 20_000 + index * 2, high: 20_001 + index * 2, low: 19_999 + index * 2})),
  },
  entryOpenBySymbol: {AVAXUSDT: {timestampMs: rows.at(-1)!.timestampMs + H, open: rows.at(-1)!.close + 0.1}},
};

const result = replayQaon7FromQuality102History(history, rows.at(-1)!.timestampMs + H);
assert.equal(result.status, "PREDICTION_READY");
assert.ok(result.prediction, "QAON7 must consume matured labels from the actual history");
assert.ok(result.prediction.trainingCount >= 40);
assert.equal(result.orderAuthority, false);
assert.equal(result.sourceDataCutoffTs, rows.at(-1)!.timestampMs);

const missing = replayQaon7FromQuality102History({candlesBySymbol: {BTCUSDT: rows}}, rows.at(-1)!.timestampMs + H);
assert.equal(missing.status, "MARKET_DATA_UNAVAILABLE");
assert.equal(missing.prediction, null);

const boundary = rows.at(-1)!.timestampMs + H;
assert.equal(result.feature?.entryTs, boundary);
const outsideGrid = replayQaon7FromQuality102History({
  candlesBySymbol: { AVAXUSDT: rows.slice(0, -1), BTCUSDT: history.candlesBySymbol.BTCUSDT.slice(0, -1) },
  entryOpenBySymbol: {AVAXUSDT: {timestampMs: boundary - H, open: 150}},
}, boundary - H);
assert.equal(outsideGrid.prediction, null, "a prior six-hour prediction is not a current signal");
const stale = replayQaon7FromQuality102History(history, boundary + H);
assert.equal(stale.prediction, null, "a previous hour cannot stand in for the current closed hour");
const future = replayQaon7FromQuality102History(history, boundary - H);
assert.equal(future.prediction, null, "bars that have not closed cannot be replayed as known");
const absentOpen = replayQaon7FromQuality102History({candlesBySymbol: history.candlesBySymbol}, boundary);
assert.equal(absentOpen.prediction, null, "the current entry open must come from the venue feed");
console.log(JSON.stringify({ok: true, prediction: result.prediction, sourceDataCutoffTs: result.sourceDataCutoffTs}));
