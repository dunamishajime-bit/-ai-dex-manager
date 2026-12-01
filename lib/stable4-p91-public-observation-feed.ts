/** P91 public feed. Venue reads are injected and validated; no account or order client is reachable. */
import {closedRows, nativeBinanceTimes, reconstructP91Inputs, type Raw, type P91Raw} from "./stable4-public-market-reconstruction";
import type {P91Input} from "./stable4-research-decision-observation";
const H = 3_600_000, M = 300_000, WINDOW = 1_344;
export type PublicVenue = "ASTER" | "BINANCE";
export const PUBLIC_MARKET_SYMBOLS = ["PENGUUSDT", "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "LINKUSDT", "AVAXUSDT", "DOGEUSDT", "INJUSDT", "XRPUSDT", "ADAUSDT", "LTCUSDT", "ATOMUSDT", "AAVEUSDT", "NEARUSDT"] as const;
export type PublicSymbol = typeof PUBLIC_MARKET_SYMBOLS[number];
export type GetBars = (venue: PublicVenue, symbol: PublicSymbol, interval: "1h" | "5m", start: number, end: number) => Promise<Raw[]>;
export const publicGetBars: GetBars = async () => { throw Error("P91_PUBLIC_GET_NOT_CONFIGURED"); };
async function hourly(get: GetBars, venue: PublicVenue, symbol: PublicSymbol, timestamp: number) {
  const start = timestamp - WINDOW * H;
  const first = await get(venue, symbol, "1h", start, timestamp - 672 * H), second = await get(venue, symbol, "1h", timestamp - 672 * H, timestamp);
  const raw = [...first, ...second], closed = closedRows(raw, timestamp);
  if (closed.length !== WINDOW || closed.some((row, i) => row.openTime !== start + i * H)) throw Error(venue + "_" + symbol + "_H1_GAP");
  return raw;
}
export async function loadP91PublicObservation(asof: number, get: GetBars = publicGetBars): Promise<P91Input | undefined> {
  if (!Number.isSafeInteger(asof) || asof <= 0) throw Error("P91_INVALID_ASOF");
  const timestamp = Math.floor(asof / H) * H;
  if (asof < timestamp + M || asof > timestamp + 15 * 60_000) return undefined;
  const [binancePengu, binanceBtc] = await Promise.all([hourly(get, "BINANCE", "PENGUUSDT", timestamp), hourly(get, "BINANCE", "BTCUSDT", timestamp)]);
  if (!nativeBinanceTimes(binancePengu, binanceBtc, timestamp).includes(timestamp)) return undefined;
  const [asterPengu, asterBtc, binanceEth, asterM5] = await Promise.all([hourly(get, "ASTER", "PENGUUSDT", timestamp), hourly(get, "ASTER", "BTCUSDT", timestamp), hourly(get, "BINANCE", "ETHUSDT", timestamp), get("ASTER", "PENGUUSDT", "5m", timestamp, timestamp + M)]);
  const m5 = closedRows(asterM5, asof, M); if (m5.length !== 1 || m5[0].openTime !== timestamp) throw Error("ASTER_M5_GAP");
  const raw: P91Raw = {asterPengu, asterBtc, binancePengu, binanceBtc, binanceEth, asterM5};
  return {...reconstructP91Inputs(raw, [timestamp], asof)[0], asof};
}

