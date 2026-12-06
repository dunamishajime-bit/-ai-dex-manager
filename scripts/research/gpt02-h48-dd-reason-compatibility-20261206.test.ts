import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,advanceRunnerCumulativeDd,evaluateRunnerDdEntry,
  findInvalidRunnerDdState,type RunnerDdAmounts,type RunnerDdObservation,type RunnerDdState}
  from "../../lib/disdex-runner-cumulative-dd";
import {evaluateH48SizingDdCandidate,type H48SizingDdReceipt} from "../../lib/hype-h48-entry-sizing-dd-candidate";

// Synthetic candidate data only. No venue, verifier, production ledger or order call.
const sha="a".repeat(40),plan="b".repeat(64),now=1800000000000;
const zero=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
const observation:RunnerDdObservation={atMs:now,exactReleaseSha:sha,proofId:"SYNTHETIC_NOT_SIGNED",
  accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:zero,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
const context={sourceSha:sha,planSha256:plan,now,entry:{openTs:now,open:10,observedAt:now}};
function receipt():H48SizingDdReceipt{
  return {schema:"H48_SIZING_DD_CANDIDATE_V1",scope:"HYPE_TREND_LONG",accountScope:"ASTER_FUTURES",
    sourceSha:sha,planSha256:plan,entryTs:now,issuedAt:now,expiresAt:now+10000,proofId:observation.proofId,
    policyDigest:"c".repeat(64),dd:initializeRunnerCumulativeDd(observation),targetGross:.2,equityUsd:1000,
    walletBalanceUsd:1000,referencePrice:10,accountObservedAt:now,
    normalized:{symbol:"HYPEUSDT",quantity:20,quantityText:"20",notional:200,minQuantity:.01,maxQuantity:10000,stepSize:.01,minNotional:5},
    // The no-venue OFFLINE_REPLAY branch uses the digest, not a live risk object.
    risk:{} as H48SizingDdReceipt["risk"],riskSnapshotDigest:"d".repeat(64)};
}
const evaluate=(e:H48SizingDdReceipt)=>evaluateH48SizingDdCandidate(context,e,undefined,"OFFLINE_REPLAY");

test("GPT02 valid synthetic receipt remains a candidate with no authority",async()=>{
  const e=receipt();
  assert.equal(findInvalidRunnerDdState(e.dd),null);
  assert.equal((await evaluate(e)).status,"CANDIDATE_ENTRY_READY_NOT_AUTHORIZED");
  assert.equal((await evaluate(e)).orderAuthority,false);
});
test("GPT02 other-runner invalid index and tiny negative maximum retain exact FET reason",async()=>{
  for(const row of [{index:0,peak:1,currentDd:1,maximumDd:1},{index:1,peak:1,currentDd:0,maximumDd:-1e-13}]){
    const base=receipt(),e={...base,dd:{...base.dd,runners:{...base.dd.runners,FET:row}}};
    const before=structuredClone(e);
    assert.equal(findInvalidRunnerDdState(e.dd),"FET");
    assert.equal(evaluateRunnerDdEntry(e.dd,"HYPE",now,sha).reason,"RUNNER_DD_STATE_INVALID");
    assert.deepEqual(await evaluate(e),{status:"BLOCKED",reason:"RUNNER_LEDGER_STATE_INVALID:FET",orderAuthority:false});
    assert.deepEqual(e,before);
  }
});
test("GPT02 malformed HYPE retains its DD reason",async()=>{
  const base=receipt(),e={...base,dd:{...base.dd,runners:{...base.dd.runners,HYPE:{index:0,peak:1,currentDd:1,maximumDd:1}}}};
  assert.equal(findInvalidRunnerDdState(e.dd),"HYPE");
  assert.deepEqual(await evaluate(e),{status:"BLOCKED",reason:"RUNNER_DD_STATE_INVALID",orderAuthority:false});
});
test("GPT02 structural ledger damage retains PORTFOLIO reason",async()=>{
  for(const kind of ["missing","extra"]){
    const e=receipt(),rows={...e.dd.runners} as Record<string,unknown>;
    if(kind==="missing")delete rows.FET;else rows.LEGACY_V12=rows.V4;
    const bad={...e,dd:{...e.dd,runners:rows} as RunnerDdState};
    assert.equal(findInvalidRunnerDdState(bad.dd),"PORTFOLIO");
    assert.deepEqual(await evaluate(bad),{status:"BLOCKED",reason:"RUNNER_LEDGER_STATE_INVALID:PORTFOLIO",orderAuthority:false});
  }
});
test("GPT02 archived corroboration preserves seven unknown MTM values and cannot initialize or advance DD",async()=>{
  const document=JSON.parse(readFileSync("docs/research/h48-gpt02-sizing-dd-20261202/archived-anchor-dd-boundary-review.json","utf8"));
  const audit=document.audit;
  for(const flag of ["formalDdAdmissible","ddCalculated","historicalOpeningStateVerified","historicalModeVerified",
    "ownerCertified","financialInheritanceVerified","newDdInitializationAnchorAdmissible","resetAllowed","orderAuthority"])
    assert.equal(audit[flag],false,flag);
  assert.deepEqual(audit.formalRunnerCumulativeMtm,Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,null])));
  const state=initializeRunnerCumulativeDd(observation),before=structuredClone(state);
  const bad={...observation,atMs:now+1,proofId:"SYNTHETIC_NEXT",netMtmPnlUsd:audit.formalRunnerCumulativeMtm};
  assert.throws(()=>initializeRunnerCumulativeDd(bad),/MISSING_RUNNER_NET_MTM/);
  assert.throws(()=>advanceRunnerCumulativeDd(state,bad),/MISSING_RUNNER_NET_MTM/);
  assert.deepEqual(state,before);
  for(const mode of ["LIVE","OFFLINE_REPLAY"] as const){
    const decision=await evaluateH48SizingDdCandidate(context,audit,undefined,mode);
    assert.equal(decision.status,"BLOCKED");assert.equal(decision.orderAuthority,false);
  }
});
