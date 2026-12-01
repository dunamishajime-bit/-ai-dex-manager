/** Stable4 offline decision contracts shared by the adopted runner feeds.
 * This module has no venue, credential, persistence, or order dependency.
 */
export const H = 3_600_000;
export const M5 = 300_000;
export type Route = "R21_OLD24" | "R21_NEW48";
export type Candidate = { id: string; symbol: string; route: Route; ts: number; gross: number; side: "SHORT" };
export type Phase = "PENDING" | "UNKNOWN" | "OPEN" | "EXIT_PENDING";
export type Slot = { candidate: Candidate; phase: Phase };
export type State = { slot: Slot | null; cooldown: Record<string, number>; seen: string[]; lastTs: number };
export const initial = (): State => ({ slot: null, cooldown: {}, seen: [], lastTs: 0 });

export function reviewCandidate(state: State, candidate: Candidate, asof: number): string {
  if (!Number.isSafeInteger(asof) || !Number.isSafeInteger(candidate.ts) || candidate.ts <= 0
    || candidate.ts % H !== 0 || asof < candidate.ts || asof - candidate.ts > 15 * M5
    || asof < state.lastTs) return "CLOCK";
  if (!candidate.id || !candidate.symbol || !["R21_OLD24", "R21_NEW48"].includes(candidate.route)
    || candidate.side !== "SHORT" || candidate.gross !== .30) return "IDENTITY";
  if (state.seen.includes(candidate.id)) return "DUPLICATE";
  if (state.slot) return "SLOT_OCCUPIED";
  if ((state.cooldown[candidate.symbol] ?? 0) > asof) return "COOLDOWN";
  return "ELIGIBLE_OFFLINE";
}

export type Event =
  | { type: "OBSERVED"; candidate: Candidate; ts: number }
  | { type: "UNKNOWN" | "OPEN" | "EXIT_PENDING" | "FLAT_VERIFIED" | "UNFILLED_VERIFIED"; id: string; ts: number };

export function replayEvent(state: State, event: Event): State {
  if (!Number.isSafeInteger(event.ts) || event.ts < state.lastTs) throw Error("CLOCK");
  if (event.type === "OBSERVED") {
    const reason = reviewCandidate(state, event.candidate, event.ts);
    if (reason !== "ELIGIBLE_OFFLINE") throw Error(reason);
    return { ...state, lastTs: event.ts, seen: [...state.seen, event.candidate.id], slot: { candidate: { ...event.candidate }, phase: "PENDING" } };
  }
  const slot = state.slot;
  if (!slot || slot.candidate.id !== event.id) throw Error("IDENTITY");
  const phase = slot.phase;
  if (event.type === "UNFILLED_VERIFIED") {
    if (phase !== "PENDING" && phase !== "UNKNOWN") throw Error("NOT_UNFILLED");
    return { ...state, lastTs: event.ts, slot: null };
  }
  if (event.type === "FLAT_VERIFIED") {
    if (phase !== "OPEN" && phase !== "EXIT_PENDING") throw Error("NOT_OPEN");
    return { ...state, lastTs: event.ts, slot: null, cooldown: { ...state.cooldown, [slot.candidate.symbol]: event.ts + 12 * H } };
  }
  const allowed: Record<Phase, Phase[]> = { PENDING: ["UNKNOWN", "OPEN"], UNKNOWN: ["OPEN"], OPEN: ["EXIT_PENDING"], EXIT_PENDING: [] };
  if (!allowed[phase].includes(event.type)) throw Error("INVALID_TRANSITION");
  return { ...state, lastTs: event.ts, slot: { ...slot, phase: event.type } };
}

export type P91Input = {
  signalTs: number; asof: number; macroBull: boolean; asterPoints: number; binancePoints: number;
  priorH1Close: number; bar: number[] | null;
};

export function p91(input: P91Input) {
  const { signalTs, asof, macroBull, asterPoints, binancePoints, priorH1Close, bar } = input;
  if (typeof macroBull !== "boolean" || ![asterPoints, binancePoints, priorH1Close, signalTs, asof].every(Number.isFinite)
    || priorH1Close <= 0 || !Number.isSafeInteger(signalTs) || signalTs % H !== 0)
    return { gross: 0, score: null, pass: false } as const;
  const gross = macroBull ? (asterPoints >= 5 && binancePoints >= 3 ? .5 : 0) : .75;
  if (asof < signalTs + M5 || !bar || bar.length < 6 || bar[0] !== signalTs)
    return { gross, score: null, pass: false } as const;
  const [, open, high, low, close, volume] = bar;
  if (![open, high, low, close, volume].every(Number.isFinite) || !(low > 0 && low <= Math.min(open!, close!) && Math.max(open!, close!) <= high!) || volume! < 0)
    return { gross, score: null, pass: false } as const;
  if (volume === 0) return { gross, score: null, pass: false } as const;
  let score = Number(close! < open!) + Number(close! < priorH1Close) + Number((high! - Math.max(open!, close!)) / Math.max(high! - low!, 1e-12) >= .3);
  if (close! / open! > 1.004) score -= 2;
  if (close! / priorH1Close > 1.003) score--;
  if (close! / priorH1Close < .975) score--;
  return { gross, score, pass: gross > 0 && score >= 2 } as const;
}

export type R21ObservationInput = { candidates: Candidate[]; state?: State };
export type R21Observation = { status: "OBSERVATION_ONLY" | "UNAVAILABLE"; orderEnabled: false; decisions: { id: string; symbol: string; route: Route; reason: string }[] };
export function observeR21(input: R21ObservationInput | undefined, asof: number): R21Observation {
  if (!input || !Array.isArray(input.candidates)) return { status: "UNAVAILABLE", orderEnabled: false, decisions: [] };
  return { status: "OBSERVATION_ONLY", orderEnabled: false, decisions: input.candidates.map(candidate => ({ id: candidate.id, symbol: candidate.symbol, route: candidate.route, reason: input.state ? reviewCandidate(input.state, candidate, asof) : "SLOT_STATE_UNVERIFIED" })) };
}
export type P91Observation = { status: "OBSERVATION_ONLY" | "UNAVAILABLE"; orderEnabled: false; gross: number; score: number | null; pass: boolean };
export function observeP91(input: P91Input | undefined, asof: number): P91Observation {
  if (!input || input.asof !== asof || asof - input.signalTs > 15 * M5) return { status: "UNAVAILABLE", orderEnabled: false, gross: 0, score: null, pass: false };
  return { status: "OBSERVATION_ONLY", orderEnabled: false, ...p91(input) };
}

