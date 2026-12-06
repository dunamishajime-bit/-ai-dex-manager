import assert from "node:assert/strict";
import test from "node:test";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,type RunnerDdAmounts} from "../lib/disdex-runner-cumulative-dd";
import {H48_HARD_POLICY,evaluateH48SizingDdCandidate,type H48SizingDdReceipt,type NormalizedOrderQuantity} from "../lib/hype-h48-entry-sizing-dd-candidate";
import {H48NativeStop8Coordinator} from "../lib/hype-h48-native-stop8-coordinator";
import type {H48AllRunnerRiskObservation} from "../lib/hype-h48-allrunner-risk-precheck";
import {advanceQaon7Runtime,initialQaon7Runtime,recordQaon7RuntimeObservation} from "../lib/disdex-q102-qaon7-runtime-path";
import {observeStable4RunnerCycle,STABLE4_RUNNERS} from "../lib/stable4-seven-runner-runtime";
import {IDLE_R26_POLICY,filterIdleR26Candidate} from "../lib/stable4-idle-r26-observation";
import {R21_GROSS,adoptedR21HoldHours,adoptedR21M5Exit} from "../lib/v12-v4-adopted-r21";
import {p91} from "../lib/stable4-research-decision-observation";
import {mkdtemp,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";

const sha="a".repeat(40),plan="b".repeat(64),now=1_800_000_000_000;
const zero=()=>Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
const dd=initializeRunnerCumulativeDd({atMs:now-1_000,accountEquityUsd:1000,netMtmPnlUsd:zero(),externalNetFlowUsd:0,exactReleaseSha:sha,proofId:"signed-base",provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});
const quantity:NormalizedOrderQuantity={symbol:"HYPEUSDT",quantity:15,quantityText:"15",stepSize:1,minQuantity:1,maxQuantity:100,minNotional:5,notional:1500};
const receipt=(overrides:Partial<H48SizingDdReceipt>={}):H48SizingDdReceipt=>({schema:"H48_SIZING_DD_CANDIDATE_V1",scope:"HYPE_TREND_LONG",accountScope:"ASTER_FUTURES",sourceSha:sha,planSha256:plan,entryTs:now,issuedAt:now-1_000,expiresAt:now+10_000,proofId:"signed-base",policyDigest:"c".repeat(64),dd,evidenceStatus:"OFFLINE_RECONCILED",targetGross:1.5,equityUsd:1000,walletBalanceUsd:1000,referencePrice:100,accountObservedAt:now-1_000,normalized:quantity,risk:{} as H48AllRunnerRiskObservation,riskSnapshotDigest:"d".repeat(64),...overrides});

test("R26 is represented as a fail-closed admission filter, not an order grant",()=>{
 assert.equal(IDLE_R26_POLICY.candidateRegenerated,849);
 assert.equal(IDLE_R26_POLICY.eligibleReference,197);
 assert.equal(filterIdleR26Candidate({historyStatus:"VERIFIED",candidateCount:197}).status,"OBSERVATION_ONLY");
 assert.equal(filterIdleR26Candidate({historyStatus:"UNKNOWN",candidateCount:197}).reason,"R26_HISTORY_UNVERIFIED");
});

test("R21_ONE and P91 source contracts are executable as observation decisions",()=>{
 assert.equal(R21_GROSS,.30);assert.equal(adoptedR21HoldHours("R21_OLD24"),24);assert.equal(adoptedR21HoldHours("R21_NEW48"),48);
 const stop=adoptedR21M5Exit("R21_OLD24",now,100,{openTs:now+3_600_000,open:100,high:108,low:99,close:107,observedAt:now+3_900_000},now+3_600_000,now+3_900_000);
 assert.equal(stop?.reason,"R21_HARD_STOP8");assert.equal(stop?.priceModelOnly,true);
 const p=p91({signalTs:now,asof:now+300_000,macroBull:false,asterPoints:0,binancePoints:0,priorH1Close:100,bar:[now,100,101,95,98,100]});
 assert.equal(p.pass,true);assert.equal(p.gross,.75);
});

test("H48 sizing normalizes quantity and remains non-authorizing",async()=>{
 const context={sourceSha:sha,planSha256:plan,now,entry:{openTs:now,open:100,observedAt:now-1_000}};
 const fixture=receipt();
 const live=await evaluateH48SizingDdCandidate(context,fixture);
 assert.deepEqual(live,{status:"BLOCKED",reason:"SIGNED_VENUE_SNAPSHOT_REQUIRED",orderAuthority:false});
 const out=await evaluateH48SizingDdCandidate(context,fixture,undefined,"OFFLINE_REPLAY");
 assert.equal(out.status,"CANDIDATE_ENTRY_READY_NOT_AUTHORIZED");
 assert.equal(out.orderAuthority,false);
 assert.equal(out.targetGross,H48_HARD_POLICY.grossCap);
 assert.equal(out.quantity,15);
});

test("H48 native coordinator records or protects, but never submits",async()=>{
 const c=new H48NativeStop8Coordinator({sourceSha:sha,planSha256:plan,now:()=>now});
 const candidate=await c.tick({entry:{openTs:now,open:100,observedAt:now-1_000},sizing:{receipt:receipt()}});
 assert.equal(candidate.status,"RESEARCH_RECORDED");
 assert.equal(candidate.tradingAuthorization,false);
 const held=await c.tick({position:{entryTs:now,entryPrice:100,quantity:10},stop8:{active:false}});
 assert.equal(held.status,"HOLD_PROTECTED");
});

test("QAON7 runtime path advances a durable observation sequence",()=>{
 let s=initialQaon7Runtime();
 const x=advanceQaon7Runtime(s,{now,prediction:{pred:.02,agree:.75,side:"LONG",trainingCount:40},activePosition:false,unresolvedPendingEntry:false});
 assert.equal(x.sequence,1);assert.equal(x.decision.orderAuthority,false);assert.equal(x.decision.entryEligible,false);
 assert.throws(()=>advanceQaon7Runtime(x.state,{now:now-1,prediction:null,activePosition:false,unresolvedPendingEntry:false}),/QAON7_RUNTIME_CLOCK/);
});

test("all seven runner DD decisions are present and remain non-authorizing",()=>{
 const report=observeStable4RunnerCycle({now,releaseSha:sha,ddState:dd,candidates:Object.fromEntries(STABLE4_RUNNERS.map(id=>[id,true])) as Record<(typeof STABLE4_RUNNERS)[number],boolean>});
 assert.deepEqual(Object.keys(report.runners).sort(),[...STABLE4_RUNNERS].sort());
 assert.ok(Object.values(report.runners).every(x=>x.orderAuthority===false));
 assert.equal(report.ordersEnabled,false);
});

test("formal Q102 observer persists an explicit QAON7 unavailable decision",async()=>{
 const root=await mkdtemp(join(tmpdir(),"disdex-qaon7-"));
 try {
  const path=join(root,"qaon7-runtime.json");
  const first=await recordQaon7RuntimeObservation({path,now,prediction:null,activePosition:false,unresolvedPendingEntry:false});
  const second=await recordQaon7RuntimeObservation({path,now:now+3_600_000,prediction:null,activePosition:false,unresolvedPendingEntry:false});
  assert.equal(first.sequence,1);assert.equal(second.sequence,2);
  assert.equal(second.decision.reason,"QAON7_MATURED_LABELS_UNAVAILABLE");
  assert.equal(second.orderAuthority,false);
  assert.equal(JSON.parse(await readFile(path,"utf8")).state.sequence,2);
 } finally { await rm(root,{recursive:true,force:true}); }
});
