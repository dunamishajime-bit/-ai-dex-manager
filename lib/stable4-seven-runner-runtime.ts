/** Shared observation boundary for all seven Stable4 runners.
 * Each runner receives its own sticky cumulative-DD decision. The returned
 * report is never an order permit and cannot clear GLOBAL HOLD.
 */
import {evaluateRunnerDdEntry, RUNNER_DD_IDS, type RunnerDdId, type RunnerDdState} from "./disdex-runner-cumulative-dd";
import {R21_COOLDOWN_MS, R21_GROSS, isAdoptedR21Route, validateAdoptedR21Candidate} from "./v12-v4-adopted-r21";
import {filterIdleR26Candidate} from "./stable4-idle-r26-observation";
export const STABLE4_RUNNERS = [...RUNNER_DD_IDS] as const;
export type Stable4Runner = typeof STABLE4_RUNNERS[number];
export type Stable4RunnerCycle = Readonly<{
  runner: Stable4Runner;
  candidateObserved: boolean;
  status: "NO_CANDIDATE" | "DD_WITHIN_LIMIT_NON_AUTHORIZING" | "DD_BLOCKED";
  reason: string;
  runnerMaxDd?: number;
  orderAuthority: false;
}>;
export type Stable4RunnerCycleReport = Readonly<{schema: "stable4-seven-runner-observation/v1"; atMs: number; releaseSha: string; ordersEnabled: false; runners: Readonly<Record<Stable4Runner, Stable4RunnerCycle>>}>;
export function observeStable4RunnerCycle(input: Readonly<{now: number; releaseSha: string; ddState: RunnerDdState | undefined; candidates: Readonly<Record<Stable4Runner, boolean>>; maximumDd?: number}>): Stable4RunnerCycleReport {
  if (!Number.isSafeInteger(input.now) || input.now <= 0 || !/^[a-f0-9]{40}$/.test(input.releaseSha)) throw Error("STABLE4_RUNNER_RUNTIME_CLOCK_OR_PIN");
  const runners = {} as Record<Stable4Runner, Stable4RunnerCycle>;
  for (const runner of STABLE4_RUNNERS) {
    const candidateObserved = input.candidates[runner] === true;
    if (!candidateObserved) { runners[runner] = {runner, candidateObserved, status: "NO_CANDIDATE", reason: "NO_CANDIDATE_OBSERVED", orderAuthority: false}; continue; }
    const dd = evaluateRunnerDdEntry(input.ddState, runner as RunnerDdId, input.now, input.releaseSha, input.maximumDd ?? .30);
    runners[runner] = dd.status === "BLOCKED"
      ? {runner, candidateObserved, status: "DD_BLOCKED", reason: dd.reason, runnerMaxDd: dd.runnerMaxDd, orderAuthority: false}
      : {runner, candidateObserved, status: "DD_WITHIN_LIMIT_NON_AUTHORIZING", reason: dd.reason, runnerMaxDd: dd.runnerMaxDd, orderAuthority: false};
  }
  return {schema: "stable4-seven-runner-observation/v1", atMs: input.now, releaseSha: input.releaseSha, ordersEnabled: false, runners};
}

/** Formal monitor-only transition used by the real seven-runner execution
 * boundary. It carries decision, entry-plan, position and exit state together;
 * it is not a second observation-only feed and it never submits an order. */
export type Stable4FormalPhase = "STARTUP" | "FLAT" | "ENTRY_PLANNED" | "OPEN" | "EXIT_PLANNED" | "HOLD";
export type Stable4FormalCandidate = Readonly<{
  id: string; symbol: string; side: "LONG" | "SHORT"; gross: number; route: string; entryTs: number; sourcePin?: string;
  r26?: {historyStatus: "VERIFIED" | "UNKNOWN" | "MISSING"; candidateCount: number};
  p91?: {confirmed: boolean; reason?: string};
  h48?: {decision: "RESEARCH_RECORDED" | "POSITION_PROTECTED" | "HOLD_PROTECTED"; reason: string};
}>;
export type Stable4FormalPosition = Readonly<{symbol: string; side: "LONG" | "SHORT"; entryTs: number; entryPrice: number; route: string; stop8Verified?: boolean}>;
export type Stable4FormalState = Readonly<{runner: Stable4Runner; phase: Stable4FormalPhase; lastDecisionTs: number; lastEntryTs?: number; lastExitTs?: number; sourcePin: string}>;
export type Stable4FormalExit = Readonly<{requested: boolean; reason?: string; stop8Verified?: boolean}>;
export type Stable4FormalCycle = Readonly<{
  schema: "stable4-seven-runner-formal-cycle/v1"; runner: Stable4Runner; atMs: number; releaseSha: string; startupChecked: true;
  decisionStage: "DECISION_RECORDED" | "NO_CANDIDATE" | "BLOCKED";
  entryPlan: Readonly<{candidateId: string; symbol: string; side: "LONG" | "SHORT"; gross: number; orderAuthority: false}> | null;
  positionStage: "FLAT" | "POSITION_RECONCILED" | "POSITION_HOLD";
  exitPlan: Readonly<{symbol: string; route: string; reason: string; orderAuthority: false}> | null;
  state: Stable4FormalState; reason: string; ordersSent: 0; orderAuthority: false;
}>;

export function initialStable4FormalState(runner: Stable4Runner, sourcePin: string): Stable4FormalState {
  if (!/^[a-f0-9]{40}$/.test(sourcePin) || !STABLE4_RUNNERS.includes(runner)) throw Error("STABLE4_FORMAL_STATE_PIN_INVALID");
  return {runner, phase: "STARTUP", lastDecisionTs: 0, sourcePin};
}

function formalBlocked(runner: Stable4Runner, now: number, releaseSha: string, state: Stable4FormalState, reason: string): Stable4FormalCycle {
  return {schema: "stable4-seven-runner-formal-cycle/v1", runner, atMs: now, releaseSha, startupChecked: true,
    decisionStage: "BLOCKED", entryPlan: null, positionStage: "POSITION_HOLD", exitPlan: null,
    state: {...state, phase: "HOLD", lastDecisionTs: now}, reason, ordersSent: 0, orderAuthority: false};
}

export function advanceStable4FormalRunnerCycle(input: Readonly<{
  now: number; releaseSha: string; runner: Stable4Runner; state: Stable4FormalState; ddState?: RunnerDdState;
  candidate?: Stable4FormalCandidate; position?: Stable4FormalPosition; exit?: Stable4FormalExit; maximumDd?: number;
}>): Stable4FormalCycle {
  const {now, releaseSha, runner, state, candidate, position} = input;
  if (!Number.isSafeInteger(now) || now <= state.lastDecisionTs || !/^[a-f0-9]{40}$/.test(releaseSha)
    || state.runner !== runner || state.sourcePin !== releaseSha) return formalBlocked(runner, now, releaseSha, state, "STABLE4_FORMAL_CLOCK_OR_SOURCE_PIN_INVALID");
  if (position && !candidate) {
    const next = {...state, phase: input.exit?.requested ? "EXIT_PLANNED" as const : "OPEN" as const, lastDecisionTs: now};
    return {schema: "stable4-seven-runner-formal-cycle/v1", runner, atMs: now, releaseSha, startupChecked: true,
      decisionStage: "NO_CANDIDATE", entryPlan: null, positionStage: "POSITION_RECONCILED",
      exitPlan: input.exit?.requested ? {symbol: position.symbol, route: position.route, reason: input.exit.reason || "FORMAL_REDUCE_ONLY_EXIT", orderAuthority: false} : null,
      state: next, reason: "POSITION_RECONCILED_WITHOUT_NEW_ENTRY", ordersSent: 0, orderAuthority: false};
  }
  if (candidate) {
    if (candidate.sourcePin && candidate.sourcePin !== releaseSha) return formalBlocked(runner, now, releaseSha, state, "STABLE4_FORMAL_CANDIDATE_SOURCE_PIN_MISMATCH");
    if (!candidate.id || !candidate.symbol.endsWith("USDT") || !Number.isSafeInteger(candidate.entryTs) || candidate.entryTs > now || !Number.isFinite(candidate.gross) || candidate.gross <= 0)
      return formalBlocked(runner, now, releaseSha, state, "STABLE4_FORMAL_CANDIDATE_INVALID");
    if (position || state.phase === "OPEN" || state.phase === "ENTRY_PLANNED") return formalBlocked(runner, now, releaseSha, state, "STABLE4_ONE_SLOT_OCCUPIED");
    if (!input.ddState) return formalBlocked(runner, now, releaseSha, state, "STABLE4_CUMULATIVE_DD_STATE_REQUIRED");
    const dd = evaluateRunnerDdEntry(input.ddState, runner as RunnerDdId, now, releaseSha, input.maximumDd ?? .30);
    if (dd.status !== "ENTRY_ALLOWED_BY_THIS_DD_ONLY") return formalBlocked(runner, now, releaseSha, state, dd.reason);
    if (runner === "V4" && isAdoptedR21Route(candidate.route)) {
      try { validateAdoptedR21Candidate({symbol: candidate.symbol, route: candidate.route, signalTs: candidate.entryTs, eligibleEntryTs: candidate.entryTs, requestedGross: R21_GROSS, side: "SHORT", shadow: true, orderEnabled: false}); }
      catch { return formalBlocked(runner, now, releaseSha, state, "R21_FORMAL_CANDIDATE_CONTRACT_INVALID"); }
      if (state.lastExitTs !== undefined && now - state.lastExitTs < R21_COOLDOWN_MS) return formalBlocked(runner, now, releaseSha, state, "R21_SYMBOL_COOLDOWN");
    }
    if (runner === "IDLE") {
      if (!candidate.r26) return formalBlocked(runner, now, releaseSha, state, "R26_NATIVE_HISTORY_REQUIRED");
      const admission = filterIdleR26Candidate(candidate.r26);
      if (admission.status !== "OBSERVATION_ONLY") return formalBlocked(runner, now, releaseSha, state, admission.reason);
    }
    if (runner === "PENGU" && candidate.route.startsWith("P91") && !candidate.p91?.confirmed) return formalBlocked(runner, now, releaseSha, state, candidate.p91?.reason || "P91_ASTER_M5_CONFIRMATION_REQUIRED");
    if (runner === "HYPE" && (!candidate.h48 || candidate.h48.decision === "HOLD_PROTECTED")) return formalBlocked(runner, now, releaseSha, state, candidate.h48?.reason || "H48_NATIVE_COORDINATOR_REQUIRED");
    const next = {...state, phase: "ENTRY_PLANNED" as const, lastDecisionTs: now, lastEntryTs: candidate.entryTs};
    return {schema: "stable4-seven-runner-formal-cycle/v1", runner, atMs: now, releaseSha, startupChecked: true,
      decisionStage: "DECISION_RECORDED", entryPlan: {candidateId: candidate.id, symbol: candidate.symbol, side: candidate.side, gross: candidate.gross, orderAuthority: false},
      positionStage: "FLAT", exitPlan: null, state: next, reason: "FORMAL_ENTRY_PLAN_RECORDED_ORDERS_DISABLED", ordersSent: 0, orderAuthority: false};
  }
  const next:Stable4FormalState = {...state, phase: (position ? (input.exit?.requested ? "EXIT_PLANNED" : "OPEN") : "FLAT") as Stable4FormalPhase, lastDecisionTs: now};
  return {schema: "stable4-seven-runner-formal-cycle/v1", runner, atMs: now, releaseSha, startupChecked: true,
    decisionStage: "NO_CANDIDATE", entryPlan: null, positionStage: position ? "POSITION_RECONCILED" : "FLAT",
    exitPlan: position && input.exit?.requested ? {symbol: position.symbol, route: position.route, reason: input.exit.reason || "FORMAL_REDUCE_ONLY_EXIT", orderAuthority: false} : null,
    state: next, reason: position ? "POSITION_AND_EXIT_STATE_RECONCILED" : "NO_CANDIDATE_STATE_RECONCILED", ordersSent: 0, orderAuthority: false};
}

export function runStable4FormalSevenRunnerCycle(input: Readonly<{
  now: number; releaseSha: string; ddState?: RunnerDdState; states: Readonly<Record<Stable4Runner, Stable4FormalState>>;
  candidates: Readonly<Partial<Record<Stable4Runner, Stable4FormalCandidate>>>; positions?: Readonly<Partial<Record<Stable4Runner, Stable4FormalPosition>>>;
  exits?: Readonly<Partial<Record<Stable4Runner, Stable4FormalExit>>>; maximumDd?: number;
}>): Readonly<Record<Stable4Runner, Stable4FormalCycle>> {
  const out = {} as Record<Stable4Runner, Stable4FormalCycle>;
  for (const runner of STABLE4_RUNNERS) out[runner] = advanceStable4FormalRunnerCycle({now: input.now, releaseSha: input.releaseSha, runner, state: input.states[runner], ddState: input.ddState, candidate: input.candidates[runner], position: input.positions?.[runner], exit: input.exits?.[runner], maximumDd: input.maximumDd});
  return out;
}

