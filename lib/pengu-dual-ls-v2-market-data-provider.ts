import { AsterV3Client, type AsterKline } from "@/lib/aster-v3-client";
import { recentAsterClosedRange } from "./disdex-aster-shared-reads";
import type { DisDexV35Candle } from "@/lib/disdex-v35-signal-engine";
import type { PenguDualLsV2History } from "@/lib/pengu-dual-ls-v2";
import type { ConfirmedFiveMinuteBar } from "@/lib/disdex-exit-overlay-contract";

export interface PenguDualLsV2MarketDataProviderOptions {
    hourlyLimit?: number;
    cacheTtlMs?: number;
    now?: () => number;
}

const FIVE_MINUTE_MS = 5 * 60_000;

function finite(value: unknown, fallback = 0) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
}

function candle(row: AsterKline): DisDexV35Candle | null {
    const value: DisDexV35Candle = {
        openTime: finite(row[0]),
        open: finite(row[1]),
        high: finite(row[2]),
        low: finite(row[3]),
        close: finite(row[4]),
        volume: finite(row[5]),
        closeTime: finite(row[6]),
    };
    return value.openTime > 0
        && value.closeTime > value.openTime
        && value.open > 0
        && value.high >= value.low
        && value.low > 0
        && value.close > 0
        && value.volume >= 0
        ? value
        : null;
}

function completed(rows: AsterKline[], now: number) {
    return rows
        .map(candle)
        .filter((row): row is DisDexV35Candle => Boolean(row) && row!.closeTime < now)
        .sort((left, right) => left.openTime - right.openTime)
        .filter((row, index, source) => index === 0 || row.openTime !== source[index - 1].openTime);
}

function alignCompletedPair(pengu: DisDexV35Candle[], btc: DisDexV35Candle[]) {
    const latestPengu = pengu.at(-1)?.openTime;
    const latestBtc = btc.at(-1)?.openTime;
    if (!latestPengu || !latestBtc || latestPengu !== latestBtc) {
        throw new Error(`PENGU/BTC latest completed H1 timestamps differ: PENGU=${latestPengu || 0}, BTC=${latestBtc || 0}.`);
    }
    const firstCommon = Math.max(pengu[0]?.openTime || 0, btc[0]?.openTime || 0);
    const alignedPengu = pengu.filter((row) => row.openTime >= firstCommon);
    const alignedBtc = btc.filter((row) => row.openTime >= firstCommon);
    const skew = Math.abs(pengu.length - btc.length);
    const same = alignedPengu.length === alignedBtc.length
        && alignedPengu.every((row, index) => row.openTime === alignedBtc[index]?.openTime);
    const contiguous = alignedPengu.every((row, index) => index === 0 || row.openTime === alignedPengu[index - 1].openTime + 3_600_000)
        && alignedBtc.every((row, index) => index === 0 || row.openTime === alignedBtc[index - 1].openTime + 3_600_000);
    if (!same || !contiguous || skew > 2) {
        throw new Error(`PENGU/BTC H1 timestamps are not fully aligned: PENGU=${pengu.length}, BTC=${btc.length}, aligned=${Math.min(alignedPengu.length, alignedBtc.length)}.`);
    }
    return { pengu: alignedPengu, btc: alignedBtc };
}

export class PenguDualLsV2AsterMarketDataProvider {
    private readonly hourlyLimit: number;
    private readonly cacheTtlMs: number;
    private readonly now: () => number;
    private cached?: { expiresAt: number; history: PenguDualLsV2History };

    constructor(
        private readonly client: AsterV3Client,
        options: PenguDualLsV2MarketDataProviderOptions = {},
    ) {
        this.hourlyLimit = Math.max(400, Math.min(1500, options.hourlyLimit ?? 1000));
        this.cacheTtlMs = Math.max(30_000, options.cacheTtlMs ?? 5 * 60_000);
        this.now = options.now || Date.now;
    }

    async load(force = false): Promise<PenguDualLsV2History> {
        const now = this.now();
        if (!force && this.cached && this.cached.expiresAt > now) return this.cached.history;
        const range = recentAsterClosedRange("1h", this.hourlyLimit, now);
        const [btcRows, penguRows] = await Promise.all([
            this.client.getKlines("BTCUSDT", "1h", this.hourlyLimit, range),
            this.client.getKlines("PENGUUSDT", "1h", this.hourlyLimit, range),
        ]);
        const completedBtc = completed(btcRows, now);
        const completedPengu = completed(penguRows, now);
        const aligned = alignCompletedPair(completedPengu, completedBtc);
        const history: PenguDualLsV2History = {
            btc1h: aligned.btc,
            pengu1h: aligned.pengu,
            // V2's frozen specification does not consume funding. Avoid an
            // unrelated endpoint dependency that could alter signal parity.
            penguFunding: [],
        };
        if (history.btc1h.length < 400 || history.pengu1h.length < 400) {
            throw new Error(`PENGU Dual LS hourly history is insufficient: BTC=${history.btc1h.length}, PENGU=${history.pengu1h.length}.`);
        }
        this.cached = { expiresAt: now + this.cacheTtlMs, history };
        return history;
    }

    /** Load completed, contiguous PENGU 5m bars for the timed SHORT V20 checks. */
    async loadFiveMinuteSince(startTs: number, endTs = this.now()): Promise<ConfirmedFiveMinuteBar[]> {
        if (!Number.isFinite(startTs) || !Number.isFinite(endTs) || startTs <= 0 || endTs <= startTs) {
            throw new Error("PENGU_SHORT_V20_M5_WINDOW_INVALID");
        }
        const firstOpen = Math.floor(startTs / FIVE_MINUTE_MS) * FIVE_MINUTE_MS;
        const currentOpen = Math.floor(endTs / FIVE_MINUTE_MS) * FIVE_MINUTE_MS;
        const limit = Math.min(1000, Math.max(10, Math.ceil((currentOpen - firstOpen) / FIVE_MINUTE_MS) + 3));
        const rows = await this.client.getKlines("PENGUUSDT", "5m", limit, { startTime: firstOpen, endTime: currentOpen + 1 });
        const parsed = rows
            .map((row) => ({
                timestampMs: Number(row[0]),
                open: Number(row[1]),
                high: Number(row[2]),
                low: Number(row[3]),
                close: Number(row[4]),
                closeTime: Number(row[6]),
            }))
            .filter((row) => row.timestampMs >= firstOpen && row.timestampMs < currentOpen && row.closeTime < endTs)
            .sort((left, right) => left.timestampMs - right.timestampMs);
        const result: ConfirmedFiveMinuteBar[] = [];
        for (const row of parsed) {
            if (![row.timestampMs, row.open, row.high, row.low, row.close, row.closeTime].every(Number.isFinite)
                || row.timestampMs <= 0 || row.timestampMs % FIVE_MINUTE_MS !== 0
                || ![row.open, row.high, row.low, row.close].every((value) => value > 0)
                || row.high < Math.max(row.open, row.close) || row.low > Math.min(row.open, row.close) || row.high < row.low) {
                throw new Error(`PENGU_SHORT_V20_M5_BAR_INVALID:${row.timestampMs}`);
            }
            const previous = result.at(-1);
            if (previous?.timestampMs === row.timestampMs) throw new Error(`PENGU_SHORT_V20_M5_DUPLICATE:${row.timestampMs}`);
            if (previous && row.timestampMs - previous.timestampMs !== FIVE_MINUTE_MS) throw new Error(`PENGU_SHORT_V20_M5_GAP:${previous.timestampMs}:${row.timestampMs}`);
            result.push({ timestampMs: row.timestampMs, open: row.open, high: row.high, low: row.low, close: row.close });
        }
        if (result.length > 0 && result[0]!.timestampMs !== firstOpen) throw new Error(`PENGU_SHORT_V20_M5_START_GAP:${firstOpen}`);
        return result;
    }
}
