import {strict as assert} from "node:assert";
import {test} from "node:test";
import type {AccountLockHandle} from "../lib/disdex-account-order-lock";
import {newH48ExecutionJournal,assertH48JournalTransition,
  type H48ExecutionJournal,type H48SignedVenueSnapshot}
  from "../lib/hype-h48-execution-journal";
import {createHypeH48TimeOnlyContract} from "../lib/hype-stable4-time-only-contract";
import {makeH48Stop8Intent} from "../lib/hype-h48-resident-stop8";
import {H48NativeStop8Coordinator} from "../lib/hype-h48-native-stop8-coordinator";
import type {H48SizingDdReceipt} from "../lib/hype-h48-entry-sizing-dd-candidate";
import {RUNNER_DD_IDS,initializeRunnerCumulativeDd,advanceRunnerCumulativeDd,type RunnerDdAmounts} from "../lib/disdex-runner-cumulative-dd";
import {initialPortfolioDdGovernor} from "../lib/disdex-portfolio-dd-governor";
import {buildSharedCryptoDailyRiskState,SHARED_CRYPTO_STRATEGIES}
  from "../lib/disdex-shared-crypto-daily-risk";
import {emptyPendingExposureRegistry} from "../lib/disdex-pending-exposure-registry";
import type {H48AllRunnerRiskObservation} from "../lib/hype-h48-allrunner-risk-precheck";
import {RUNNER_ORDER_PERMIT_HOLD_OPERATOR,RUNNER_ORDER_PERMIT_HOLD_REASON} from "../lib/runner-order-permit";

const SOURCE_SHA="4786f600ae7bf86ffca948f1412956a9113cb20d";
const PLAN="a".repeat(64);
const E=Date.UTC(2026,10,24,0),H=3_600_000;
const contract=createHypeH48TimeOnlyContract({sourceSha:SOURCE_SHA,
  positionId:"H48|HYPEUSDT|"+E,logicalEntryTs:E});
const entryId="h48e-"+"a".repeat(30);
function bars(){const t=E-H;
  return {
    entry:{openTs:E,open:110,observedAt:E+500},
    hypeClosed:Array.from({length:25},(_,i)=>({
      openTs:t-(24-i)*H,close:i<=12?100+i*.25:103,
    })),
    btcClosed:Array.from({length:25},(_,i)=>({
      openTs:t-(24-i)*H,close:100+i*2/24,
    })),
  };
}
function risk(now:number,venue:H48SignedVenueSnapshot,
  hold=false):H48AllRunnerRiskObservation{
  return {
    now,accountEquityUsd:1000,requestedHypeNotionalUsd:1499.3,
    venue, pending:emptyPendingExposureRegistry(now),
    sharedDailyRisk:buildSharedCryptoDailyRiskState({
      accountScope:"ASTER_FUTURES",
      utcDay:new Date(now).toISOString().slice(0,10),
      strategyIds:[...SHARED_CRYPTO_STRATEGIES],
      lossPct:0,maximumLossPct:7.5,tripped:false,updatedAt:now,
      realizedPnl:0,unrealizedPnl:0,fees:0,funding:0,netDailyPnl:0,
      referenceEquity:1000,sourceComplete:true,
    }),
    ddState:initialPortfolioDdGovernor(now,1000),
    marginGuard:{stage:"HEALTHY",ordersAllowed:true,checkedAt:now},
    killSwitch:{configuredPaths:["/var/lib/disdex/shared/kill-switch.json"],active:hold,
      ...(hold?{scope:"GLOBAL" as const,action:"HOLD_PROTECTED" as const}:{})},
  };
}
function lease(now:number):AccountLockHandle{
  const doc={schema:"disdex-account-lock/v1" as const,accountScope:"ASTER_FUTURES",
    ownerId:"test",leaseId:"lease",acquiredAt:now-1000,
    expiresAt:now+120_000,reservations:[]};
  return {ownerId:doc.ownerId,leaseId:doc.leaseId,acquiredAt:doc.acquiredAt,
    renewalIntervalMs:1000,document:async()=>({...doc}),
    renew:async()=>({...doc}),reserve:async()=>{throw Error("RESERVE_TEST_DISABLED")},
    releaseReservation:async()=>{},release:async()=>{}};
}
function fixture(options:{
  now?:number;venueReadMs?:number;state?:H48ExecutionJournal;venue?:H48SignedVenueSnapshot;
  stop?:ReturnType<typeof makeH48Stop8Intent>|null;
  hold?:boolean;denyRoot?:boolean;
  denyVerifier?:boolean;missingReceipt?:boolean;missingVerifier?:boolean;readFailure?:boolean;
  firstInventoryError?:Error;
  walletBalance?:number;
  change?:(x:H48SizingDdReceipt)=>H48SizingDdReceipt;
}={}){
  const now=options.now??E+1000;
  let wallClock=now-(options.venueReadMs??0);
  let state=options.state??newH48ExecutionJournal(SOURCE_SHA),saves=0,rootCalls=0,handoffs=0;
  const venue=options.venue??{
    source:"ASTER_SIGNED_READ_ONLY" as const,observedAt:now,
    positions:[],openOrders:[],
    usdtWallet:{asset:"USDT" as const,balance:options.walletBalance??1000,observedAt:now},
  };
  const stop=options.stop??null;
  let verifiedCalls=0,readCalls=0;
  const coordinator=new H48NativeStop8Coordinator({
    sourceSha:SOURCE_SHA,planSha256:PLAN,
    lease:lease(now),
    store:{
      load:async()=>structuredClone(state),
      save:async(before,after)=>{
        assert.deepEqual(before,state);
        assertH48JournalTransition(before,after);
        state=structuredClone(after);saves++;
        return state;
      },
    },
    signedVenue:async()=>{
      wallClock=now;
      const error=options.firstInventoryError;
      if(error){ options.firstInventoryError=undefined; throw error; }
      return venue;
    },
    stop8:async()=>stop,stopRetirement:async()=>null,
    root:{attestPosition:async({contract:c,quantity})=>{
      rootCalls++;
      if(options.denyRoot)throw Error("OWNER_SIGNED_STOP8_ROOT_CERT_MISSING");
      return {
        schema:"disdex-h48-stop8-position-policy-evidence/v1" as const,
        policy:"H48_R4_RESIDENT_STOP8" as const,
        runtimeSha:SOURCE_SHA,planSha256:PLAN,
        positionId:c.positionId,logicalEntryTs:c.logicalEntryTs,logicalExitTs:c.logicalExitTs,
        quantity,certificateSha256:"c".repeat(64),
        validatedAt:now-100,expiresAt:now+60_000,
      };
    }},
    readEntryEvidence:async(ctx)=>{
      readCalls++;
      if(options.readFailure)throw Error("FIXTURE_READ_FAILED");
      if(options.missingReceipt)return undefined;
      const amounts=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
      const dd=initializeRunnerCumulativeDd({atMs:now,exactReleaseSha:SOURCE_SHA,proofId:"FIXTURE_NOT_SIGNED",accountEquityUsd:1000,externalNetFlowUsd:0,netMtmPnlUsd:amounts,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});
      const e:H48SizingDdReceipt={schema:"H48_SIZING_DD_CANDIDATE_V1",scope:"HYPE_TREND_LONG",accountScope:"ASTER_FUTURES",sourceSha:SOURCE_SHA,planSha256:PLAN,entryTs:ctx.entry.openTs,issuedAt:now-100,expiresAt:now+10000,accountObservedAt:now,proofId:dd.proofId,policyDigest:"d".repeat(64),dd,targetGross:1.5,equityUsd:1000,walletBalanceUsd:1000,referencePrice:110,normalized:{symbol:"HYPEUSDT",quantity:13.63,quantityText:"13.63",notional:1499.3,minQuantity:.01,maxQuantity:20000,stepSize:.01,minNotional:5},risk:risk(now,venue,options.hold)};
      return options.change?options.change(e):e;
    },
    sizingVerifier:options.missingVerifier?undefined:{assertVerified:async()=>{verifiedCalls++;if(options.denyVerifier)throw Error("FIXTURE_SIGNATURE_REJECTED");}},
    order:{submitPrepared:async()=>{handoffs++;
      assert.equal(state.pending?.stage,"PREPARED");
      return {status:"SUBMITTED_RECONCILIATION_REQUIRED" as const,
        clientOrderId:state.pending.clientOrderId,ordersAttempted:1 as const};
    }},
    now:()=>wallClock,
  });
  return {coordinator,getState:()=>state,getSaves:()=>saves,
    getRootCalls:()=>rootCalls,getHandoffs:()=>handoffs,getVerifiedCalls:()=>verifiedCalls,getReadCalls:()=>readCalls};
}
test("native coordinator checkpoints BASE-first H48 grid and prepares signed STOP8 entry before any order seam",async()=>{
  const x=fixture();
  const result=await x.coordinator.tick({...bars()});
  assert.equal(result.status,"ORDER_HANDOFF");
  assert.equal(result.orderOutcome?.status,"SUBMITTED_RECONCILIATION_REQUIRED");
  assert.equal(x.getRootCalls(),1);
  assert.equal(x.getHandoffs(),1);
  assert.equal(x.getSaves(),2);
  assert.equal(x.getState().mode,"ENTRY_PENDING");
  assert.equal(x.getState().pending?.phase,"ENTRY");
  assert.equal(x.getState().pending?.quantity,13.63);
  assert.equal(x.getVerifiedCalls(),1);
});
test("initial signed inventory budget deferral publishes a HOLD and leaves the same signal available for the next cycle",async()=>{
  const x=fixture({firstInventoryError:Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4300")});
  const before=structuredClone(x.getState());
  const decision=await x.coordinator.tick(bars());
  assert.equal(decision.status,"HOLD_PROTECTED");
  assert.equal(decision.reason,"H48_INITIAL_INVENTORY_DEFERRED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:4300");
  assert.equal(decision.orderAuthority,false);
  assert.deepEqual(x.getState(),before);
  assert.equal(x.getSaves(),0);
  assert.equal(x.getRootCalls(),0);
  assert.equal(x.getHandoffs(),0);
  assert.equal((await x.coordinator.tick(bars())).status,"ORDER_HANDOFF");
  assert.equal(x.getHandoffs(),1);
});
test("unknown initial inventory failure still fails closed",async()=>{
  const x=fixture({firstInventoryError:Error("FIXTURE_UNKNOWN_INVENTORY_FAILURE")});
  await assert.rejects(x.coordinator.tick(bars()),/H48_INITIAL_INVENTORY_READ_FAILED/);
  assert.equal(x.getSaves(),0);
  assert.equal(x.getRootCalls(),0);
  assert.equal(x.getHandoffs(),0);
});
test("the H48 launch SHA cannot substitute a carried DD state without the canonical binding",async()=>{
  const x=fixture({change:receipt=>({...receipt,dd:{...receipt.dd,releaseSha:"f".repeat(40)}})});
  const result=await x.coordinator.tick({...bars()});
  assert.equal(result.status,"HOLD_PROTECTED");
  assert.equal(result.reason,"H48_SHARED_DD_SOURCE_BINDING_UNVERIFIED");
  assert.equal(x.getVerifiedCalls(),1);
  assert.equal(x.getRootCalls(),0);
  assert.equal(x.getHandoffs(),0);
});

test("fresh signed venue evidence is checked against the clock after the GETs complete",async()=>{
  const x=fixture({now:E+2500,venueReadMs:1800});
  const result=await x.coordinator.tick(bars());
  assert.equal(result.status,"ORDER_HANDOFF");
  assert.equal(x.getHandoffs(),1);
});
test("GLOBAL HOLD or missing Root STOP8 signature cannot lead to native ENTRY execution",async()=>{
  const held=fixture({hold:true});
  const a=await held.coordinator.tick({...bars()});
  assert.equal(a.status,"HOLD_PROTECTED");
  assert.equal(held.getHandoffs(),0);
  assert.equal(held.getRootCalls(),0);
  const unsigned=fixture({denyRoot:true});
  await assert.rejects(unsigned.coordinator.tick({...bars()}),
    /OWNER_SIGNED_STOP8_ROOT_CERT_MISSING/);
  assert.equal(unsigned.getHandoffs(),0);
});
test("owned STOP8 keeps the due 48h EXIT available under HOLD with missing entry candles",async()=>{
  const now=E+48*H+1000;
  const state:H48ExecutionJournal={
    ...newH48ExecutionJournal(SOURCE_SHA),revision:3,mode:"OPEN",
    research:{schema:"disdex-h48-r4-wsig-research-sequence/v1",sourceSha:SOURCE_SHA,
      lastEvaluatedEntryTs:E+42*H,nextBaseEligibleTs:E+48*H},
    position:{contract,quantity:2,entryPrice:110,entryClientOrderId:entryId,observedAt:E+1500},
  };
  const stop={...makeH48Stop8Intent({
    sourceSha:SOURCE_SHA,planSha256:PLAN,
    positionId:contract.positionId,entryClientOrderId:entryId,
    entryPrice:110,quantity:2,tickSize:0.1,now:now-4000,
  }),stage:"CONFIRMED" as const,submittedAt:now-3000,confirmedAt:now-2000};
  const venue:H48SignedVenueSnapshot={source:"ASTER_SIGNED_READ_ONLY",observedAt:now,
    positions:[{symbol:"HYPEUSDT",quantity:2,entryPrice:110,markPrice:112,
      notionalUsd:224,unrealizedPnl:4,pnlPct:0.01,
      positionSide:"BOTH",leverage:5,updatedAt:now}],
    openOrders:[{symbol:"HYPEUSDT",clientOrderId:stop.stopClientOrderId,
      side:"SELL",type:"STOP_MARKET",status:"NEW",stopPrice:stop.stopPrice,
      reduceOnly:true,quantity:2,executedQuantity:0}],
  };
  const x=fixture({now,state,venue,stop,hold:true});
  const result=await x.coordinator.tick({
    entry:{openTs:E+48*H,open:112,observedAt:now-500},
    exitBoundary:{
    openTs:E+48*H,open:112,observedAt:now-500,
  }});
  assert.equal(result.status,"ORDER_HANDOFF");
  assert.equal(x.getHandoffs(),1);
  assert.equal(x.getState().mode,"EXIT_PENDING");
  assert.equal(x.getState().pending?.phase,"EXIT");
  assert.equal(x.getState().pending?.referencePrice,112);
  assert.equal(x.getReadCalls(),0);
  assert.equal(x.getVerifiedCalls(),0);
});
test("OPEN without signed resident STOP8 cannot execute time exit or enter fresh H48",async()=>{
  const now=E+48*H+1000;
  const state:H48ExecutionJournal={...newH48ExecutionJournal(SOURCE_SHA),
    revision:2,mode:"OPEN",research:{schema:"disdex-h48-r4-wsig-research-sequence/v1",
      sourceSha:SOURCE_SHA,lastEvaluatedEntryTs:E+42*H,nextBaseEligibleTs:E+48*H},
    position:{contract,quantity:2,entryPrice:110,entryClientOrderId:entryId,observedAt:E+1500}};
  const venue:H48SignedVenueSnapshot={source:"ASTER_SIGNED_READ_ONLY",observedAt:now,
    positions:[{symbol:"HYPEUSDT",quantity:2,entryPrice:110,markPrice:111,
      notionalUsd:222,pnlPct:0.01,unrealizedPnl:2,
      positionSide:"BOTH",leverage:5,updatedAt:now}],openOrders:[]};
  const x=fixture({now,state,venue});
  const result=await x.coordinator.tick({exitBoundary:{openTs:E+48*H,open:111,observedAt:now-100}});
  assert.equal(result.status,"HOLD_PROTECTED");
  assert.equal(x.getHandoffs(),0);
});

/** All authorization seams below are synthetic fixtures. No real order transport. */
const blockCases:[string,Parameters<typeof fixture>[0],RegExp][]=[
 ["missing receipt",{missingReceipt:true},/RECEIPT_REQUIRED/],
 ["missing verifier",{missingVerifier:true},/RECEIPT_REQUIRED/],
 ["failed read",{readFailure:true},/READ_FAILED/],
 ["unverified issuer",{denyVerifier:true},/AUTHENTICITY/],
 ["wrong release",{change:e=>({...e,sourceSha:"b".repeat(40)})},/PIN_INVALID/],
 ["wrong plan",{change:e=>({...e,planSha256:"b".repeat(64)})},/PIN_INVALID/],
 ["wrong entry clock",{change:e=>({...e,entryTs:e.entryTs-6*H})},/PIN_INVALID/],
 ["expired receipt",{change:e=>({...e,expiresAt:E})},/PIN_INVALID/],
 ["stale account",{change:e=>({...e,accountObservedAt:E-40000})},/PIN_INVALID/],
 ["cap is not a default",{change:e=>({...e,targetGross:undefined as unknown as number})},/TARGET_OR_REFERENCE/],
 ["target over cap",{change:e=>({...e,targetGross:1.51})},/TARGET_OR_REFERENCE/],
 ["reference mismatch",{change:e=>({...e,referencePrice:111})},/TARGET_OR_REFERENCE/],
 ["stale DD",{change:e=>({...e,dd:{...e.dd,updatedAt:e.dd.updatedAt-120001}})},/DD_STALE/],
 ["DD proof mismatch",{change:e=>({...e,proofId:"OTHER_FIXTURE"})},/DD_ACCOUNT_OR_LEDGER/],
 ["DD equity mismatch",{change:e=>({...e,dd:{...e.dd,accountEquityUsd:999}})},/DD_ACCOUNT_OR_LEDGER/],
 ["missing runner ledger",{change:e=>({...e,dd:{...e.dd,netMtmPnlUsd:{...e.dd.netMtmPnlUsd,FET:NaN}}})},/DD_ACCOUNT_OR_LEDGER/],
 ["HYPE maximum remains latched after recovery",{change:e=>({...e,dd:{...e.dd,runners:{...e.dd.runners,HYPE:{index:.95,peak:1,currentDd:.05,maximumDd:.31}}}})},/CUMULATIVE_MAX_DD_EXCEEDED/],
 ["malformed other runner index",{change:e=>({...e,dd:{...e.dd,runners:{...e.dd.runners,FET:{index:0,peak:1,currentDd:1,maximumDd:1}}}})},/RUNNER_LEDGER_STATE_INVALID/],
 ["rounded quantity too high",{change:e=>({...e,normalized:{...e.normalized,quantity:13.64,quantityText:"13.64",notional:1500.4}})},/QUANTITY_NOTIONAL_OR_STEP/],
 ["one step undersize",{change:e=>({...e,normalized:{...e.normalized,quantity:13.62,quantityText:"13.62",notional:1498.2}})},/QUANTITY_NOTIONAL_OR_STEP/],
 ["silent downsizing",{change:e=>({...e,normalized:{...e.normalized,quantity:1,quantityText:"1",notional:110}})},/QUANTITY_NOTIONAL_OR_STEP/],
 ["notional mismatch",{change:e=>({...e,normalized:{...e.normalized,notional:200}})},/QUANTITY_NOTIONAL_OR_STEP/],
 ["wallet denominator cap",{walletBalance:100,change:e=>({...e,walletBalanceUsd:100})},/EQUITY_OR_WALLET_CAP/],
 ["receipt adds non-USDT collateral",{change:e=>({...e,walletBalanceUsd:1050})},/SIGNED_USDT_WALLET_MISMATCH/],
 ["risk notional mismatch",{change:e=>({...e,risk:{...e.risk,requestedHypeNotionalUsd:200}})},/RISK_SNAPSHOT_OR_NOTIONAL/],
 ["risk venue mismatch",{change:e=>({...e,risk:{...e.risk,venue:{...e.risk.venue,observedAt:e.risk.venue.observedAt-1}}})},/RISK_SNAPSHOT_OR_NOTIONAL/],
 ["canonical-looking HOLD lacks exact Root authority",{hold:true,change:e=>({...e,risk:{...e.risk,killSwitch:{
   ...e.risk.killSwitch,operator:RUNNER_ORDER_PERMIT_HOLD_OPERATOR,reason:RUNNER_ORDER_PERMIT_HOLD_REASON,
 }}})},/CANONICAL_GLOBAL_HOLD_OR_KILL_UNVERIFIED/],
 ["existing portfolio DD hold preserved",{change:e=>({...e,risk:{...e.risk,ddState:{...e.risk.ddState,currentDrawdownPct:30}}})},/DD30_ENTRY_HOLD/],
 ["margin hold preserved",{change:e=>({...e,risk:{...e.risk,marginGuard:{...e.risk.marginGuard,ordersAllowed:false}}})},/MARGIN_GUARD/],
];
for(const [name,opts,why] of blockCases)test("entry fail closed: "+name,async()=>{
 const x=fixture(opts);
 const a=await x.coordinator.tick(bars());
 assert.equal(a.status,"HOLD_PROTECTED");assert.match(a.reason,why);
 assert.equal(x.getRootCalls(),0);assert.equal(x.getHandoffs(),0);
 assert.equal(x.getState().mode,"FLAT");assert.equal(x.getSaves(),1);
});
test("exact 30 percent HYPE maximum is within runner-only limit when all other checks pass",async()=>{
 const x=fixture({change:e=>({...e,dd:{...e.dd,runners:{...e.dd.runners,HYPE:{index:.7,peak:1,currentDd:.3,maximumDd:.3}}}})});
 assert.equal((await x.coordinator.tick(bars())).status,"ORDER_HANDOFF");
 assert.equal(x.getHandoffs(),1);
});
test("other runner maximum DD alone does not substitute for HYPE's",async()=>{
 const x=fixture({change:e=>({...e,dd:{...e.dd,runners:{...e.dd.runners,FET:{index:.65,peak:1,currentDd:.35,maximumDd:.35}}}})});
 assert.equal((await x.coordinator.tick(bars())).status,"ORDER_HANDOFF");
});
test("a valid receipt for a smaller allocation cannot substitute for the fixed 1.50x target",async()=>{
 const x=fixture({change:e=>({...e,targetGross:1.49,
   normalized:{...e.normalized,quantity:13.54,quantityText:"13.54",notional:1489.4},
   risk:{...e.risk,requestedHypeNotionalUsd:1489.4}})});
 const result=await x.coordinator.tick(bars());
 assert.equal(result.status,"HOLD_PROTECTED");
 assert.equal(result.reason,"H48_LIVE_TARGET_GROSS_MISMATCH");
 assert.equal(x.getRootCalls(),0);
 assert.equal(x.getHandoffs(),0);
});
test("cumulative DD continuity fixture cannot reset maximum on recovery",()=>{
 const amounts=Object.fromEntries(RUNNER_DD_IDS.map(k=>[k,0])) as RunnerDdAmounts;
 const obs=(atMs:number,equity:number,pnl:number)=>({atMs,exactReleaseSha:SOURCE_SHA,proofId:"FIXTURE_"+atMs,accountEquityUsd:equity,externalNetFlowUsd:0,netMtmPnlUsd:{...amounts,HYPE:pnl},provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED" as const});
 const initial=initializeRunnerCumulativeDd(obs(E,1000,0));
 const loss=advanceRunnerCumulativeDd(initial,obs(E+1,690,-310));
 const recover=advanceRunnerCumulativeDd(loss,obs(E+2,950,-50));
 assert.ok(recover.runners.HYPE.maximumDd>.30);
 assert.ok(recover.runners.HYPE.currentDd<.1);
});

test("legacy caller-provided quantity cannot reach Root even with fixture evidence",async()=>{
 const x=fixture();
 const result=await x.coordinator.tick({...bars(),requestedQuantity:2});
 assert.equal(result.status,"HOLD_PROTECTED");
 assert.equal(result.reason,"LEGACY_ENTRY_QUANTITY_FORBIDDEN");
 assert.equal(x.getRootCalls(),0);
 assert.equal(x.getHandoffs(),0);
});
