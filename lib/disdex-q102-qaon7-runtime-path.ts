/** Durable QAON7 runtime decision path. It advances observation state only. */
import {toQaon7ObservationDecision, type Qaon7ObservationDecision} from "./disdex-q102-qaon7-adapter";
import {Qaon7Observer, QAON7_H, type QaonBar, type QaonClose, type QaonOpen, type QaonPrediction} from "./disdex-q102-qaon7-observation";
import type {Quality102CausalV1History} from "./disdex-quality102-causal-v1-signal";
import {mkdir, readFile, rename, writeFile} from "node:fs/promises";
import {dirname} from "node:path";
export type Qaon7RuntimeState = Readonly<{lastTs: number; sequence: number; lastEntryTs?: number}>;
export const initialQaon7Runtime = (): Qaon7RuntimeState => ({lastTs: 0, sequence: 0});
export type Qaon7RuntimeInput = Readonly<{now: number; prediction: QaonPrediction | null; activePosition: boolean; unresolvedPendingEntry: boolean; lastEntryTs?: number}>;
export type Qaon7RuntimeResult = Readonly<{state: Qaon7RuntimeState; sequence: number; decision: Qaon7ObservationDecision}>;
export function advanceQaon7Runtime(state: Qaon7RuntimeState, input: Qaon7RuntimeInput): Qaon7RuntimeResult {
  if (!state || !Number.isSafeInteger(state.lastTs) || !Number.isSafeInteger(state.sequence) || state.sequence < 0 || !Number.isSafeInteger(input.now) || input.now <= state.lastTs) throw Error("QAON7_RUNTIME_CLOCK");
  const decision = toQaon7ObservationDecision({now: input.now, prediction: input.prediction, activePosition: input.activePosition, unresolvedPendingEntry: input.unresolvedPendingEntry, lastEntryTs: input.lastEntryTs ?? state.lastEntryTs});
  const next: Qaon7RuntimeState = {lastTs: input.now, sequence: state.sequence + 1, lastEntryTs: input.lastEntryTs ?? state.lastEntryTs};
  return {state: next, sequence: next.sequence, decision};
}

/**
 * Replay the adopted QAON7 observer from the same closed ASTER/BTC H1 history
 * used by the formal Q102 runner.  The old integration called the observer
 * with `prediction: null` on every tick, which meant the model never consumed
 * market data or matured H24 labels.  This adapter deliberately rebuilds the
 * point-in-time sequence from the persisted history: every closed AVAX bar is
 * paired with the matching BTC close and the next AVAX open (or the current
 * open supplied by the provider).  Missing/gapped data remains an explicit
 * fail-closed result; it is never filled with a proxy value.
 */
export type Qaon7HistoryObservation = Readonly<{
  status: "PREDICTION_READY" | "OUTSIDE_ENTRY_GRID" | "MATURED_LABELS_UNAVAILABLE" | "MARKET_DATA_UNAVAILABLE" | "HISTORY_INVALID";
  reason: string;
  prediction: QaonPrediction | null;
  feature: Readonly<{entryTs: number; f: readonly number[]}> | null;
  observedTs: number;
  sourceDataCutoffTs: number | null;
  orderAuthority: false;
}>;

const blockedHistory = (status: Qaon7HistoryObservation["status"], reason: string, observedTs: number): Qaon7HistoryObservation => ({
  status,
  reason,
  prediction: null,
  feature: null,
  observedTs,
  sourceDataCutoffTs: null,
  orderAuthority: false,
});

function asQaonBar(row: Quality102CausalV1History["candlesBySymbol"][string][number]): QaonBar | null {
  const volume = Number(row.baseVolume ?? row.quoteVolume);
  return {
    ts: row.timestampMs,
    open: row.open,
    high: row.high,
    low: row.low,
    close: row.close,
    volume: Number.isFinite(volume) && volume >= 0 ? volume : 0,
  };
}

function closedSeries(history: Quality102CausalV1History, symbol: string): readonly QaonBar[] {
  const rows = history.candlesBySymbol[symbol] ?? [];
  return rows.map(asQaonBar).filter((row): row is QaonBar => row !== null);
}

export function replayQaon7FromQuality102History(
  history: Quality102CausalV1History,
  observedTs: number,
): Qaon7HistoryObservation {
  if (!Number.isSafeInteger(observedTs) || observedTs <= 0) return blockedHistory("HISTORY_INVALID", "QAON7_OBSERVATION_CLOCK_INVALID", observedTs);
  const avax = closedSeries(history, "AVAXUSDT");
  const btcRows = history.candlesBySymbol.BTCUSDT ?? [];
  const btc = new Map<number, QaonClose>();
  for (const row of btcRows) {
    if (Number.isSafeInteger(row.timestampMs) && Number.isFinite(row.close) && row.close > 0) {
      btc.set(row.timestampMs, {ts: row.timestampMs, close: row.close});
    }
  }
  if (avax.length < 240 || btc.size < 240) return blockedHistory("MARKET_DATA_UNAVAILABLE", "QAON7_AVAX_BTC_H1_HISTORY_MISSING", observedTs);
  const firstTs = avax[0]?.ts;
  if (!Number.isSafeInteger(firstTs) || firstTs <= 0 || firstTs % QAON7_H !== 0) return blockedHistory("HISTORY_INVALID", "QAON7_AVAX_H1_ANCHOR_INVALID", observedTs);
  for (let i = 1; i < avax.length; i += 1) {
    if (avax[i].ts !== avax[i - 1].ts + QAON7_H) return blockedHistory("HISTORY_INVALID", "QAON7_AVAX_H1_GAP", observedTs);
    if (!btc.has(avax[i - 1].ts)) return blockedHistory("HISTORY_INVALID", "QAON7_BTC_H1_GAP", observedTs);
  }
  const boundary = Math.floor(observedTs / QAON7_H) * QAON7_H;
  const cutoff = avax.at(-1)!.ts;
  if (cutoff >= boundary) return blockedHistory("HISTORY_INVALID", "QAON7_FUTURE_AVAX_H1", observedTs);
  if (cutoff !== boundary - QAON7_H || !btc.has(cutoff)) {
    return blockedHistory("MARKET_DATA_UNAVAILABLE", "QAON7_CURRENT_CLOSED_HOUR_MISSING", observedTs);
  }
  if ((boundary - QAON7_H) % (6 * QAON7_H) !== 0) {
    return blockedHistory("OUTSIDE_ENTRY_GRID", "QAON7_OUTSIDE_ENTRY_GRID", observedTs);
  }
  const currentOpen = history.entryOpenBySymbol?.AVAXUSDT;
  if (!currentOpen || currentOpen.timestampMs !== boundary ||
      !Number.isFinite(currentOpen.open) || currentOpen.open <= 0) {
    return blockedHistory("MARKET_DATA_UNAVAILABLE", "QAON7_CURRENT_AVAX_OPEN_MISSING", observedTs);
  }
  const observer = new Qaon7Observer(firstTs + QAON7_H);
  let latest: ReturnType<Qaon7Observer["observe"]> | undefined;
  try {
    for (let i = 0; i < avax.length; i += 1) {
      const closed = avax[i];
      const t = closed.ts + QAON7_H;
      const next = avax[i + 1];
      const open: QaonOpen | undefined = next
        ? {ts: t, open: next.open}
        : currentOpen && currentOpen.timestampMs === t
          ? {ts: currentOpen.timestampMs, open: currentOpen.open}
          : undefined;
      latest = observer.observe({
        now: t,
        avaxClosed: closed,
        btcClosed: btc.get(closed.ts),
        avaxOpen: open,
      });
    }
  } catch (error) {
    return blockedHistory("HISTORY_INVALID", error instanceof Error ? error.message : "QAON7_OBSERVER_REPLAY_FAILED", observedTs);
  }
  if (!latest?.prediction) return {
    status: "MATURED_LABELS_UNAVAILABLE",
    reason: "QAON7_MATURED_LABELS_UNAVAILABLE",
    prediction: null,
    feature: latest?.feature ?? null,
    observedTs,
    sourceDataCutoffTs: cutoff,
    orderAuthority: false,
  };
  return {
    status: "PREDICTION_READY",
    reason: "QAON7_PREDICTION_FROM_CLOSED_H1_AND_MATURED_H24_LABELS",
    prediction: latest.prediction,
    feature: latest?.feature ?? null,
    observedTs,
    sourceDataCutoffTs: cutoff,
    orderAuthority: false,
  };
}

export type Qaon7RuntimeSnapshot = Readonly<{
  schema: "q102-qaon7-runtime-observation/v1";
  observedAt: number;
  state: Qaon7RuntimeState;
  sequence: number;
  decision: Qaon7ObservationDecision;
  marketEvidence?: Pick<Qaon7HistoryObservation, "status" | "reason" | "sourceDataCutoffTs">;
  orderAuthority: false;
}>;

/**
 * Persist one QAON7 observation atomically.  This is deliberately a file
 * recorder rather than an execution adapter: a missing or malformed prior
 * state fails closed, and the returned decision can never authorize an order.
 */
export async function recordQaon7RuntimeObservation(input: Qaon7RuntimeInput & {
  path: string;
  marketEvidence?: Qaon7RuntimeSnapshot["marketEvidence"];
}): Promise<Qaon7RuntimeSnapshot> {
  const path = String(input.path || "").trim();
  if (!path) throw Error("QAON7_RUNTIME_STATE_PATH_REQUIRED");
  let prior = initialQaon7Runtime();
  try {
    const parsed = JSON.parse(await readFile(path, "utf8")) as Partial<Qaon7RuntimeSnapshot>;
    if (!parsed || parsed.schema !== "q102-qaon7-runtime-observation/v1" || !parsed.state) throw Error("QAON7_RUNTIME_STATE_INVALID");
    prior = parsed.state;
  } catch (error) {
    const code = error && typeof error === "object" && "code" in error ? String((error as {code?: unknown}).code) : "";
    if (code !== "ENOENT") throw error;
  }
  const advanced = advanceQaon7Runtime(prior, input);
  const snapshot: Qaon7RuntimeSnapshot = Object.freeze({
    schema: "q102-qaon7-runtime-observation/v1",
    observedAt: input.now,
    state: advanced.state,
    sequence: advanced.sequence,
    decision: advanced.decision,
    ...(input.marketEvidence === undefined ? {} : { marketEvidence: input.marketEvidence }),
    orderAuthority: false,
  });
  await mkdir(dirname(path), {recursive: true});
  const temporary = `${path}.${process.pid}.tmp`;
  await writeFile(temporary, JSON.stringify(snapshot, null, 2) + "\n", {encoding: "utf8", mode: 0o600});
  await rename(temporary, path);
  return snapshot;
}
