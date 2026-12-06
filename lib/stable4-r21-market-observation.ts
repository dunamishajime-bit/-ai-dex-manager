/** Native R21_ONE market observation kernel. Public data only; no authority. */
import type {Candidate} from "./stable4-research-decision-observation";
const H = 3_600_000;
const M = 300_000;
export const R21_SYMBOLS = ["ETH", "BNB", "SOL", "LINK", "AVAX", "DOGE", "INJ", "XRP", "ADA", "LTC", "ATOM", "AAVE", "NEAR"] as const;
export type R21Raw = readonly (number | string)[];
type Bar = number[] | null;
export type R21Series = { startH: number; startM: number; h: Bar[]; m: Bar[]; bin: Bar[] };
const finite = (a: Bar | undefined): a is number[] => Array.isArray(a) && a.length >= 5 && a.slice(0, 5).every(Number.isFinite);
function slice(rows: Bar[], lo: number, hi: number): number[][] | undefined {
  if (lo < 0 || hi > rows.length) return undefined;
  const result = rows.slice(lo, hi);
  return result.every(finite) ? result as number[][] : undefined;
}
function atr(rows: Bar[], index: number) {
  const window = slice(rows, index - 15, index);
  if (!window) return undefined;
  return window.slice(1).reduce((sum, bar, i) => sum + Math.max(bar[1] - bar[2], Math.abs(bar[1] - window[i][3]), Math.abs(bar[2] - window[i][3])), 0) / 14;
}
export function r21Quality(series: R21Series, timestamp: number): boolean {
  const i = (timestamp - series.startH) / H, k = (timestamp - series.startM) / M;
  if (!Number.isInteger(i) || !Number.isInteger(k) || i < 60 || k < 576) return false;
  const hourly = slice(series.h, i - 48, i), minutes = slice(series.m, k - 576, k);
  if (!hourly || !minutes || minutes.filter(bar => bar[4] > 0).length < 432) return false;
  for (let j = 0; j < 6; j++) {
    const a = hourly[42 + j], b = minutes.slice(504 + 12 * j, 516 + 12 * j);
    const aggregate = [b[0][0], Math.max(...b.map(x => x[1])), Math.min(...b.map(x => x[2])), b[11][3]];
    if (aggregate.some((x, n) => x <= 0 || Math.abs(a[n] / x - 1) > .001)) return false;
  }
  return true;
}
export function r21Old24(series: R21Series, btc: R21Series, timestamp: number): boolean {
  const i = (timestamp - series.startH) / H;
  if (series.startH !== btc.startH || !r21Quality(series, timestamp) || i < 73) return false;
  const hourly = slice(series.h, i - 48, i), btcWindow = slice(btc.h, i - 73, i), a = atr(series.h, i);
  if (!hourly || !btcWindow || hourly.filter(x => x[4] > 0).length < 36 || !a || a <= 0) return false;
  const close = hourly[47][3];
  for (const n of [24, 12, 6]) {
    const j = i - (timestamp / H) % n;
    if (!finite(series.h[j - 1]) || !finite(series.h[j - n - 1]) || series.h[j - 1]![3] >= series.h[j - n - 1]![3]) return false;
  }
  if (close / series.h[i - 7]![3] >= btc.h[i - 1]![3] / btc.h[i - 7]![3] || close >= Math.min(...hourly.slice(-13, -1).map(x => x[2])) - .1 * a) return false;
  const b24 = btc.h[i - 1]![3] - btc.h[i - 25]![3], b72 = btc.h[i - 1]![3] - btc.h[i - 73]![3];
  if (b24 > 0 && b72 > 0 || (series.h[i - 4]![3] - close) / a > 2) return false;
  if (b24 < 0 && b72 < 0) {
    const room = slice(series.h, i - 169, i - 1);
    if (!room || (close - Math.min(...room.map(x => x[2]))) / a < .5) return false;
    const btcRoom = slice(btc.h, i - 169, i), flow = slice(series.bin, i - 3, i);
    const volume = flow?.reduce((sum, x) => sum + x[4], 0) ?? 0;
    const sell = !!flow && volume > 0 && flow.every(x => Number.isFinite(x[5])) && 2 * flow.reduce((sum, x) => sum + x[5], 0) / volume - 1 < 0;
    return !!(sell || btcRoom && btcRoom.at(-1)![3] > btcRoom[0][3]);
  }
  return true;
}
function flow(rows: Bar[], index: number) {
  const window = slice(rows, index - 25, index);
  if (!window) return undefined;
  const flowWindow = window.slice(-24);
  const recent = flowWindow.slice(-3), prior = flowWindow.slice(0, -3), volume = recent.reduce((sum, x) => sum + x[4], 0), priorVolume = prior.reduce((sum, x) => sum + x[4], 0);
  if (!flowWindow.every(x => Number.isFinite(x[5]) && x[5] >= 0 && x[5] <= x[4] + 1e-9) || volume <= 0 || priorVolume <= 0) return undefined;
  return { imbalance: 2 * recent.reduce((sum, x) => sum + x[5], 0) / volume - 1, ratio: 7 * volume / priorVolume, ret: window[24][3] / window[21][3] - 1 };
}
export function r21New48Score(series: R21Series, timestamp: number) {
  const i = (timestamp - series.startH) / H;
  if (timestamp % (3 * H) !== 0 || !r21Quality(series, timestamp) || !slice(series.h, i - 73, i)) return undefined;
  const a = flow(series.h, i), b = flow(series.bin, i);
  if (!a || !b || a.imbalance < .15 || a.ratio < 1.5 || a.ret >= 0) return undefined;
  return a.imbalance * Math.min(a.ratio, 10);
}
export function confirmR21New48(series: R21Series, origin: number, timestamp: number) {
  if (![H, 2 * H, 3 * H].includes(timestamp - origin) || !r21Quality(series, timestamp)) return false;
  const a = (origin - series.startM) / M, j = (timestamp - series.startM) / M, x = series.m[a], before = series.m[j - 12], current = series.m[j - 1];
  return finite(x) && finite(before) && finite(current) && current[3] < x[0] && current[3] < before[0];
}
export function observationAt(data: Record<string, R21Series>, timestamp: number): Candidate[] {
  if (!data.BTC || R21_SYMBOLS.some(symbol => !data[symbol])) throw Error("R21_UNIVERSE_INCOMPLETE");
  const result: Candidate[] = [];
  const add = (symbol: string, route: Candidate["route"]) => result.push({ id: [route, symbol, timestamp].join("|"), symbol: symbol + "USDT", route, ts: timestamp, gross: .30, side: "SHORT" });
  for (const symbol of R21_SYMBOLS) if (r21Old24(data[symbol], data.BTC, timestamp)) add(symbol, "R21_OLD24");
  for (const origin of [timestamp - 3 * H, timestamp - 2 * H, timestamp - H]) {
    if (origin % (3 * H)) continue;
    const options = R21_SYMBOLS.flatMap(symbol => { const score = r21New48Score(data[symbol], origin); return score === undefined ? [] : [{ symbol, score }]; }).sort((a, b) => b.score - a.score || (a.symbol < b.symbol ? 1 : -1));
    const selected = options[0];
    if (selected && confirmR21New48(data[selected.symbol], origin, timestamp)
      && ![H, 2 * H].some(delay => origin + delay < timestamp && confirmR21New48(data[selected.symbol], origin, origin + delay))) add(selected.symbol, "R21_NEW48");
  }
  return result;
}
export function normalizeR21Raw(h: readonly R21Raw[], m: readonly R21Raw[], bin: readonly R21Raw[], timestamp: number): R21Series {
  const startH = timestamp - 192 * H, startM = timestamp - 51 * H;
  function pack(rows: readonly R21Raw[], start: number, width: number, count: number, flowRequired: boolean): Bar[] {
    const result: Bar[] = Array(count).fill(null);
    for (const row of rows) {
      const ts = Number(row[0]), index = (ts - start) / width;
      if (!Number.isInteger(index) || index < 0 || index >= count || Number(row[6]) !== ts + width - 1 || result[index] !== null) throw Error("R21_RAW_CLOCK_OR_DUPLICATE");
      const values = row.slice(1, 6).map(Number);
      if (!values.every(Number.isFinite) || !(values[2] > 0 && values[2] <= Math.min(values[0], values[3]) && Math.max(values[0], values[3]) <= values[1]) || values[4] < 0) throw Error("R21_RAW_INVALID");
      if (flowRequired) { const taker = Number(row[9]); if (!Number.isFinite(taker) || taker < 0 || taker > values[4] + 1e-9) throw Error("R21_TAKER_MISSING"); values.push(Math.min(taker, values[4])); }
      result[index] = values;
    }
    if (result.some(x => x === null)) throw Error("R21_RAW_GAP");
    return result;
  }
  return { startH, startM, h: pack(h, startH, H, 192, true), m: pack(m, startM, M, 612, false), bin: pack(bin, startH, H, 192, true) };
}

