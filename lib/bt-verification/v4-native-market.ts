import { createResilientPublicGet } from "../stable4-public-get-resilience";
import { waitForAsterGlobalRateSlot, deferAsterGlobalRateBudget } from "../disdex-aster-global-rate-budget";
import type { V4VenueH1Bar } from "../v12-v4-live-candidate-builder";
import { HOUR, V4_SYMBOLS, generateV4MarketHours, resolveV4Window, type V4Params, type V4Scenario } from "./v4-workspace";

export { mixedV4Regimes } from "./v4-workspace";
export const V4_M5 = 300_000;
// The production request asks for 500 H1 rows, including the in-progress hour.
export const V4_H1_WARMUP = 499;
type Interval = "1h" | "5m";
type Page = (symbol: string, interval: Interval, startAt: number, endAt: number) => Promise<unknown>;
export type MarketBar = V4VenueH1Bar;
export type V4Funding = {at:number; rate:number};
export type V4History = {
  marks(symbol: string, from: number, to: number): Promise<MarketBar[]>;
  funding(symbol: string): Promise<V4Funding[]>;
  hourly(symbol: string, from: number, to: number): Promise<MarketBar[]>;
  minutes(symbol: string, from: number, to: number): Promise<MarketBar[]>;
  decisionWindows(at: number): Promise<Record<string, MarketBar[]>>;
  dataRef: string;
};

export async function loadV4Klines(get: Page, symbol: string, interval: Interval, from: number, to: number, allowGaps = false) {
  const width = interval === "1h" ? HOUR : V4_M5;
  const bars: MarketBar[] = [];
  for (let begin = from; begin < to;) {
    const end = Math.min(to, begin + width * 1000);
    let rows: unknown;
    try {
      rows = await get(symbol, interval, begin, end);
    } catch (error) {
      // The shared reader's machine codes are safe for the owner UI. Other errors
      // can carry transport details, so they are intentionally omitted.
      const code = error instanceof Error && /^[A-Z][A-Z0-9_]{3,90}$/.test(error.message) ? error.message : "PUBLIC_READ_FAILED";
      throw Error(`市場データ取得不可 ${symbol} ${interval} ${new Date(begin).toISOString()} (${code})`);
    }
    if (!Array.isArray(rows) || (!allowGaps && rows.length !== (end - begin) / width)) {
      throw Error(`市場データ欠損 ${symbol} ${interval} ${new Date(begin).toISOString()}`);
    }
    let previous=begin-width;
    for (const raw of rows) {
      const bar = Array.isArray(raw) && raw.length >= 8 ? raw.slice(0, 8).map(Number) : [];
      const [openTs, open, high, low, close, volume, closeTs, quoteVolume] = bar;
      if (bar.length !== 8 || bar.some(n => !Number.isFinite(n)) || openTs<=previous || openTs<begin || openTs>=end || openTs%width!==0 ||
          (!allowGaps && openTs!==previous+width) ||
          closeTs !== openTs + width - 1 || low <= 0 || low > Math.min(open, close) ||
          high < Math.max(open, close) || volume < 0 || quoteVolume < 0) {
        throw Error(`市場データ不整合 ${symbol} ${interval} ${new Date(begin).toISOString()}`);
      }
      previous=openTs;
      bars.push({openTs, open, high, low, close, volume, quoteVolume});
    }
    begin = end;
  }
  return bars;
}

export function publicV4History(startAt: number, endAt: number, signal: AbortSignal): V4History {
  const publicGet = createResilientPublicGet({
    fetcher: (input, init) => fetch(input, {...init, signal: init?.signal ? AbortSignal.any([init.signal,signal]) : signal}),
  });
  const getPage: Page = (symbol, interval, from, to) => {
    signal.throwIfAborted();
    if (!V4_SYMBOLS.includes(symbol) || to > endAt || from < startAt - V4_H1_WARMUP * HOUR) {
      throw Error("INVALID_V4_MARKET_RANGE");
    }
    return publicGet("ASTER", symbol as Parameters<typeof publicGet>[1], interval, from, to);
  };
  // Load the common H1 calendar once. Slices for all decisions then remain in memory.
  const first = startAt - V4_H1_WARMUP * HOUR;
  const hourlyCache = new Map<string, Promise<MarketBar[]>>();
  const hourly = async (symbol: string, from: number, to: number) => {
    let rows = hourlyCache.get(symbol);
    if (!rows) {
      rows = loadV4Klines(getPage, symbol, "1h", first, endAt);
      hourlyCache.set(symbol, rows);
    }
    return (await rows).slice((from - first) / HOUR,(to - first) / HOUR);
  };
  async function auxiliary(path: "markPriceKlines" | "fundingRate", params:Record<string,string>, weight:number) {
    signal.throwIfAborted();
    await waitForAsterGlobalRateSlot(weight,"MARKET_DATA");
    const url=new URL("https://fapi.asterdex.com/fapi/v3/"+path);
    url.search=new URLSearchParams(params).toString();
    const response=await fetch(url,{method:"GET",cache:"no-store",redirect:"error",
      signal:AbortSignal.any([signal,AbortSignal.timeout(10000)])});
    if(!response.ok) {
      const budget=process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH;
      if(budget&&(response.status===418||response.status===429)) {
        const retryAfter=Number(response.headers.get("retry-after"));
        await deferAsterGlobalRateBudget({path:budget,status:response.status,
          cooldownMs:Math.max(response.status===418?120000:60000,Number.isFinite(retryAfter)?retryAfter*1000:0)});
      }
      throw Error("ASTER_PUBLIC_HTTP_"+response.status);
    }
    return response.json() as Promise<unknown>;
  }

  // Retain one M5 window per symbol per feed, fetching only while a leg is open.
  function cachedMinutes(get:Page,allowGaps=false): V4History["minutes"] {
    const blocks=new Map<string,{start:number;end:number;rows:MarketBar[]}>();
    return async(symbol,from,to)=>{
      let block=blocks.get(symbol);
      if(!block||from<block.start||to>block.end) {
        const end=Math.min(endAt,from+24*HOUR);
        try {
          block={start:from,end,rows:await loadV4Klines(get,symbol,"5m",from,end,allowGaps)};
        } catch(error) {
          if(allowGaps||end===to||!(error instanceof Error)||!/(市場データ欠損|PUBLIC_CLOSED_RANGE_GAP)/.test(error.message)) throw error;
          block={start:from,end:to,rows:await loadV4Klines(get,symbol,"5m",from,to)};
        }
        blocks.set(symbol,block);
      }
      return block.rows.filter(bar=>bar.openTs>=from&&bar.openTs<to);
    };
  }
  const minutes=cachedMinutes(getPage);
  const marks=cachedMinutes((symbol,interval,from,to)=>auxiliary("markPriceKlines",{
    symbol,interval,startTime:String(from),endTime:String(to-1),limit:String((to-from)/V4_M5),
  },2),true);

  const fundingCache=new Map<string,V4Funding[]>();
  async function funding(symbol:string) {
    const cached=fundingCache.get(symbol);
    if(cached) return cached;
    const rows:V4Funding[]=[];
    let cursor=startAt;
    while(cursor<endAt) {
      let raw:unknown;
      try {
        raw=await auxiliary("fundingRate",{symbol,startTime:String(cursor),endTime:String(endAt-1),limit:"1000"},1);
      } catch {
        throw Error(`市場データ取得不可 ${symbol} Funding`);
      }
      if(!Array.isArray(raw)||!raw.length&&rows.length===0) throw Error(`市場データ欠損 ${symbol} Funding`);
      for(const row of raw) {
        const at=Number(row?.fundingTime), rate=Number(row?.fundingRate);
        if(row?.symbol!==symbol || !Number.isSafeInteger(at)||at<cursor||at>=endAt||
            (rows.length>0&&at<=rows.at(-1)!.at)||!Number.isFinite(rate)) {
          throw Error(`市場データ不整合 ${symbol} Funding`);
        }
        rows.push({at,rate});
      }
      if(raw.length<1000) break;
      cursor=rows.at(-1)!.at+1;
    }
    fundingCache.set(symbol,rows);
    return rows;
  }
  return {hourly,minutes,marks,funding,decisionWindows:at=>decisionWindows(hourly,at),
    dataRef:"ASTER_FUTURES_V3_H1_M5_MARK_FUNDING"};
}
async function decisionWindows(hourly: V4History["hourly"], at: number) {
  const pairs: [string, MarketBar[]][] = [];
  for (const symbol of V4_SYMBOLS) {
    pairs.push([symbol.slice(0,-4),await hourly(symbol, at - V4_H1_WARMUP * HOUR, at)]);
  }
  return Object.fromEntries(pairs);
}

export function syntheticV4History(params: V4Params, startAt: number, endAt: number): V4History {
  const period = resolveV4Window(params.endDate,params.months);
  const first = startAt - V4_H1_WARMUP * HOUR;
  const bars = new Map(V4_SYMBOLS.map((symbol,i) => [symbol,
    generateV4MarketHours(params,i,first,endAt-HOUR,period).map((c,j) => {
      const volume=(180 + ((j*73+i*29)%211)) / Math.sqrt(c.close);
      return {...c,openTs:c.at,volume,quoteVolume:volume*c.close};
    })]));
  const hourly: V4History["hourly"] = async (symbol,from,to) =>
    (bars.get(symbol) ?? []).slice((from-first)/HOUR,(to-first)/HOUR);
  const minutes: V4History["minutes"] = async (symbol,from,to) => {
    const hours=await hourly(symbol,Math.floor(from/HOUR)*HOUR,Math.ceil(to/HOUR)*HOUR);
    return hours.flatMap(bar=>Array.from({length:12},(_,i)=>{
      const open=i===0 ? bar.open : bar.open+(bar.close-bar.open)*i/12;
      const close=i===11 ? bar.close : bar.open+(bar.close-bar.open)*(i+1)/12;
      return {openTs:bar.openTs+i*V4_M5,open,close,high:i===3?bar.high:Math.max(open,close),
        low:i===8?bar.low:Math.min(open,close),volume:bar.volume/12,quoteVolume:bar.quoteVolume/12};
    })).filter(bar=>bar.openTs>=from&&bar.openTs<to);
  };
  const scenario:V4Scenario=params.scenario;
  return {hourly,minutes,marks:minutes,funding:async()=>[],decisionWindows:at=>decisionWindows(hourly,at),dataRef:`SYNTHETIC_V4_H1_M5/1:${params.seed}:${scenario}`};
}
