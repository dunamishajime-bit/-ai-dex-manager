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
import {closeSync, existsSync, mkdirSync, openSync, readFileSync, renameSync, unlinkSync, writeFileSync} from "node:fs";
import {dirname} from "node:path";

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

export interface Stable4CumulativeDdLedgerLike {
  update(observation:RunnerDdObservation):RunnerDdState;
  state():RunnerDdState;
}

function cloneState(state: RunnerDdState): RunnerDdState {
  return JSON.parse(JSON.stringify(state)) as RunnerDdState;
}

function validateSnapshotState(state: RunnerDdState): void {
  if (!state || state.schema !== "disdex-runner-cumulative-dd/v1") throw new Error("STABLE4_DD_LEDGER_SNAPSHOT_INVALID");
  // Restored snapshots must satisfy the same complete attribution contract as
  // new observations. Unknown MTM must never be silently treated as zero.
  if (!state.netMtmPnlUsd || Object.keys(state.netMtmPnlUsd).length !== RUNNER_DD_IDS.length ||
      !state.runners || Object.keys(state.runners).length !== RUNNER_DD_IDS.length ||
      RUNNER_DD_IDS.some(k => !Object.hasOwn(state.netMtmPnlUsd,k) ||
        !Number.isFinite(state.netMtmPnlUsd[k]) || !Object.hasOwn(state.runners,k))) {
    throw new Error("STABLE4_DD_LEDGER_SNAPSHOT_MISSING_RUNNER_NET_MTM");
  }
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

/**
 * File-backed portfolio DD ledger for independent Runner processes.
 *
 * The file is an audit snapshot, not an order permit. Every update reloads the
 * latest snapshot while holding an exclusive lock, then atomically replaces it
 * so a second process cannot reset or overwrite the cumulative peak. Release
 * rotation changes provenance only; it deliberately preserves every DD value.
 */
export class Stable4PersistentCumulativeDdLedger implements Stable4CumulativeDdLedgerLike {
  private constructor(private readonly filePath:string, private readonly lockPath:string, private memory:Stable4CumulativeDdLedger) {}

  static open(filePath:string, initial:RunnerDdObservation):Stable4PersistentCumulativeDdLedger {
    if(!filePath||!filePath.trim())throw Error("STABLE4_DD_LEDGER_PATH_REQUIRED");
    const normalized=filePath.trim(), lockPath=`${normalized}.lock`;
    mkdirSync(dirname(normalized),{recursive:true});
    if(existsSync(normalized)) {
      const memory=Stable4PersistentCumulativeDdLedger.readLedger(normalized);
      return new Stable4PersistentCumulativeDdLedger(normalized,lockPath,memory);
    }
    let fd:number;
    try { fd=openSync(lockPath,"wx"); }
    catch { throw Error("STABLE4_DD_LEDGER_BUSY"); }
    try {
      // A second process may have created the snapshot between the first
      // existsSync check and lock acquisition; never overwrite that state.
      if(existsSync(normalized)) {
        const memory=Stable4PersistentCumulativeDdLedger.readLedger(normalized);
        return new Stable4PersistentCumulativeDdLedger(normalized,lockPath,memory);
      }
      const memory=new Stable4CumulativeDdLedger(initial);
      const ledger=new Stable4PersistentCumulativeDdLedger(normalized,lockPath,memory);
      ledger.persist(memory.snapshot());
      return ledger;
    } finally {
      closeSync(fd);
      try { unlinkSync(lockPath); } catch { /* retain an audit-visible lock failure */ }
    }
  }

  private static readLedger(filePath:string):Stable4CumulativeDdLedger {
    let parsed:unknown;
    try { parsed=JSON.parse(readFileSync(filePath,"utf8")); }
    catch { throw Error("STABLE4_DD_LEDGER_READ_FAILED"); }
    try { return Stable4CumulativeDdLedger.restore(parsed as Stable4CumulativeDdSnapshot); }
    catch { throw Error("STABLE4_DD_LEDGER_SNAPSHOT_INVALID"); }
  }

  private withLock<T>(fn:()=>T):T {
    let fd:number;
    try { fd=openSync(this.lockPath,"wx"); }
    catch { throw Error("STABLE4_DD_LEDGER_BUSY"); }
    try { return fn(); }
    finally {
      closeSync(fd);
      try { unlinkSync(this.lockPath); } catch { /* a crashed owner leaves an auditable lock */ }
    }
  }

  private persist(snapshot:Stable4CumulativeDdSnapshot):void {
    const temporary=`${this.filePath}.${process.pid}.${Date.now()}.tmp`;
    writeFileSync(temporary,JSON.stringify(snapshot)+"\n","utf8");
    renameSync(temporary,this.filePath);
  }

  private reload():Stable4CumulativeDdLedger {
    this.memory=Stable4PersistentCumulativeDdLedger.readLedger(this.filePath);
    return this.memory;
  }

  update(observation:RunnerDdObservation):RunnerDdState {
    return this.withLock(()=>{
      const next=this.reload();
      const state=next.update(observation);
      this.memory=next;
      this.persist(next.snapshot());
      return state;
    });
  }

  state():RunnerDdState { return this.reload().state(); }

  snapshot():Stable4CumulativeDdSnapshot { return {schema:STABLE4_CUMULATIVE_DD_LEDGER_SCHEMA,state:this.state()}; }

  admission(runner:RunnerDdId,atMs:number,maximumDd=.30,maxAgeMs=120_000):RunnerDdAdmission {
    return this.reload().admission(runner,atMs,maximumDd,maxAgeMs);
  }

  canProtectExistingPosition(runner:RunnerDdId):boolean { return this.reload().canProtectExistingPosition(runner); }

  /** Preserve cumulative DD while binding the next immutable release SHA. */
  rotateRelease(nextReleaseSha:string,rotationProofId:string):RunnerDdState {
    if(!/^[a-f0-9]{40}$/.test(nextReleaseSha)||!rotationProofId||rotationProofId.length>160)throw Error("STABLE4_DD_LEDGER_RELEASE_ROTATION_INVALID");
    return this.withLock(()=>{
      const current=this.reload().state();
      const rotated:RunnerDdState={...current,releaseSha:nextReleaseSha,proofId:rotationProofId};
      validateSnapshotState(rotated);
      this.persist({schema:STABLE4_CUMULATIVE_DD_LEDGER_SCHEMA,state:rotated});
      this.memory=Stable4CumulativeDdLedger.restore(rotated);
      return this.memory.state();
    });
  }
}
