import {strict as assert} from "node:assert";
import {test} from "node:test";
import {reviewH48ResearchEntry,type H48ResearchEntryReviewInput} from "../scripts/research/stable4-t16-hype-entry-consistency";
import {buildSharedCryptoDailyRiskState,SHARED_CRYPTO_STRATEGIES} from "../lib/disdex-shared-crypto-daily-risk";
import {initialPortfolioDdGovernor} from "../lib/disdex-portfolio-dd-governor";
import {emptyPendingExposureRegistry} from "../lib/disdex-pending-exposure-registry";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,advanceRunnerCumulativeDd,type RunnerDdAmounts} from "../lib/disdex-runner-cumulative-dd";
const SHA="41a7674285f6db85714d7030beac9c7c458655ff",NOW=Date.UTC(2026,10,26,12);
const pnl=(hype=0,other=0)=>Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,k==="HYPE"?hype:k==="V4"?other:0])) as RunnerDdAmounts;
function fixture():H48ResearchEntryReviewInput{
 const runnerDd=initializeRunnerCumulativeDd({atMs:NOW,exactReleaseSha:SHA,proofId:"TEST_ONLY_BASELINE",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:pnl(),provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});
 return {atMs:NOW,exactReleaseSha:SHA,runnerDd,requestedQuantity:10,referencePrice:10,referenceObservedAt:NOW,
  risk:{now:NOW,accountEquityUsd:1000,requestedHypeNotionalUsd:100,
   venue:{source:"ASTER_SIGNED_READ_ONLY",observedAt:NOW-1000,positions:[],openOrders:[]},
   pending:emptyPendingExposureRegistry(NOW),
   sharedDailyRisk:buildSharedCryptoDailyRiskState({accountScope:"ASTER_FUTURES",utcDay:new Date(NOW).toISOString().slice(0,10),strategyIds:[...SHARED_CRYPTO_STRATEGIES],lossPct:0,maximumLossPct:7.5,tripped:false,updatedAt:NOW,realizedPnl:0,unrealizedPnl:0,fees:0,funding:0,netDailyPnl:0,referenceEquity:1000,sourceComplete:true}),
   ddState:initialPortfolioDdGovernor(NOW,1000),marginGuard:{stage:"HEALTHY",ordersAllowed:true,checkedAt:NOW},
   killSwitch:{configuredPaths:["/var/lib/disdex/shared/kill-switch.json"],active:false}}};
}
function verify(a:H48ResearchEntryReviewInput,reason?:string){
 const z=reviewH48ResearchEntry(a);
 assert.equal(z.orderAuthority,false);assert.equal(z.tradingAuthorization,false);assert.equal(z.sizingCertified,false);
 if(reason){assert.equal(z.status,"BLOCKED");assert.ok(z.blockers.includes(reason),JSON.stringify(z));}
 else assert.equal(z.status,"CONSISTENT_RESEARCH_INPUT_NOT_AUTHORIZED",JSON.stringify(z));
}
test("both risk contracts consistent, no authority or sizing certification",()=>verify(fixture()));
test("existing account DD still holds at 30 percent",()=>{const a=fixture();verify({...a,risk:{...a.risk,ddState:{...a.risk.ddState,currentDrawdownPct:30}}},"DD30_ENTRY_HOLD_OR_STALE");});
test("HYPE own loss masked by V4 gains is held",()=>{const a=fixture();const s=advanceRunnerCumulativeDd(a.runnerDd!,{atMs:NOW+1,exactReleaseSha:SHA,proofId:"TEST_ONLY_LOSS",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:pnl(-350,350),provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});verify({...a,atMs:NOW+1,runnerDd:s},"RUNNER_CUMULATIVE_MAX_DD_EXCEEDED");});
test("HYPE recovery cannot erase cumulative breach",()=>{const a=fixture();const s=advanceRunnerCumulativeDd(a.runnerDd!,{atMs:NOW+1,exactReleaseSha:SHA,proofId:"TEST_ONLY_LOSS",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:pnl(-350,350),provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});const z=advanceRunnerCumulativeDd(s,{atMs:NOW+2,exactReleaseSha:SHA,proofId:"TEST_ONLY_RECOVERY",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:pnl(0,0),provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});verify({...a,atMs:NOW+2,runnerDd:z},"RUNNER_CUMULATIVE_MAX_DD_EXCEEDED");});
test("exact 30 percent runner threshold stays inclusive when legacy gate passes",()=>{const a=fixture();const s=advanceRunnerCumulativeDd(a.runnerDd!,{atMs:NOW+1,exactReleaseSha:SHA,proofId:"TEST_ONLY_EXACT",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:pnl(-300,300),provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});verify({...a,atMs:NOW+1,runnerDd:s});});
test("missing runner DD cannot be treated as zero",()=>verify({...fixture(),runnerDd:undefined},"RUNNER_DD_SOURCE_UNAVAILABLE"));
test("stale runner DD blocked",()=>{const a=fixture();verify({...a,runnerDd:{...a.runnerDd!,updatedAt:NOW-120001}},"RUNNER_DD_STALE_OR_INVALID");});
test("wrong release blocked",()=>verify({...fixture(),exactReleaseSha:"b".repeat(40)},"RUNNER_DD_SOURCE_UNAVAILABLE"));
test("inconsistent account basis blocked",()=>{const a=fixture();verify({...a,runnerDd:{...a.runnerDd!,accountEquityUsd:999}},"REVIEW_RUNNER_DD_ACCOUNT_EQUITY_MISMATCH");});
test("requested quantity cannot exceed declared notional silently",()=>verify({...fixture(),requestedQuantity:11},"REVIEW_QUANTITY_NOTIONAL_MISMATCH"));
test("invalid quantity and price blocked",()=>verify({...fixture(),requestedQuantity:NaN},"REVIEW_QUANTITY_OR_REFERENCE_INVALID"));
test("stale quote blocked",()=>verify({...fixture(),referenceObservedAt:NOW-30001},"REVIEW_QUANTITY_OR_REFERENCE_INVALID"));
test("future quote blocked",()=>verify({...fixture(),referenceObservedAt:NOW+1},"REVIEW_QUANTITY_OR_REFERENCE_INVALID"));
test("old risk clock cannot authorize fresh review",()=>verify({...fixture(),atMs:NOW+30001},"REVIEW_RISK_CLOCK_MISMATCH"));
test("global hold unchanged",()=>{const a=fixture();verify({...a,risk:{...a.risk,killSwitch:{...a.risk.killSwitch,active:true}}},"CANONICAL_GLOBAL_HOLD_OR_KILL_UNVERIFIED");});
test("margin hold unchanged",()=>{const a=fixture();verify({...a,risk:{...a.risk,marginGuard:{...a.risk.marginGuard,ordersAllowed:false}}},"MARGIN_GUARD_NOT_HEALTHY");});
test("absolute HYPE gross cap remains enforced",()=>{const a=fixture();verify({...a,requestedQuantity:151,risk:{...a.risk,requestedHypeNotionalUsd:1510}},"OWNER_GROSS_HARD_CAP_HYPE");});
test("pending unknown reservation counts against HYPE gross",()=>{const a=fixture();verify({...a,risk:{...a.risk,pending:{...a.risk.pending,entries:[{reservationId:"fixture",strategyId:"HYPE_LONG",sleeve:"CRYPTO",symbol:"HYPEUSDT",side:"LONG",gross:1.45,notionalUsd:1450,status:"UNKNOWN",createdAt:NOW-1000,updatedAt:NOW-1000}]}}},"OWNER_GROSS_HARD_CAP_HYPE");});
