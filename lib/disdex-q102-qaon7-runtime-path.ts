/** Durable QAON7 runtime decision path. It advances observation state only. */
import {toQaon7ObservationDecision, type Qaon7ObservationDecision} from "./disdex-q102-qaon7-adapter";
import type {QaonPrediction} from "./disdex-q102-qaon7-observation";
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

