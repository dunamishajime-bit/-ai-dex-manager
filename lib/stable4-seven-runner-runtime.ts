/** Shared observation boundary for all seven Stable4 runners.
 * Each runner receives its own sticky cumulative-DD decision. The returned
 * report is never an order permit and cannot clear GLOBAL HOLD.
 */
import {evaluateRunnerDdEntry, RUNNER_DD_IDS, type RunnerDdId, type RunnerDdState} from "./disdex-runner-cumulative-dd";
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

