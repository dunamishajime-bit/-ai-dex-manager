import assert from "node:assert/strict";
import test from "node:test";
import {execFileSync} from "node:child_process";
import {existsSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,advanceRunnerCumulativeDd,type RunnerDdObservation,type RunnerDdAmounts,type RunnerDdState} from "../../lib/disdex-runner-cumulative-dd";
import {Stable4CumulativeDdLedger,Stable4PersistentCumulativeDdLedger} from "../../lib/stable4-cumulative-dd-ledger";
import {evaluateH48SizingDdCandidate,type H48SizingDdReceipt} from "../../lib/hype-h48-entry-sizing-dd-candidate";

const pin="9ef561f8544c84f3339c3f15d02b22956140b6b8";
const receipt=JSON.parse(execFileSync("git",["show",pin+":docs/research/h48-gpt01-official-mtm-20261202/aster-mtm-intake-acceptance.json"],{encoding:"utf8"}));
const unknown=receipt.audit.audit.runnerCumulativeMtm;
const now=1800000000000,sha="a".repeat(40);
const zero=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
// All numerical observations below are synthetic, not the user's account or venue.
const fixture:RunnerDdObservation={atMs:now,exactReleaseSha:sha,proofId:"fixture-anchor",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:zero,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
const state=initializeRunnerCumulativeDd(fixture);
const malformed=[unknown,undefined,{...zero,HYPE:null},{...zero,Q102:"0"},{...zero,V4:Infinity},{...zero,LEGACY_V12:0},{V4:0}];
test("pinned intake preserves seven unknown MTM values and no authority",()=>{
 assert.equal(receipt.schema,"h48-gpt01-mtm-intake-acceptance/v1");
 for(const x of [receipt,receipt.audit.audit]){
  for(const k of ["formalDdAdmissible","orderAuthority","ownerCertified","resetAllowed"])assert.equal(x[k],false);
 }
 assert.deepEqual(unknown,Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,null])));
 assert.equal(receipt.audit.audit.verifiedRawResponsePages,322);
});
test("intake nulls cannot initialize or advance even with synthetic provenance",()=>{
 assert.throws(()=>initializeRunnerCumulativeDd(receipt as RunnerDdObservation),/INVALID_OR_UNVERIFIED/);
 for(const x of malformed){
  const bad={...fixture,atMs:now+1000,proofId:"fixture-next",netMtmPnlUsd:x} as RunnerDdObservation;
  assert.throws(()=>initializeRunnerCumulativeDd(bad),/MISSING_RUNNER_NET_MTM/);
  assert.throws(()=>advanceRunnerCumulativeDd(state,bad),/MISSING_RUNNER_NET_MTM/);
 }
});
test("intake cannot substitute for a sizing receipt in either mode",async()=>{
 const context={sourceSha:sha,planSha256:"b".repeat(64),now,entry:{openTs:now,open:10,observedAt:now}};
 for(const x of [receipt,receipt.audit.audit]){
  for(const mode of ["LIVE","OFFLINE_REPLAY"] as const){
   const result=await evaluateH48SizingDdCandidate(context,x as H48SizingDdReceipt,undefined,mode);
   assert.equal(result.status,"BLOCKED");assert.equal(result.orderAuthority,false);
  }
 }
});
test("restore rejects missing/nonfinite/nonexact seven-runner net MTM",()=>{
 for(const x of malformed){
  assert.throws(()=>Stable4CumulativeDdLedger.restore({...state,netMtmPnlUsd:x} as RunnerDdState),/SNAPSHOT_/);
 }
});
test("existing persisted invalid snapshot is rejected and never rewritten",()=>{
 const dir=mkdtempSync(join(tmpdir(),"gpt02-dd-intake-fixture-"));
 try{
  const path=join(dir,"dd.json");
  const bad=JSON.stringify({schema:"stable4-cumulative-dd-ledger/v1",state:{...state,netMtmPnlUsd:unknown}})+"\n";
  writeFileSync(path,bad);
  assert.throws(()=>Stable4PersistentCumulativeDdLedger.open(path,fixture),/SNAPSHOT_INVALID/);
  assert.equal(readFileSync(path,"utf8"),bad);
  assert.equal(existsSync(path+".lock"),false);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test("invalid intake cannot create a missing snapshot or mutate existing valid one",()=>{
 const dir=mkdtempSync(join(tmpdir(),"gpt02-dd-intake-fixture-"));
 try{
  const path=join(dir,"dd.json"),bad={...fixture,netMtmPnlUsd:unknown} as RunnerDdObservation;
  assert.throws(()=>Stable4PersistentCumulativeDdLedger.open(path,bad),/MISSING_RUNNER_NET_MTM/);
  assert.equal(existsSync(path),false);assert.equal(existsSync(path+".lock"),false);
  const ledger=Stable4PersistentCumulativeDdLedger.open(path,fixture);
  const before=readFileSync(path,"utf8");
  assert.throws(()=>ledger.update({...bad,atMs:now+1000,proofId:"fixture-next"}),/MISSING_RUNNER_NET_MTM/);
  assert.equal(readFileSync(path,"utf8"),before);
  assert.deepEqual(ledger.state(),state);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
