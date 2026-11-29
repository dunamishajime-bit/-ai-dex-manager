/** Test-only fabricated fixtures, no venue requests or signed proof claims.
 * Explicitly compares two existing contracts; never alters the native gate. */
import {strict as assert} from "node:assert";
import {test} from "node:test";
import {inspectH48AllRunnerGrossAndRisk,type H48AllRunnerRiskObservation}
  from "../lib/hype-h48-allrunner-risk-precheck";
import {buildSharedCryptoDailyRiskState,SHARED_CRYPTO_STRATEGIES}
  from "../lib/disdex-shared-crypto-daily-risk";
import {initialPortfolioDdGovernor} from "../lib/disdex-portfolio-dd-governor";
import {emptyPendingExposureRegistry,type PendingExposureRegistry} from "../lib/disdex-pending-exposure-registry";
const NOW=Date.UTC(2026,10,26,12);
function base():H48AllRunnerRiskObservation{
  const risk=buildSharedCryptoDailyRiskState({
    accountScope:"ASTER_FUTURES",utcDay:new Date(NOW).toISOString().slice(0,10),
    strategyIds:[...SHARED_CRYPTO_STRATEGIES],lossPct:0,maximumLossPct:7.5,
    tripped:false,updatedAt:NOW,
    realizedPnl:0,unrealizedPnl:0,fees:0,funding:0,netDailyPnl:0,referenceEquity:100,
    sourceComplete:true,
  });
  return {
    now:NOW,accountEquityUsd:1000,requestedHypeNotionalUsd:100,
    venue:{source:"ASTER_SIGNED_READ_ONLY",observedAt:NOW-1000,
      positions:[{symbol:"BTCUSDT",quantity:1,entryPrice:100,markPrice:110,
        notionalUsd:1500,unrealizedPnl:0,pnlPct:0,
        positionSide:"BOTH",leverage:5,updatedAt:NOW-1000}],
      openOrders:[]},
    pending:emptyPendingExposureRegistry(NOW),
    sharedDailyRisk:risk,
    ddState:initialPortfolioDdGovernor(NOW,1000),
    marginGuard:{stage:"HEALTHY",ordersAllowed:true,checkedAt:NOW},
    killSwitch:{configuredPaths:["/var/lib/disdex/shared/kill-switch.json"],active:false},
  };
}

import {evaluateRunnerDdEntry,RUNNER_DD_IDS,type RunnerDdState,type RunnerDdIndexRow} from "../lib/disdex-runner-cumulative-dd";
const SHA="41a7674285f6db85714d7030beac9c7c458655ff";
function fixture(current:number,maximum:number):RunnerDdState{
 const row:RunnerDdIndexRow={index:1-current,peak:1,currentDd:current,maximumDd:maximum};
 return {schema:"disdex-runner-cumulative-dd/v1",releaseSha:SHA,updatedAt:NOW,proofId:"TEST_FIXTURE_ONLY_NOT_SIGNED",accountEquityUsd:1000,netMtmPnlUsd:Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdState["netMtmPnlUsd"],runners:Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,k==="HYPE"?row:{index:1,peak:1,currentDd:0,maximumDd:0}])) as RunnerDdState["runners"]};
}
const cases=[
 {name:"unrelated runner loss",portfolio:35,current:0,maximum:0,legacy:false,runner:true},
 {name:"HYPE recovered after breach",portfolio:5,current:.05,maximum:.31,legacy:true,runner:false},
 {name:"exact 30 percent",portfolio:30,current:.30,maximum:.30,legacy:false,runner:true},
 {name:"HYPE breach hidden by other profits",portfolio:0,current:.35,maximum:.35,legacy:true,runner:false},
 {name:"both under limit",portfolio:10,current:.1,maximum:.2,legacy:true,runner:true},
 {name:"both over limit",portfolio:35,current:.35,maximum:.35,legacy:false,runner:false},
];
for(const c of cases)test(c.name,()=>{
 const a=base();
 const x=inspectH48AllRunnerGrossAndRisk({...a,ddState:{...a.ddState,currentDrawdownPct:c.portfolio}});
 const y=evaluateRunnerDdEntry(fixture(c.current,c.maximum),"HYPE",NOW,SHA);
 assert.equal(x.status==="SOURCE_EVIDENCE_READY_NOT_AUTHORIZED",c.legacy);
 assert.equal(y.status==="ENTRY_ALLOWED_BY_THIS_DD_ONLY",c.runner);
 assert.equal(x.tradingAuthorization,false);assert.equal(y.orderAuthority,false);
});
test("missing/stale/wrong SHA/corrupt runner DD remain blocked",()=>{
 const a=fixture(.1,.2);
 for(const s of [undefined,{...a,updatedAt:NOW-120001},{...a,releaseSha:"b".repeat(40)},{...a,runners:{...a.runners,HYPE:{...a.runners.HYPE,maximumDd:0}}}]){
  const x=evaluateRunnerDdEntry(s,"HYPE",NOW,SHA);assert.equal(x.status,"BLOCKED");assert.equal(x.orderAuthority,false);
 }
});
test("runner DD pass does not override native global HOLD or margin gates",()=>{
 const a=base();
 assert.equal(evaluateRunnerDdEntry(fixture(0,0),"HYPE",NOW,SHA).orderAuthority,false);
 for(const update of [{killSwitch:{...a.killSwitch,active:true}},{marginGuard:{...a.marginGuard,ordersAllowed:false}}]){
  const x=inspectH48AllRunnerGrossAndRisk({...a,...update});assert.equal(x.status,"BLOCKED");assert.equal(x.tradingAuthorization,false);
 }
});
