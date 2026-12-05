import assert from "node:assert/strict";
import test from "node:test";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,advanceRunnerCumulativeDd,evaluateRunnerDdEntry,type RunnerDdObservation,type RunnerDdAmounts,type RunnerDdState} from "../../lib/disdex-runner-cumulative-dd";
import {Stable4CumulativeDdLedger} from "../../lib/stable4-cumulative-dd-ledger";
const sha="a".repeat(40),t=1800000000000;
const zero=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
const observation:RunnerDdObservation={atMs:t,exactReleaseSha:sha,proofId:"fixture-one",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:zero,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
const state=initializeRunnerCumulativeDd(observation);
const next={...observation,atMs:t+1,proofId:"fixture-two"};
function reject(s:RunnerDdState){
 for(const k of RUNNER_DD_IDS){
  const a=evaluateRunnerDdEntry(s,k,t,sha);
  assert.equal(a.status,"BLOCKED",k);assert.equal(a.reason,"RUNNER_DD_STATE_INVALID");assert.equal(a.orderAuthority,false);
 }
 assert.throws(()=>advanceRunnerCumulativeDd(s,next),/STATE_INVALID/);
 assert.throws(()=>Stable4CumulativeDdLedger.restore(s),/SNAPSHOT_/);
}
test("incomplete or unknown net MTM blocks every direct DD admission",()=>{
 const {HYPE,...missing}=zero;
 for(const netMtmPnlUsd of [missing,{...zero,HYPE:null},{...zero,HYPE:Infinity},{...zero,HYPE:"0"},{...zero,V12:0},undefined]){
  reject({...state,netMtmPnlUsd} as RunnerDdState);
 }
});
test("incomplete or extra runner index rows block every direct DD admission",()=>{
 const {HYPE,...missing}=state.runners;
 for(const runners of [missing,{...state.runners,HYPE:null},{...state.runners,V12:state.runners.HYPE},undefined]){
  reject({...state,runners} as RunnerDdState);
 }
});
test("invalid other-runner index and negative maximum DD fail closed",()=>{
 for(const HYPE of [{...state.runners.HYPE,index:0},{...state.runners.HYPE,peak:0.9},{...state.runners.HYPE,maximumDd:-1e-13},{...state.runners.HYPE,currentDd:0.1}]){
  reject({...state,runners:{...state.runners,HYPE}});
 }
});
test("valid seven-runner state stays independent and non-authorizing",()=>{
 const s=advanceRunnerCumulativeDd(state,{...next,accountEquityUsd:690,netMtmPnlUsd:{...zero,HYPE:-310}});
 assert.equal(evaluateRunnerDdEntry(s,"V4",t+1,sha).status,"ENTRY_ALLOWED_BY_THIS_DD_ONLY");
 assert.equal(evaluateRunnerDdEntry(s,"HYPE",t+1,sha).reason,"RUNNER_CUMULATIVE_MAX_DD_EXCEEDED");
 assert.equal(evaluateRunnerDdEntry(s,"V4",t+1,sha).orderAuthority,false);
 assert.deepEqual(Stable4CumulativeDdLedger.restore(s).state(),s);
});
