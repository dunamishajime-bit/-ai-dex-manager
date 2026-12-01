/** Durable QAON7 runtime decision path. It advances observation state only. */
import {toQaon7ObservationDecision, type Qaon7ObservationDecision} from "./disdex-q102-qaon7-adapter";
import type {QaonPrediction} from "./disdex-q102-qaon7-observation";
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

export type Qaon7RuntimeSnapshot = Readonly<{
  schema: "q102-qaon7-runtime-observation/v1";
  observedAt: number;
  state: Qaon7RuntimeState;
  sequence: number;
  decision: Qaon7ObservationDecision;
  orderAuthority: false;
}>;

/**
 * Persist one QAON7 observation atomically.  This is deliberately a file
 * recorder rather than an execution adapter: a missing or malformed prior
 * state fails closed, and the returned decision can never authorize an order.
 */
export async function recordQaon7RuntimeObservation(input: Qaon7RuntimeInput & {path: string}): Promise<Qaon7RuntimeSnapshot> {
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
    orderAuthority: false,
  });
  await mkdir(dirname(path), {recursive: true});
  const temporary = `${path}.${process.pid}.tmp`;
  await writeFile(temporary, JSON.stringify(snapshot, null, 2) + "\n", {encoding: "utf8", mode: 0o600});
  await rename(temporary, path);
  return snapshot;
}

