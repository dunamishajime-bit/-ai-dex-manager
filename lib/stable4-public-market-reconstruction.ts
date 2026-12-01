/** Read-only public market reconstruction used by R21/P91 observation feeds. */
import {buildPenguDualLsV2EvaluationSeries, type PenguDualLsV2History} from "./pengu-dual-ls-v2";
import type {P91Input} from "./stable4-research-decision-observation";
const H = 3_600_000, M = 300_000;
export type Raw = readonly (number | string)[];
type Candle = {openTime: number; closeTime: number; open: number; high: number; low: number; close: number; volume: number};
export function closedRows(raw: readonly Raw[], asof: number, width = H): Candle[] {
  if (!Number.isSafeInteger(asof) || asof <= 0) throw Error("INVALID_ASOF");
  const rows: Candle[] = [], seen = new Set<number>();
  for (const row of raw) {
    if (row.length < 7) throw Error("MISSING_BAR_FIELDS");
    const [timestamp, open, high, low, close, volume, end] = row.slice(0, 7).map(Number);
    if (!Number.isSafeInteger(timestamp) || timestamp % width !== 0 || end !== timestamp + width - 1) throw Error("INVALID_BAR_CLOCK");
    if (timestamp + width > asof) continue;
    if (seen.has(timestamp)) throw Error("DUPLICATE_BAR");
    seen.add(timestamp);
    if (![open, high, low, close, volume].every(Number.isFinite) || !(low > 0 && low <= Math.min(open, close) && Math.max(open, close) <= high) || volume < 0) throw Error("INVALID_BAR");
    rows.push({openTime: timestamp, closeTime: end, open, high, low, close, volume});
  }
  return rows.sort((a, b) => a.openTime - b.openTime);
}
function contiguous(rows: Candle[], asof: number) {
  if (rows.length < 400 || rows.at(-1)?.openTime !== Math.floor(asof / H) * H - H || rows.some((row, i) => i > 0 && row.openTime !== rows[i - 1].openTime + H)) throw Error("H1_MISSING_OR_STALE");
  return rows;
}
export function nativeBinanceTimes(pengu: readonly Raw[], btc: readonly Raw[], asof: number): number[] {
  const p = contiguous(closedRows(pengu, asof), asof), b = contiguous(closedRows(btc, asof), asof);
  if (p.length !== b.length || p.some((row, i) => row.openTime !== b[i].openTime)) throw Error("BINANCE_H1_ALIGNMENT");
  const history: PenguDualLsV2History = {pengu1h: p, btc1h: b, penguFunding: []};
  return buildPenguDualLsV2EvaluationSeries(history, asof).filter(row => row.features && row.shortSignal).map(row => row.features!.referenceTs + H);
}
type Bucket = {start: number; end: number; close: number; printed: number};
const timeframes = [168, 24, 12, 4, 1];
function aggregate(rows: Candle[], hours: number): Bucket[] {
  const width = hours * H, offset = hours === 168 ? 4 * 24 * H : 0, map = new Map<number, Candle[]>();
  for (const row of rows) { const start = Math.floor((row.openTime - offset) / width) * width + offset; const group = map.get(start) ?? []; group.push(row); map.set(start, group); }
  return [...map.entries()].sort((a, b) => a[0] - b[0]).flatMap(([start, group]) => {
    if (group.length !== hours || group[0].openTime !== start || group.at(-1)!.openTime + H !== start + width) return [];
    if (group.some((row, i) => i > 0 && row.openTime !== group[i - 1].openTime + H)) throw Error("BUCKET_GAP");
    return [{start, end: start + width, close: group.at(-1)!.close, printed: group.filter(row => row.volume > 0).length}];
  });
}
function tail(rows: Bucket[], timestamp: number, count: number) { return rows.filter(row => row.end <= timestamp).slice(-count); }
function contiguousBuckets(rows: Bucket[], count: number) { return rows.length === count && rows.every((row, i) => i === 0 || row.start === rows[i - 1].end); }
function trend(rows: Bucket[], timestamp: number) { const tailRows = tail(rows, timestamp, 3); if (!contiguousBuckets(tailRows, 3) || tailRows.some(row => row.printed === 0)) return 0; return tailRows[0].close > tailRows[1].close && tailRows[1].close > tailRows[2].close ? 1 : tailRows[0].close < tailRows[1].close && tailRows[1].close < tailRows[2].close ? -1 : 0; }
function macro(rows: Bucket[], timestamp: number, count: number, threshold: number) {
  const tailRows = tail(rows, timestamp, count + 1); if (!contiguousBuckets(tailRows, count + 1)) return "UNKNOWN";
  const last = tailRows.at(-1)!.close, ret = last / tailRows[0].close - 1, mean = tailRows.slice(1).reduce((sum, row) => sum + row.close, 0) / count;
  return ret >= threshold && last > mean ? "UP" : ret <= -threshold && last < mean ? "DOWN" : "MIXED";
}
export type P91Raw = {asterPengu: readonly Raw[]; asterBtc: readonly Raw[]; binancePengu: readonly Raw[]; binanceBtc: readonly Raw[]; binanceEth: readonly Raw[]; asterM5: readonly Raw[]};
export function reconstructP91Inputs(raw: P91Raw, signalTimes: number[], asof: number): P91Input[] {
  const asterPengu = closedRows(raw.asterPengu, asof), asterBtc = closedRows(raw.asterBtc, asof), binancePengu = closedRows(raw.binancePengu, asof), binanceBtc = closedRows(raw.binanceBtc, asof), binanceEth = closedRows(raw.binanceEth, asof);
  const m5 = closedRows(raw.asterM5, asof, M), byM = new Map(m5.map(row => [row.openTime, row])), byH = new Map(asterPengu.map(row => [row.openTime, row]));
  const cache = (rows: Candle[]) => timeframes.map(hours => aggregate(rows, hours));
  const asterBuckets = cache(asterPengu), binanceBuckets = cache(binancePengu), asterBtcBuckets = cache(asterBtc), binanceBtcBuckets = cache(binanceBtc), binanceEthBuckets = cache(binanceEth);
  return signalTimes.map(signalTs => {
    if (signalTs % H !== 0 || signalTs + M > asof) throw Error("SIGNAL_NOT_M5_OBSERVABLE");
    const previous = byH.get(signalTs - H); if (!previous) throw Error("MISSING_PRIOR_ASTER_H1");
    const bar = byM.get(signalTs);
    const asterPoints = asterBuckets.reduce((sum, rows, i) => sum + trend(rows, signalTs) * [5, 4, 3, 2, 1][i], 0);
    const binancePoints = binanceBuckets.reduce((sum, rows, i) => sum + trend(rows, signalTs) * [3, 2, 2, 1, 1][i], 0);
    const macroBull = macro(asterBtcBuckets[0], signalTs, 4, .03) === "UP" && macro(binanceBtcBuckets[0], signalTs, 4, .03) === "UP" && (macro(binanceEthBuckets[0], signalTs, 4, .03) === "UP" || macro(binanceEthBuckets[1], signalTs, 7, .02) === "UP");
    return {signalTs, asof: signalTs + M, macroBull, asterPoints, binancePoints, priorH1Close: previous.close, bar: bar ? [bar.openTime, bar.open, bar.high, bar.low, bar.close, bar.volume] : null};
  });
}

