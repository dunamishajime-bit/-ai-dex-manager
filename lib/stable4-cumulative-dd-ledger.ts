import {
  advanceRunnerCumulativeDd,
  evaluateRunnerDdEntry,
  initializeRunnerCumulativeDd,
  RUNNER_DD_IDS,
  type RunnerDdAdmission,
  type RunnerDdObservation,
  type RunnerDdState,
  type RunnerDdId,
} from "./disdex-runner-cumulative-dd";

/**
 * One monotonic DD ledger for the complete STABLE4 portfolio.
 *
 * The ledger is intentionally small and synchronous so it can be owned by the
 * formal runner bridge as well as by an offline tape replay.  It is not an
 * order permit: callers still need every existing Shared Risk, Gross, STOP,
 * Owner, and GLOBAL HOLD gate.  In particular, no method initializes state for
 * an individual candidate or UTC day.
 */
export const STABLE4_CUMULATIVE_DD_LEDGER_SCHEMA = "stable4-cumulative-dd-ledger/v1" as const;

export type Stable4CumulativeDdSnapshot = Readonly<{
  schema: typeof STABLE4_CUMULATIVE_DD_LEDGER_SCHEMA;
  state: RunnerDdState;
}>;

function cloneState(state: RunnerDdState): RunnerDdState {
  return JSON.parse(JSON.stringify(state)) as RunnerDdState;
}

function validateSnapshotState(state: RunnerDdState): void {
  if (!state || state.schema !== "disdex-runner-cumulative-dd/v1") throw new Error("STABLE4_DD_LEDGER_SNAPSHOT_INVALID");
  for (const runner of RUNNER_DD_IDS) {
    const admission = evaluateRunnerDdEntry(state, runner, state.updatedAt, state.releaseSha, 1, Number.MAX_SAFE_INTEGER);
    if (admission.reason === "RUNNER_DD_SOURCE_UNAVAILABLE" || admission.reason === "RUNNER_DD_STALE_OR_INVALID" || admission.reason === "RUNNER_DD_STATE_INVALID") {
      throw new Error(`STABLE4_DD_LEDGER_SNAPSHOT_${admission.reason}`);
    }
  }
}

export class Stable4CumulativeDdLedger {
  private current: RunnerDdState;

  constructor(initial: RunnerDdObservation) {
    this.current = initializeRunnerCumulativeDd(initial);
  }

  private constructorFromState(state: RunnerDdState) {
    validateSnapshotState(state);
    this.current = cloneState(state);
  }

  /** Restore a persisted state without clearing peak or maximum DD. */
  static restore(snapshot: Stable4CumulativeDdSnapshot | RunnerDdState): Stable4CumulativeDdLedger {
    const state = "state" in snapshot && snapshot.schema === STABLE4_CUMULATIVE_DD_LEDGER_SCHEMA ? snapshot.state : snapshot as RunnerDdState;
    const ledger = Object.create(Stable4CumulativeDdLedger.prototype) as Stable4CumulativeDdLedger;
    ledger.constructorFromState(state);
    return ledger;
  }

  /** Advance once using a signed/reconciled observation. No clock or proof replay is accepted. */
  update(observation: RunnerDdObservation): RunnerDdState {
    this.current = advanceRunnerCumulativeDd(this.current, observation);
    return this.state();
  }

  /** Current state for all seven runners. The returned object is detached. */
  state(): RunnerDdState {
    return cloneState(this.current);
  }

  snapshot(): Stable4CumulativeDdSnapshot {
    return {schema: STABLE4_CUMULATIVE_DD_LEDGER_SCHEMA, state: this.state()};
  }

  admission(runner: RunnerDdId, atMs: number, maximumDd = .30, maxAgeMs = 120_000): RunnerDdAdmission {
    return evaluateRunnerDdEntry(this.current, runner, atMs, this.current.releaseSha, maximumDd, maxAgeMs);
  }

  /** Existing positions remain eligible for protective reconciliation/exit. */
  canProtectExistingPosition(runner: RunnerDdId): boolean {
    return RUNNER_DD_IDS.includes(runner) && Boolean(this.current.runners?.[runner]);
  }
}
