/**
 * Production-runner boundary for the monitor-only integration.
 *
 * Every tick is passed through the same cumulative-DD/entry/position/exit
 * state machine used by the seven-runner replay.  The bridge deliberately
 * keeps order authority false and sends no venue request; it is the formal
 * decision/plan boundary that a separately certified order permit would
 * consume later.
 */
import {
  STABLE4_RUNNERS, initialStable4FormalState, advanceStable4FormalRunnerCycle,
  observeStable4RunnerCycle, type Stable4Runner, type Stable4FormalCandidate,
  type Stable4FormalCycle, type Stable4FormalExit, type Stable4FormalPosition,
  type Stable4FormalState, type Stable4RunnerCycleReport,
} from "./stable4-seven-runner-runtime";
import type {RunnerDdObservation, RunnerDdState} from "./disdex-runner-cumulative-dd";
import type {Stable4CumulativeDdLedgerLike} from "./stable4-cumulative-dd-ledger";

export type Stable4FormalBridgeTick = Readonly<{
  runner: Stable4Runner; now: number; ddState?: RunnerDdState;
  candidate?: Stable4FormalCandidate; position?: Stable4FormalPosition;
  exit?: Stable4FormalExit;
}>;

export class Stable4FormalRunnerBridge {
  private readonly states:Record<Stable4Runner,Stable4FormalState>;
  private lastObservation:Stable4RunnerCycleReport|undefined;
  private readonly clock:()=>number;
  private readonly ddLedger?:Stable4CumulativeDdLedgerLike;
  constructor(readonly releaseSha:string, clockOrLedger: (()=>number)|Stable4CumulativeDdLedgerLike=Date.now, ledger?:Stable4CumulativeDdLedgerLike){
    if(!/^[a-f0-9]{40}$/i.test(releaseSha))throw Error("STABLE4_FORMAL_BRIDGE_SHA_INVALID");
    if(typeof clockOrLedger === "function") { this.clock=clockOrLedger; this.ddLedger=ledger; }
    else { this.clock=Date.now; this.ddLedger=clockOrLedger; }
    this.states=Object.fromEntries(STABLE4_RUNNERS.map(r=>[r,initialStable4FormalState(r,releaseSha)])) as Record<Stable4Runner,Stable4FormalState>;
  }
  tick(input:Stable4FormalBridgeTick):Stable4FormalCycle{
    if(!Number.isSafeInteger(input.now)||input.now<=0)throw Error("STABLE4_FORMAL_BRIDGE_CLOCK_INVALID");
    const ddState=input.ddState??this.ddLedger?.state();
    const c=advanceStable4FormalRunnerCycle({
      now:input.now,releaseSha:this.releaseSha,runner:input.runner,state:this.states[input.runner],
      ddState,candidate:input.candidate,position:input.position,exit:input.exit,
    });
    this.states[input.runner]=c.state;
    const candidates=Object.fromEntries(STABLE4_RUNNERS.map(r=>[r,r===input.runner?Boolean(input.candidate):false])) as Record<Stable4Runner,boolean>;
    this.lastObservation=observeStable4RunnerCycle({now:input.now,releaseSha:this.releaseSha,ddState,candidates});
    return c;
  }
  /** Advance the bridge-owned ledger once per signed/reconciled mark. */
  updateDd(observation:RunnerDdObservation):RunnerDdState{
    if(!this.ddLedger)throw Error("STABLE4_FORMAL_BRIDGE_DD_LEDGER_REQUIRED");
    return this.ddLedger.update(observation);
  }
  ddState():RunnerDdState|undefined{return this.ddLedger?.state();}
  state(runner:Stable4Runner){return this.states[runner];}
  observation(){return this.lastObservation;}
}

export function formalCandidateFromSignal(input:Readonly<{
  id:string; symbol?:string; side?:"LONG"|"SHORT"; route?:string; entryTs?:number; gross?:number;
}>):Stable4FormalCandidate|undefined{
  const symbol=String(input.symbol??"").toUpperCase(),route=String(input.route??"FORMAL_SIGNAL");
  const entryTs=Number(input.entryTs),gross=Number(input.gross);
  if(!input.id||!/^[A-Z0-9_]+USDT$/.test(symbol)||!Number.isSafeInteger(entryTs)||entryTs<=0||!Number.isFinite(gross)||gross<=0)return;
  return {id:input.id,symbol,side:input.side??"LONG",route,entryTs,gross};
}
