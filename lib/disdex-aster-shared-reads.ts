import { createHash, randomUUID } from "node:crypto";
import { lstat, mkdir, opendir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { withAsterFileLock } from "./disdex-aster-global-rate-budget";

const INTERVAL_MS: Readonly<Record<string, number>> = {
  "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
  "30m": 1_800_000, "1h": 3_600_000, "2h": 7_200_000, "4h": 14_400_000,
};
const ENDPOINTS = new Set(["https://fapi.asterdex.com", "https://fapi3.asterdex.com"]);
const TTL_MS = 5 * 60_000;
const MAX_BYTES = 768 * 1024;
const CACHE_LOCK_MS = 25_000;
const inflight = new Map<string, Promise<unknown[]>>();
let nextSweep = 0;

type ClosedRequest = {
  baseUrl: string; symbol: string; interval: string; limit: number;
  startTime?: number; endTime?: number;
};
type ShareOptions = { directory?: string; now?: () => number };
type ClosedKey = { key: string; start: number; width: number; count: number };

function sharedDirectory() {
  if (process.geteuid?.() === 0 || process.env.DISDEX_ASTER_SHARED_CLOSED_BARS === "false") return undefined;
  const budget = process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH?.trim();
  return process.env.DISDEX_ASTER_SHARED_CLOSED_BARS_DIR?.trim()
    || (budget ? join(dirname(budget), "aster-confirmed-klines-v1") : undefined);
}

export function recentAsterClosedRange(interval: string, limit: number, asOf: number) {
  const width = INTERVAL_MS[interval];
  if (!sharedDirectory() || !width || !Number.isSafeInteger(asOf)
    || !Number.isSafeInteger(limit) || limit < 2 || limit > 1000) return {};
  const end = Math.floor(asOf / width) * width;
  // A rolling limit request includes the open candle. Keep the same maximum
  // completed lookback for readers that already discard that candle.
  return { startTime: end - (limit - 1) * width, endTime: end - 1 };
}

function closedKey(request: ClosedRequest, now: number): ClosedKey | undefined {
  const { baseUrl, symbol, startTime, endTime, limit } = request;
  const width = INTERVAL_MS[request.interval];
  if (!ENDPOINTS.has(baseUrl) || !/^[A-Z0-9]{2,28}$/.test(symbol) || !width
    || typeof startTime !== "number" || typeof endTime !== "number"
    || !Number.isSafeInteger(startTime) || !Number.isSafeInteger(endTime)
    || startTime <= 0 || startTime % width !== 0 || endTime >= now) return;
  const count = (endTime + 1 - startTime) / width;
  if (!Number.isSafeInteger(count) || count < 1 || count > 1000 || count > limit) return;
  const key = createHash("sha256").update(JSON.stringify([baseUrl, symbol, width, startTime, endTime])).digest("hex");
  return { key, start: startTime, width, count };
}

function complete(rows: unknown, window: ClosedKey): rows is unknown[][] {
  if (!Array.isArray(rows) || rows.length !== window.count) return false;
  return rows.every((row, i) => {
    const at = window.start + i * window.width;
    if (!Array.isArray(row) || row.length < 12 || row[0] !== at || row[6] !== at + window.width - 1) return false;
    const values = [1, 2, 3, 4, 5, 7, 8, 9, 10].map(k =>
      typeof row[k] === "number" || (typeof row[k] === "string" && row[k].trim() !== "") ? Number(row[k]) : NaN);
    const [open, high, low, close, ...activity] = values;
    return values.every(Number.isFinite) && low > 0 && high >= Math.max(open, close)
      && low <= Math.min(open, close) && activity.every(value => value >= 0);
  });
}

async function cached(path: string, window: ClosedKey, now: number): Promise<unknown[][] | undefined> {
  try {
    const file = await lstat(path);
    if (!file.isFile() || file.size > MAX_BYTES) return;
    const value = JSON.parse(await readFile(path, "utf8"));
    if (value?.key === window.key && Number.isSafeInteger(value.savedAt) && value.savedAt <= now
      && now - value.savedAt <= TTL_MS && complete(value.rows, window)) return value.rows;
  } catch {
    // The authoritative fetch (under the per-window lock) is the only fallback.
  }
}

async function purge(directory: string, now: number) {
  try {
    const entries = await opendir(directory);
    for await (const child of entries) {
      if (!child.isFile() || !/^[a-f0-9]{64}\.json(?:\.[a-f0-9-]{36}\.tmp)?$/.test(child.name)) continue;
      const path = join(directory, child.name);
      const old = await lstat(path).catch(() => undefined);
      if (!old?.isFile() || now - old.mtimeMs < 2 * TTL_MS) continue;
      // Use the same lock as the writer; a time-of-check race must not
      // remove a newly published generation.
      const published = join(directory, child.name.replace(/\.[a-f0-9-]{36}\.tmp$/, ""));
      await withAsterFileLock(published, 5, async () => {
        const file = await lstat(path);
        if (file.isFile() && now - file.mtimeMs >= 2 * TTL_MS) await unlink(path);
      }).catch(() => undefined);
    }
  } catch {
    // Cache housekeeping has no effect on data eligibility.
  }
}

export async function shareAsterClosedKlines<T extends unknown[]>(
  request: ClosedRequest, fetchRows: () => Promise<T>, options: ShareOptions = {},
): Promise<T> {
  const now = options.now ?? Date.now;
  const directory = options.directory ?? sharedDirectory();
  const window = closedKey(request, now());
  if (!directory || !window) return fetchRows();
  const path = join(directory, window.key + ".json");
  const active = inflight.get(path);
  if (active) return structuredClone(await active) as T;
  const fetchWindow = async () => {
    await mkdir(directory, { recursive: true, mode: 0o700 });
    const warm = await cached(path, window, now());
    if (warm) return warm;
    return withAsterFileLock(path, CACHE_LOCK_MS, async () => {
      const shared = await cached(path, window, now());
      if (shared) return shared;
      const rows = await fetchRows();
      if (!complete(rows, window)) throw new Error("ASTER_CLOSED_KLINES_INCOMPLETE");
      const temporary = path + "." + randomUUID() + ".tmp";
      try {
        const serialized = JSON.stringify({ key: window.key, savedAt: now(), rows });
        if (Buffer.byteLength(serialized) > MAX_BYTES) throw new Error("ASTER_CLOSED_KLINES_OVERSIZE");
        await writeFile(temporary, serialized, { flag: "wx", mode: 0o600 });
        await rename(temporary, path);
      } finally {
        await unlink(temporary).catch(() => undefined);
      }
      return rows;
    });
  };
  const result = fetchWindow();
  inflight.set(path, result);
  try {
    return structuredClone(await result) as T;
  } finally {
    inflight.delete(path);
    if (!options.now && Date.now() >= nextSweep) {
      nextSweep = Date.now() + TTL_MS + (process.pid % 120) * 1000;
      void purge(directory, Date.now());
    }
  }
}
