// The Rufus sample universe. Imported runs carry their own immutable universe.
export const V4_SYMBOLS = ["BTC", "ETH", "BNB", "SOL", "LINK", "AVAX", "DOGE", "INJ", "XRP", "ADA", "LTC", "ATOM", "AAVE", "NEAR"]
  .map(symbol => symbol + "USDT");
export const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const WARMUP = 60;
const DEMO_VERSION = "v4-ui-synthetic-h1/1";

export type V4Months = 3 | 6 | 12;
export type V4Scenario = "trend" | "down" | "range" | "volatile" | "mixed";
export type V4Params = { endDate: string; months: V4Months; seed: number; scenario: V4Scenario;
  initialJpy: number; feeBps: number; slippageBps: number };
export type V4Candle = { at: number; open: number; high: number; low: number; close: number };
export type V4Trade = {
  id: string; symbol: string; firedAt: number; filledAt: number | null; exitAt: number | null;
  reason: string; exitReason: string | null; side: "LONG" | "SHORT";
  feeJpy: number | null; netJpy: number | null;
};
export const V4_NATIVE_MODEL = "production-v4-rules/1";
export type V4Run = V4Params & {
  engine?: typeof V4_NATIVE_MODEL;
  schema: "disdex-v4-bt-run/v1"; id: string; source: "synthetic" | "historical"; version: string;
  dataRef: string; configDigest: string | null; startAt: number; endAt: number;
  symbols: string[]; candles: Record<string, V4Candle[]>; trades: V4Trade[];
  equity: { at: number; value: number }[];
};
export type V4Filter = "all" | "loss" | "win" | "draw" | "pending";
type Outcome = V4Filter | "skipped";
export const v4Time = (at: number) => new Date(at).toISOString();
export const v4Label = (at: number) => v4Time(at).replace("T", " ").slice(0, 16) + " UTC";

export function resolveV4Window(endDate: string, months: V4Months) {
  const midnight = Date.parse(endDate + "T00:00:00Z");
  if (!Number.isFinite(midnight) || v4Time(midnight).slice(0, 10) !== endDate || ![3, 6, 12].includes(months)) {
    throw new Error("終了日と期間を確認してください。");
  }
  const endAt = midnight + DAY, end = new Date(endAt);
  const first = Date.UTC(end.getUTCFullYear(), end.getUTCMonth() - months, 1);
  const target = new Date(first);
  const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  return { startAt: first + (Math.min(end.getUTCDate(), lastDay) - 1) * DAY, endAt };
}

function randomGenerator(seed: number) {
  let state = seed >>> 0;
  return () => ((state = (Math.imul(state, 1664525) + 1013904223) >>> 0) / 4_294_967_296);
}

export function mixedV4Regimes(startAt: number, endAt: number) {
  const scenarios = ["range", "trend", "down", "volatile"] as const;
  const boundary = (i: number) => startAt + Math.floor((endAt - startAt) / HOUR * i / 4) * HOUR;
  return scenarios.map((scenario, i) => ({ scenario, startAt: boundary(i), endAt: boundary(i + 1) }));
}

export function generateV4MarketHours(params: V4Params, index: number, firstAt: number, lastAt: number,
  period: { startAt: number; endAt: number }) {
  const initial = modelPrices[index];
  const random = randomGenerator(params.seed ^ Math.imul(index + 1, 0x9e3779b9));
  const regimes = params.scenario === "mixed" ? mixedV4Regimes(period.startAt, period.endAt) : [];
  const rows: V4Candle[] = [];
  let close = initial;
  for (let at = firstAt; at <= lastAt; at += HOUR) {
    const scenario = regimes.length ? regimes.find(phase => at < phase.endAt)?.scenario ?? "volatile" : params.scenario;
    const open = close;
    const sigma = scenario === "volatile" ? .022 : .009;
    const drift = scenario === "range" ? -.045 * Math.log(open / initial) : scenario === "trend" ? .0004 : scenario === "down" ? -.0004 : 0;
    close = open * Math.exp(drift + (random() - .5) * sigma);
    rows.push({ at, open, close, high: Math.max(open, close) * (1 + random() * sigma * .5),
      low: Math.min(open, close) * (1 - random() * sigma * .5) });
  }
  return rows;
}
type Position = { fillPrice: number; quantity: number; entrySlot: number; entryFee: number; trade: V4Trade };
const modelPrices = [100000, 3500, 640, 140, 19, 37, .18, 18, 2.2, .64, 100, 6, 180, 4];

export function createSyntheticV4Run(params: V4Params, id: string): V4Run {
  if (!validV4Params(params) || !validId(id)) throw new Error("初期資金・コスト・シードの範囲を確認してください。");
  const period = resolveV4Window(params.endDate, params.months);
  const markets = V4_SYMBOLS.map((_, i) => generateV4MarketHours(params, i, period.startAt - (WARMUP - 1) * HOUR, period.endAt, period));
  const active: Array<Position | undefined> = Array(V4_SYMBOLS.length);
  const trades: V4Trade[] = [];
  const equity = [{ at: period.startAt, value: params.initialJpy }];
  const fee = params.feeBps / 10_000, slip = params.slippageBps / 10_000;
  let realized = params.initialJpy;
  for (let slot = WARMUP; slot < markets[0].length; slot++) {
    const at = markets[0][slot].at;
    for (let i = 0; i < markets.length; i++) {
      const bar = markets[i][slot];
      const p = active[i];
      if (!p) continue;
      const move = bar.close / p.fillPrice - 1;
      const reason = move <= -.018 ? "模擬損切り" : move >= .028 ? "模擬利確" : slot - p.entrySlot >= 36 ? "模擬時間決済" : null;
      if (!reason) continue;
      const exitPrice = bar.close * (1 - slip), exitFee = p.quantity * exitPrice * fee;
      const proceeds = p.quantity * (exitPrice - p.fillPrice) - exitFee;
      realized += proceeds;
      Object.assign(p.trade, { exitAt: at, exitReason: reason, feeJpy: p.entryFee + exitFee, netJpy: proceeds - p.entryFee });
      active[i] = undefined;
    }
    for (let i = 0; i < markets.length; i++) {
      const bars = markets[i], bar = bars[slot];
      const previous = bars.slice(slot - 12, slot);
      if (bar.close <= Math.max(...previous.map(c => c.high))) continue;
      const symbol = V4_SYMBOLS[i];
      const skip = active[i] !== undefined || realized <= 0;
      const trade: V4Trade = { id: "e" + (trades.length + 1), symbol, firedAt: at, side: "LONG",
        filledAt: skip ? null : at, exitAt: null,
        reason: skip ? "直前12本の高値上抜け・模擬見送り" : "直前12本の高値上抜け",
        exitReason: null, feeJpy: null, netJpy: null };
      trades.push(trade);
      if (!skip) {
        const fillPrice = bar.close * (1 + slip), notional = realized * .06;
        const entryFee = notional * fee;
        realized -= entryFee;
        active[i] = { fillPrice, quantity: notional / fillPrice, entrySlot: slot, entryFee, trade };
      }
    }
    const mark = active.reduce((sum, p, i) => sum + (p ? p.quantity * (markets[i][slot].close - p.fillPrice) : 0), realized);
    equity.push({ at, value: mark });
  }
  return { ...params, ...period, id, schema: "disdex-v4-bt-run/v1", source: "synthetic", version: DEMO_VERSION,
    dataRef: "synthetic-h1/1:" + params.seed + ":" + params.scenario, configDigest: null, symbols: V4_SYMBOLS.slice(),
    candles: Object.fromEntries(V4_SYMBOLS.map((symbol, i) => [symbol, markets[i].slice(WARMUP)])), trades, equity };
}

const record = (value: unknown): value is Record<string, unknown> =>
  Boolean(value && typeof value === "object" && !Array.isArray(value));
const number = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const time = (value: unknown): value is number => number(value) && Number.isSafeInteger(value) && value > 0 && value < 8.64e15;
const str = (value: unknown, max = 240): value is string => typeof value === "string" && value.length > 0 && value.length <= max;
const validId = (value: unknown): value is string => typeof value === "string" && /^[A-Za-z0-9_-]{1,80}$/.test(value);
const sha256 = /^[a-f0-9]{64}$/;
const paramsKeys = ["endDate", "months", "seed", "scenario", "initialJpy", "feeBps", "slippageBps"];

function allowed(row: Record<string, unknown>, keys: string[]) {
  if (Object.keys(row).some(key => !keys.includes(key))) throw new Error("実行JSONに余分な項目があります。");
}

export function validV4Params<T extends Record<string, unknown> | V4Params>(v: T): v is T & V4Params {
  return str(v.endDate, 10) && (v.months === 3 || v.months === 6 || v.months === 12)
    && number(v.seed) && Number.isSafeInteger(v.seed) && v.seed > 0 && v.seed < 2 ** 32
    && (v.scenario === "trend" || v.scenario === "down" || v.scenario === "range" || v.scenario === "volatile" || v.scenario === "mixed")
    && number(v.initialJpy) && v.initialJpy > 0 && v.initialJpy <= 1e12
    && number(v.feeBps) && v.feeBps >= 0 && v.feeBps <= 999
    && number(v.slippageBps) && v.slippageBps >= 0 && v.slippageBps <= 999;
}

export function parseV4Run(value: unknown): V4Run {
  const fail = (): never => { throw new Error("V4実行JSONのデータ形式・時刻・銘柄を確認してください。"); };
  if (!record(value)) return fail();
  allowed(value, [...paramsKeys, "schema", "id", "source", "version", "dataRef", "configDigest", "startAt", "endAt",
    "symbols", "candles", "trades", "equity", "engine"]);
  if (!validV4Params(value) || value.schema !== "disdex-v4-bt-run/v1" || !validId(value.id) ||
      !str(value.version, 64) || !str(value.dataRef, 160) || !time(value.startAt) || !time(value.endAt) ||
      !Array.isArray(value.symbols) || !value.symbols.length || value.symbols.length > 30 ||
      !record(value.candles) || !Array.isArray(value.trades) || value.trades.length > 50_000 ||
      !Array.isArray(value.equity) || !value.equity.length || value.equity.length > 110_000) return fail();
  const bounds = resolveV4Window(value.endDate, value.months);
  if (bounds.startAt !== value.startAt || bounds.endAt !== value.endAt ||
      new Set(value.symbols).size !== value.symbols.length ||
      !value.symbols.every(s => typeof s === "string" && /^[A-Z0-9]{2,25}USDT$/.test(s))) return fail();
  if (value.engine !== undefined && value.engine !== V4_NATIVE_MODEL) return fail();
  if (value.source === "historical" || (value.source === "synthetic" && value.engine === V4_NATIVE_MODEL)) {
    if (!/^[a-f0-9]{40}$/.test(value.version) || typeof value.configDigest !== "string" || !sha256.test(value.configDigest)) return fail();
  } else if (value.source !== "synthetic" || value.version !== DEMO_VERSION || value.configDigest !== null) return fail();
  allowed(value.candles, value.symbols);
  const inRange = (at: unknown) => time(at) && at >= bounds.startAt && at <= bounds.endAt;
  for (const rows of Object.values(value.candles)) {
    if (!Array.isArray(rows) || rows.length > 9000) return fail();
    let previous = bounds.startAt;
    for (const c of rows) {
      if (!record(c)) return fail();
      allowed(c, ["at", "open", "high", "low", "close"]);
      if (!time(c.at) || !inRange(c.at) || c.at <= previous || c.at % HOUR !== 0 ||
          !number(c.low) || !number(c.high) || !number(c.open) || !number(c.close) || c.low <= 0 ||
          c.low > Math.min(c.open, c.close) || c.high < Math.max(c.open, c.close)) return fail();
      previous = c.at;
    }
  }
  const ids = new Set<string>();
  for (const t of value.trades) {
    if (!record(t)) return fail();
    allowed(t, ["id", "symbol", "firedAt", "filledAt", "exitAt", "reason", "exitReason", "side", "feeJpy", "netJpy"]);
    if (!validId(t.id) || ids.has(t.id) || !value.symbols.includes(t.symbol) || !str(t.reason) ||
        (t.side !== "LONG" && t.side !== "SHORT") || !time(t.firedAt) || !inRange(t.firedAt) ||
        (t.filledAt !== null && (!time(t.filledAt) || !inRange(t.filledAt) || t.filledAt < t.firedAt))) return fail();
    if (t.exitAt === null) {
      if (t.netJpy !== null || t.feeJpy !== null || t.exitReason !== null) return fail();
    } else if (!time(t.exitAt) || !inRange(t.exitAt) || !time(t.filledAt) || t.exitAt < t.filledAt ||
        !number(t.netJpy) || !number(t.feeJpy) || t.feeJpy < 0 || !str(t.exitReason)) return fail();
    ids.add(t.id);
  }
  let previous = -Infinity;
  for (const p of value.equity) {
    if (!record(p)) return fail();
    allowed(p, ["at", "value"]);
    if (!time(p.at) || !inRange(p.at) || p.at <= previous || !number(p.value)) return fail();
    previous = p.at;
  }
  if (value.equity[0].at !== bounds.startAt || value.equity[0].value !== value.initialJpy) return fail();
  return value as unknown as V4Run;
}

export function v4JournalAt(run: V4Run, at: number, symbol: string | null, filter: V4Filter) {
  return run.trades.filter(t => t.firedAt <= at && (!symbol || (symbol === t.symbol && t.filledAt !== null)))
    .map(t => {
      const closed = t.exitAt !== null && t.exitAt <= at;
      const outcome: Outcome = closed ? (t.netJpy! > 0 ? "win" : t.netJpy! < 0 ? "loss" : "draw") :
        t.filledAt === null ? "skipped" : "pending";
      return { ...t, outcome, filledAt: t.filledAt !== null && t.filledAt <= at ? t.filledAt : null,
        exitAt: closed ? t.exitAt : null, exitReason: closed ? t.exitReason : null,
        netJpy: closed ? t.netJpy : null, feeJpy: closed ? t.feeJpy : null };
    }).filter(t => filter === "all" || t.outcome === filter)
    .sort((a, b) => b.firedAt - a.firedAt || a.id.localeCompare(b.id));
}

export function v4Summary(run: V4Run, at: number) {
  let peak = run.initialJpy, maxDd = 0, latest: number | null = null;
  for (const point of run.equity) {
    if (point.at > at) break;
    latest = point.value;
    peak = Math.max(point.value, peak);
    maxDd = Math.max(maxDd, 100 * (1 - point.value / peak));
  }
  const closed = run.trades.filter(t => t.exitAt !== null && t.exitAt <= at);
  return { latest, maxDd, closed: closed.length, net: closed.reduce((sum, t) => sum + t.netJpy!, 0),
    fees: closed.reduce((sum, t) => sum + t.feeJpy!, 0), wins: closed.filter(t => t.netJpy! > 0).length,
    losses: closed.filter(t => t.netJpy! < 0).length, draws: closed.filter(t => t.netJpy === 0).length };
}
