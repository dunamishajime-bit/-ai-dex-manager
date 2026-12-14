import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { gunzipSync } from "node:zlib";
import { QAON7_H, QAON7_POLICY } from "./disdex-q102-qaon7-observation";
import { replayQaon7FromQuality102History, type Qaon7HistoryObservation } from "./disdex-q102-qaon7-runtime-path";
import type { Quality102Candle } from "./disdex-quality102-causal-pipeline";
import type { Quality102CausalV1History, Quality102CausalV1Signal } from "./disdex-quality102-causal-v1-signal";

const ANCHOR_TS = Date.UTC(2025, 2, 1);
export const QAON7_H1_ASSET = "ops/market-data/q102-qaon7-anchored-h1.json.gz";
export const QAON7_H1_ASSET_SHA256 = "1b653374391ffb4399544dbe60bbcbfc839c3ddbf9e03f3e6ce5635d269bd11f";
const SYMBOLS = [QAON7_POLICY.symbol, "BTCUSDT"] as const;
type Qaon7Archive = Record<(typeof SYMBOLS)[number], readonly Quality102Candle[]>;

function validateCandle(row: Quality102Candle, expectedTs: number): void {
    if (row.timestampMs !== expectedTs
        || ![row.open, row.high, row.low, row.close].every(value => Number.isFinite(value) && value > 0)
        || row.high < Math.max(row.open, row.close)
        || row.low > Math.min(row.open, row.close)
        || row.baseVolume === undefined || !Number.isFinite(row.baseVolume) || row.baseVolume < 0) {
        throw new Error("QAON7_ANCHORED_CANDLE_INVALID");
    }
}

/** A sealed prefix contains only historical market candles, with no labels or trade rows. */
export async function loadQaon7AnchoredHistory(path: string, sha256: string): Promise<Qaon7Archive> {
    const bytes = await readFile(path);
    if (!/^[a-f0-9]{64}$/.test(sha256) || createHash("sha256").update(bytes).digest("hex") !== sha256) {
        throw new Error("QAON7_ANCHORED_HISTORY_DIGEST_MISMATCH");
    }
    const raw = JSON.parse(gunzipSync(bytes, { maxOutputLength: 8 * 1024 * 1024 }).toString("utf8"));
    if (raw?.schema !== "disdex-q102-qaon7-anchored-h1/v1" || raw.anchorTs !== ANCHOR_TS) {
        throw new Error("QAON7_ANCHORED_HISTORY_SCHEMA_INVALID");
    }
    const parseSymbol = (symbol: (typeof SYMBOLS)[number]): Quality102Candle[] => {
        const rows = raw.candles?.[symbol];
        if (!Array.isArray(rows) || rows.length < QAON7_POLICY.featureHistoryHours) {
            throw new Error("QAON7_ANCHORED_HISTORY_INCOMPLETE");
        }
        return rows.map((row, index) => {
            if (!Array.isArray(row) || row.length !== 7 || !row.every(Number.isFinite)) {
                throw new Error("QAON7_ANCHORED_CANDLE_INVALID");
            }
            const [timestampMs, open, high, low, close, baseVolume, quoteVolume] = row;
            const candle = { timestampMs, open, high, low, close, baseVolume, quoteVolume };
            validateCandle(candle, ANCHOR_TS + index * QAON7_H);
            return candle;
        });
    };
    return { AVAXUSDT: parseSymbol("AVAXUSDT"), BTCUSDT: parseSymbol("BTCUSDT") };
}

/** Check the seam against live closed hours before extending the original training window. */
export function replayAnchoredQaon7(
    archive: Qaon7Archive,
    history: Quality102CausalV1History,
    now: number,
): Qaon7HistoryObservation {
    const referenceTs = Math.floor(now / QAON7_H) * QAON7_H;
    if ((referenceTs - QAON7_H) % (6 * QAON7_H) !== 0) {
        return {
            status: "OUTSIDE_ENTRY_GRID", reason: "QAON7_OUTSIDE_ENTRY_GRID", observedTs: now,
            prediction: null, feature: null, sourceDataCutoffTs: null, orderAuthority: false,
        };
    }
    const candlesBySymbol: Record<string, Quality102Candle[]> = {};
    for (const symbol of SYMBOLS) {
        const prefix = archive[symbol];
        const runtime = history.candlesBySymbol[symbol] ?? [];
        const firstRuntimeTs = runtime[0]?.timestampMs;
        const lastArchiveTs = prefix.at(-1)?.timestampMs;
        if (lastArchiveTs === undefined || lastArchiveTs >= referenceTs
            || firstRuntimeTs === undefined || firstRuntimeTs > lastArchiveTs
            || runtime.at(-1)?.timestampMs !== referenceTs - QAON7_H) {
            throw new Error("QAON7_ANCHORED_HISTORY_SEAM_UNAVAILABLE");
        }
        const appended: Quality102Candle[] = [];
        for (const [index, current] of runtime.entries()) {
            validateCandle(current, firstRuntimeTs + index * QAON7_H);
            if (current.timestampMs > lastArchiveTs) {
                appended.push(current);
                continue;
            }
            const sealed = prefix[(current.timestampMs - ANCHOR_TS) / QAON7_H];
            if (!sealed || sealed.close !== current.close
                || (symbol === QAON7_POLICY.symbol && (
                    sealed.open !== current.open || sealed.high !== current.high
                    || sealed.low !== current.low || sealed.baseVolume !== current.baseVolume))) {
                throw new Error("QAON7_ANCHORED_HISTORY_SEAM_MISMATCH");
            }
        }
        candlesBySymbol[symbol] = [...prefix, ...appended];
    }
    return replayQaon7FromQuality102History({ candlesBySymbol, entryOpenBySymbol: history.entryOpenBySymbol }, now);
}

export function selectQaon7Entry(
    base: Quality102CausalV1Signal,
    observation: Qaon7HistoryObservation | undefined,
    lastEntryTs: number | undefined,
    now: number,
): Quality102CausalV1Signal {
    // Rejected higher-priority candidates never create a second admission opportunity.
    if (base.side !== 0 || base.reason !== "QUALITY102_CAUSAL_V4_NO_SIGNAL"
        || observation?.status !== "PREDICTION_READY"
        || observation.feature?.entryTs !== base.referenceTs
        || observation.sourceDataCutoffTs !== base.referenceTs - QAON7_H
        || observation.observedTs < base.referenceTs || observation.observedTs > now
        || Math.floor(now / QAON7_H) * QAON7_H !== base.referenceTs) return base;
    if (lastEntryTs !== undefined && now - lastEntryTs < QAON7_POLICY.spacingHours * QAON7_H) return base;
    const p = observation.prediction;
    if (!p || (p.side !== "LONG" && p.side !== "SHORT")
        || !Number.isFinite(p.pred) || !Number.isFinite(p.agree)
        || !Number.isSafeInteger(p.trainingCount) || p.trainingCount < QAON7_POLICY.neighbors
        || p.agree < QAON7_POLICY.agreement || p.agree > 1
        || (p.side === "LONG" ? p.pred : -p.pred) < QAON7_POLICY.threshold) return base;
    return {
        strategyId: base.strategyId,
        symbol: QAON7_POLICY.symbol,
        referenceTs: base.referenceTs,
        side: p.side === "LONG" ? 1 : -1,
        requestedGross: QAON7_POLICY.gross,
        dataCutoffTs: observation.sourceDataCutoffTs,
        reason: "QUALITY102_CAUSAL_V4_QAON7",
        variant: QAON7_POLICY.route,
        hardStop: QAON7_POLICY.stop,
        maxHoldHours: QAON7_POLICY.holdHours,
        exitPolicy: "FIXED_HOLD_STOP",
        brkEnabled: base.brkEnabled,
    };
}
