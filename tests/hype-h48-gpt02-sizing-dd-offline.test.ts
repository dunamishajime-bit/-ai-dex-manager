import assert from "node:assert/strict";
import test from "node:test";
import {mkdtempSync, readFileSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {RUNNER_DD_IDS, initializeRunnerCumulativeDd, advanceRunnerCumulativeDd, evaluateRunnerDdEntry, type RunnerDdAmounts, type RunnerDdObservation} from "../lib/disdex-runner-cumulative-dd";
import {Stable4PersistentCumulativeDdLedger} from "../lib/stable4-cumulative-dd-ledger";

// Synthetic, in-memory / temporary-directory fixtures ONLY. No authenticated
// venue evidence, no production ledger path, no order authority.
const sha="a".repeat(40), nextSha="b".repeat(40), t=1800000000000;
const zero=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
const obs=(atMs:number,accountEquityUsd:number,netMtmPnlUsd:RunnerDdAmounts=zero,externalNetFlowUsd=0,exactReleaseSha=sha,proofId="fixture-"+atMs):RunnerDdObservation=>({
 atMs, accountEquityUsd, netMtmPnlUsd, externalNetFlowUsd, exactReleaseSha, proofId,
 provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"
});

test("GPT02 all seven isolated 30% boundaries, no authority",()=>{
 for(const runner of RUNNER_DD_IDS){
  const s=initializeRunnerCumulativeDd(obs(t,1000));
  const at=advanceRunnerCumulativeDd(s,obs(t+1000,700,{...zero,[runner]:-300}));
  assert.equal(evaluateRunnerDdEntry(at,runner,t+1001,sha).status,"ENTRY_ALLOWED_BY_THIS_DD_ONLY");
  const above=advanceRunnerCumulativeDd(s,obs(t+1000,699.99,{...zero,[runner]:-300.01}));
  for(const k of RUNNER_DD_IDS){
   const d=evaluateRunnerDdEntry(above,k,t+1001,sha);
   assert.equal(d.status,k===runner?"BLOCKED":"ENTRY_ALLOWED_BY_THIS_DD_ONLY");
   assert.equal(d.orderAuthority,false);
  }
 }
});

test("GPT02 all seven MTM, external deposit and withdrawal do not become PnL",()=>{
 const s=initializeRunnerCumulativeDd(obs(t,1000));
 const mtm={V4:-310,Q102:20,PENGU:-5,FET:10,IDLE:-15,HYPE:-20,V52:5};
 const net=Object.values(mtm).reduce((a,b)=>a+b,0);
 const deposited=advanceRunnerCumulativeDd(s,obs(t+1000,1500+net,mtm,500));
 for(const k of RUNNER_DD_IDS)assert.ok(Math.abs(deposited.runners[k].index-(1+mtm[k]/1000))<1e-12);
 const withdrawn=advanceRunnerCumulativeDd(deposited,obs(t+2000,1300+net,mtm,-200));
 assert.deepEqual(withdrawn.runners,deposited.runners);
 assert.throws(()=>advanceRunnerCumulativeDd(deposited,obs(t+2000,1300+net,mtm,0)),/RECONCILIATION_FAILED/);
});

test("GPT02 temporary persistent ledger survives reopen, day rollover and release rotation",()=>{
 const dir=mkdtempSync(join(tmpdir(),"h48-gpt02-fixture-"));
 try{
  const path=join(dir,"fixture-ledger.json");
  const initial=obs(t,1000);
  const first=Stable4PersistentCumulativeDdLedger.open(path,initial);
  const mtm={...zero,HYPE:-310,V4:20};
  const loss=first.update(obs(t+1000,710,mtm));
  const reopened=Stable4PersistentCumulativeDdLedger.open(path,initial);
  assert.deepEqual(reopened.state(),loss);
  const recoveredMtm={...zero,HYPE:10};
  const recovered=reopened.update(obs(t+86_400_000,1010,recoveredMtm));
  assert.equal(recovered.runners.HYPE.currentDd,0);
  assert.ok(recovered.runners.HYPE.maximumDd>.30);
  assert.equal(reopened.admission("HYPE",t+86_400_001).status,"BLOCKED");
  const rotated=reopened.rotateRelease(nextSha,"fixture-rotation");
  assert.deepEqual(rotated.runners,recovered.runners);
  assert.deepEqual(rotated.netMtmPnlUsd,recovered.netMtmPnlUsd);
  assert.equal(rotated.accountEquityUsd,recovered.accountEquityUsd);
  const final=Stable4PersistentCumulativeDdLedger.open(path,initial);
  assert.deepEqual(final.state(),rotated);
  assert.equal(final.admission("HYPE",t+86_400_001).status,"BLOCKED");
  assert.equal(evaluateRunnerDdEntry(rotated,"V4",t+86_400_001,sha).status,"BLOCKED");
  assert.throws(()=>final.update(obs(t+86_401_000,1010,recoveredMtm)),/PROOF_OR_TIME_REPLAY/);
  assert.deepEqual(JSON.parse(readFileSync(path,"utf8")).state,rotated);
  const advanced=final.update(obs(t+86_401_000,1010,recoveredMtm,0,nextSha));
  assert.deepEqual(advanced.runners,rotated.runners);
 }finally{rmSync(dir,{recursive:true,force:true});}
});

test("GPT02 missing attribution, stale evidence and immediate duplicate cannot advance",()=>{
 const s=initializeRunnerCumulativeDd(obs(t,1000));
 const good=obs(t+1000,1000);
 const advanced=advanceRunnerCumulativeDd(s,good);
 assert.throws(()=>advanceRunnerCumulativeDd(advanced,good),/PROOF_OR_TIME_REPLAY/);
 assert.throws(()=>advanceRunnerCumulativeDd(advanced,{...good,atMs:t+2000}),/PROOF_OR_TIME_REPLAY/);
 assert.throws(()=>advanceRunnerCumulativeDd(advanced,obs(t+2000,1000,{HYPE:0} as RunnerDdAmounts)),/MISSING_RUNNER_NET_MTM/);
 assert.throws(()=>advanceRunnerCumulativeDd(advanced,obs(t+2000,999)),/RECONCILIATION_FAILED/);
 assert.equal(evaluateRunnerDdEntry(advanced,"HYPE",t+121001,sha).status,"BLOCKED");
});
