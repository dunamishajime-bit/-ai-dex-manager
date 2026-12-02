import assert from "node:assert/strict";
import test from "node:test";
import {createHash} from "node:crypto";
import {auditH48DdReceiptContinuity} from "../lib/hype-h48-dd-continuity-audit";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,advanceRunnerCumulativeDd,type RunnerDdAmounts,type RunnerDdObservation} from "../lib/disdex-runner-cumulative-dd";
import type {H48SizingDdReceipt} from "../lib/hype-h48-entry-sizing-dd-candidate";
const sha="a".repeat(40),plan="b".repeat(64),t=1800000000000;
const zero=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
function obs(atMs:number,accountEquityUsd:number,hype:number,proofId="fixture-"+atMs):RunnerDdObservation{
 return {atMs,accountEquityUsd,externalNetFlowUsd:0,netMtmPnlUsd:{...zero,HYPE:hype},proofId,exactReleaseSha:sha,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
}
function fixture(loss=-200){
 const initial=initializeRunnerCumulativeDd(obs(t,1000,0));
 const prior=advanceRunnerCumulativeDd(initial,obs(t+1000,1000+loss,loss));
 const observations=[obs(t+2000,1000,0)];
 const dd=advanceRunnerCumulativeDd(prior,observations[0]);
 const checkpointBytes=Buffer.from(JSON.stringify({schema:"stable4-cumulative-dd-ledger/v1",state:prior}));
 const context={sourceSha:sha,planSha256:plan,now:t+3000,entry:{openTs:t+2000,open:10,observedAt:t+2500}};
 const receipt={sourceSha:sha,planSha256:plan,entryTs:context.entry.openTs,proofId:dd.proofId,equityUsd:dd.accountEquityUsd,dd} as H48SizingDdReceipt;
 return {checkpointBytes,expectedCheckpointSha256:createHash("sha256").update(checkpointBytes).digest("hex"),observations,receipt,context};
}
test("anchored existing DD replay matches receipt without authority or provenance claims",()=>{
 const x=fixture(); const out=auditH48DdReceiptContinuity(x);
 assert.equal(out.status,"CONTINUITY_REPLAY_MATCHED_NOT_AUTHORIZED");assert.equal(out.orderAuthority,false);
 if(out.status==="CONTINUITY_REPLAY_MATCHED_NOT_AUTHORIZED"){assert.equal(out.provenanceAuthenticated,false);assert.ok(Math.abs(out.hypeMaximumDd-.2)<1e-9)}
});
test("receipt cannot reset HYPE peak or maximum following recovery",()=>{
 const x=fixture();const bad={...x.receipt,dd:{...x.receipt.dd,runners:{...x.receipt.dd.runners,HYPE:{index:1,peak:1,currentDd:0,maximumDd:0}}}};
 const result=auditH48DdReceiptContinuity({...x,receipt:bad});
 assert.equal(result.status,"BLOCKED");
 if(result.status!=="BLOCKED")throw Error("unexpected replay success");
 assert.equal(result.reason,"DD_RECEIPT_DOES_NOT_MATCH_REPLAY");
});
test("historic DD >30% blocks despite recovered equity",()=>{
 const x=fixture(-310);const result=auditH48DdReceiptContinuity(x);
 assert.equal(result.status,"BLOCKED");
 if(result.status!=="BLOCKED")throw Error("unexpected replay success");
 assert.equal(result.reason,"RUNNER_CUMULATIVE_MAX_DD_EXCEEDED");
});
test("altered anchor, missing runner ledger, cross-SHA, replay, future and unreconciled equity fail closed",()=>{
 const x=fixture();
 const cases=[
  {...x,expectedCheckpointSha256:"f".repeat(64)},
  {...x,observations:[{...x.observations[0],netMtmPnlUsd:{HYPE:0} as RunnerDdAmounts}]},
  {...x,observations:[{...x.observations[0],exactReleaseSha:"c".repeat(40)}]},
  {...x,observations:[x.observations[0],{...x.observations[0],atMs:t+2500}]},
  {...x,observations:[{...x.observations[0],atMs:t+4000}]},
  {...x,observations:[{...x.observations[0],accountEquityUsd:999}]},
 ];
 for(const c of cases){const out=auditH48DdReceiptContinuity(c);assert.equal(out.status,"BLOCKED");assert.equal(out.orderAuthority,false)}
});
