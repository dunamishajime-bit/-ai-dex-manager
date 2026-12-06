/** Read-only R21 market snapshot. Every bar is source- and clock-validated. */
import {normalizeR21Raw, observationAt, R21_SYMBOLS, type R21Series} from "./stable4-r21-market-observation";
import {publicGetBars, type GetBars, type PublicSymbol} from "./stable4-p91-public-observation-feed";
import type {R21ObservationInput, State} from "./stable4-research-decision-observation";
const H = 3_600_000;
export async function loadR21PublicObservationBundle(asof: number, state?: State, get: GetBars = publicGetBars, now: () => number = Date.now): Promise<{observation:R21ObservationInput;rawHourly:Record<string,Awaited<ReturnType<GetBars>>>}|undefined> {
  if (!Number.isSafeInteger(asof) || asof <= 0) throw Error("R21_INVALID_ASOF");
  const timestamp = Math.floor(asof / H) * H;
  if (asof < timestamp + 60_000 || asof > timestamp + 15 * 60_000) return undefined;
  const data: Record<string, R21Series> = {};
  const rawHourly:Record<string,Awaited<ReturnType<GetBars>>>={};
  for (const symbol of ["BTC", ...R21_SYMBOLS]) {
    if (now() > timestamp + 15 * 60_000) throw Error("R21_OBSERVATION_DEADLINE");
    const marketSymbol = (symbol + "USDT") as PublicSymbol;
    const [hourlyAster, hourlyBinance] = await Promise.all([get("ASTER", marketSymbol, "1h", timestamp - 192 * H, timestamp), get("BINANCE", marketSymbol, "1h", timestamp - 192 * H, timestamp)]);
    const minutes = await get("ASTER", marketSymbol, "5m", timestamp - 51 * H, timestamp);
    data[symbol] = normalizeR21Raw(hourlyAster, minutes, hourlyBinance, timestamp);
    rawHourly[symbol]=hourlyAster;
  }
  if (now() > timestamp + 15 * 60_000) throw Error("R21_OBSERVATION_DEADLINE");
  return {observation:{state, candidates: observationAt(data, timestamp)},rawHourly};
}


export async function loadR21PublicObservation(asof:number,state?:State,get:GetBars=publicGetBars,now:()=>number=Date.now):Promise<R21ObservationInput|undefined>{
 return (await loadR21PublicObservationBundle(asof,state,get,now))?.observation;
}
