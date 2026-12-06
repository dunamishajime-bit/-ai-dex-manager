import { strict as assert } from "node:assert";
import { test } from "node:test";
import type { AccountLockHandle } from "../lib/disdex-account-order-lock";
import type { DirectTradeExecutor,DirectPosition,DirectOpenOrder } from "../lib/direct-trade-executor";
import {makeH48Stop8Intent,type H48Stop8Intent} from "../lib/hype-h48-resident-stop8";
import type {H48Stop8Retirement} from "../lib/hype-h48-stop8-retirement";
import { newH48ExecutionJournal,type H48ExecutionJournal } from "../lib/hype-h48-execution-journal";
import { createHypeH48TimeOnlyContract } from "../lib/hype-stable4-time-only-contract";
import { H48NativeReadOnlyMonitor } from "../lib/hype-h48-native-monitor";
import {projectH48ShadowObservation} from "../lib/hype-h48-shadow-projection";
import {makeH48ShadowWireTick,decodeH48ShadowDisplay} from "../lib/hype-h48-shadow-display";

const SHA="4786f600ae7bf86ffca948f1412956a9113cb20d",H=3600000;
const E=Date.UTC(2026,10,24,0);
function source(e=E) {
  const t=e-H;
  return {
    entry:{openTs:e,open:110,observedAt:e+500},
    hypeClosed:Array.from({length:25},(_,i)=>({
      openTs:t-(24-i)*H,close:i<=12?100+i*.25:103,
    })),
    btcClosed:Array.from({length:25},(_,i)=>({
      openTs:t-(24-i)*H,close:100+i*2/24,
    })),
  };
}
function fixture(params:{now?:number;journal?:H48ExecutionJournal;positions?:DirectPosition[];throwRead?:boolean;
  openOrders?:DirectOpenOrder[];
  stop8?:{planSha256:string;stop:H48Stop8Intent|null;retirement:H48Stop8Retirement|null};
}={}){
  const now=params.now??E+1000;
  let state=params.journal??newH48ExecutionJournal(SHA),writes=0,orderCalls=0;
  const store={
    load:async()=>JSON.parse(JSON.stringify(state)) as H48ExecutionJournal,
    save:async(_:H48ExecutionJournal,replacement:H48ExecutionJournal)=>{
      writes++;state=replacement;return replacement;
    },
  };
  const executor:Pick<DirectTradeExecutor,"getPositions"|"getOpenOrders"|"getAccountSnapshot"> & {executeMarket:()=>never}={
    getPositions:async()=>{if(params.throwRead)throw Error("HTTP502");return params.positions??[];},
    getOpenOrders:async()=>params.openOrders??[],
    getAccountSnapshot:async()=>({
      asset:"USDT",walletBalance:200,availableBalance:200,updatedAt:now,
    }),
    executeMarket:()=>{orderCalls++;throw Error("UNEXPECTED_REAL_ORDER")},
  };
  const leaseDoc={
    schema:"disdex-account-lock/v1" as const,accountScope:"ASTER_FUTURES",
    ownerId:"h48-monitor-test",leaseId:"writer",acquiredAt:now-100,
    expiresAt:now+30000,reservations:[],
  };
  const lease:AccountLockHandle={
    ownerId:leaseDoc.ownerId,leaseId:leaseDoc.leaseId,
    acquiredAt:leaseDoc.acquiredAt,renewalIntervalMs:1000,
    document:async()=>({...leaseDoc}),renew:async()=>({...leaseDoc}),
    reserve:async()=>{throw Error("TEST_RESERVATION_DISABLED")},
    releaseReservation:async()=>{},release:async()=>{},
  };
  const monitor=new H48NativeReadOnlyMonitor({runtimeSha:SHA,store,executor,lease,now:()=>now,
    ...(params.stop8?{protectedStop8:{
      planSha256:params.stop8.planSha256,
      stop8:async()=>params.stop8!.stop,
      stopRetirement:async()=>params.stop8!.retirement,
    }}:{}),
  });
  return {monitor,getState:()=>state,getWrites:()=>writes,getOrders:()=>orderCalls};
}

test("H48 monitor records research candidate at exact 6h open without executing an order",async()=>{
  const a=fixture();
  const result=await a.monitor.tick(source());
  assert.deepEqual(result,{
    status:"RESEARCH_RECORDED",reason:"RESEARCH_CANDIDATE",
    candidate:true,ordersSent:0,
  });
  assert.equal(projectH48ShadowObservation(a.getState(),result).reason,"H48_FORMAL_SIZING_DD_REQUIRED");
  assert.equal(a.getState().mode,"FLAT");
  assert.equal(a.getState().research.lastEvaluatedEntryTs,E);
  assert.equal(a.getState().research.nextBaseEligibleTs,E+48*H);
  assert.equal(a.getWrites(),1);
  assert.equal(a.getOrders(),0);
  await assert.rejects(a.monitor.tick(source()),/H48_SEQUENCE_MISSING_OR_REPEATED_GRID/);
});

test("H48 monitor requires authenticated account read before mutating journal",async()=>{
  const bad=fixture({throwRead:true});
  await assert.rejects(bad.monitor.tick(source()),/HTTP502/);
  assert.equal(bad.getWrites(),0);
  assert.equal(bad.getOrders(),0);
  const notFlat=fixture({positions:[{
    symbol:"HYPEUSDT",quantity:1,entryPrice:110,markPrice:112,
    unrealizedPnl:2,pnlPct:0.01,notionalUsd:112,positionSide:"BOTH",
    leverage:5,updatedAt:E+1000,
  }]});
  const result=await notFlat.monitor.tick(source());
  assert.equal(result.status,"HOLD");
  assert.equal(notFlat.getWrites(),0);
  assert.equal(notFlat.getOrders(),0);
});

test("H48 monitor observes exactly due 48h exit and refuses trading",async()=>{
  const contract=createHypeH48TimeOnlyContract({
    positionId:"H48|HYPEUSDT|"+E,sourceSha:SHA,logicalEntryTs:E,
  });
  const state:H48ExecutionJournal={
    ...newH48ExecutionJournal(SHA),revision:3,mode:"OPEN",
    research:{schema:"disdex-h48-r4-wsig-research-sequence/v1",sourceSha:SHA,
      lastEvaluatedEntryTs:E+42*H,nextBaseEligibleTs:E+48*H},
    position:{contract,quantity:2,entryPrice:110,
      entryClientOrderId:"h48e-"+"a".repeat(30),observedAt:E+1000},
  };
  const now=E+48*H+1000;
  const a=fixture({now,journal:state,positions:[{
    symbol:"HYPEUSDT",quantity:2,entryPrice:110,markPrice:114,
    unrealizedPnl:8,pnlPct:3.636,notionalUsd:228,
    positionSide:"BOTH",leverage:5,updatedAt:now,
  }]});
  const result=await a.monitor.tick({exitBoundary:{
    openTs:E+48*H,open:114,observedAt:now-500,
  }});
  assert.equal(result.status,"EXIT_DUE_NOT_AUTHORIZED");
  assert.equal(projectH48ShadowObservation(state,result).status,"HOLD");
  assert.equal(projectH48ShadowObservation(state,result).stop8Verified,false);
  assert.equal(a.getWrites(),0);
  assert.equal(a.getOrders(),0);
  assert.equal(a.getState().mode,"OPEN");
});

test("H48 monitor blocks missing H1 data and never skips an unobserved grid",async()=>{
  const a=fixture();
  const result=await a.monitor.tick({entry:{openTs:E,open:110,observedAt:E+500}});
  assert.equal(result.status,"HOLD");
  assert.equal(a.getWrites(),0);
  assert.equal(a.getOrders(),0);
});

test("H48 protected shadow monitor can observe 48h DUE with ONE owned STOP8 without placing/canceling orders",async()=>{
  const contract=createHypeH48TimeOnlyContract({
    positionId:"H48|HYPEUSDT|"+E,sourceSha:SHA,logicalEntryTs:E,
  });
  const now=E+48*H+1000,plan="a".repeat(64),entryId="h48e-"+"a".repeat(30);
  const j:H48ExecutionJournal={...newH48ExecutionJournal(SHA),
    revision:3,mode:"OPEN",
    research:{schema:"disdex-h48-r4-wsig-research-sequence/v1",
      sourceSha:SHA,lastEvaluatedEntryTs:E+42*H,nextBaseEligibleTs:E+48*H},
    position:{contract,quantity:2,entryPrice:110,entryClientOrderId:entryId,observedAt:E+1000},
  };
  const stop={...makeH48Stop8Intent({
    sourceSha:SHA,planSha256:plan,positionId:contract.positionId,
    entryClientOrderId:entryId,entryPrice:110,quantity:2,tickSize:0.1,now:now-3000,
  }),stage:"CONFIRMED" as const,submittedAt:now-2500,confirmedAt:now-2000};
  const position:DirectPosition={symbol:"HYPEUSDT",quantity:2,entryPrice:110,
    markPrice:112,unrealizedPnl:4,pnlPct:0.01,notionalUsd:224,
    positionSide:"BOTH",leverage:5,updatedAt:now};
  const openOrders:DirectOpenOrder[]=[{symbol:"HYPEUSDT",
    clientOrderId:stop.stopClientOrderId,type:"STOP_MARKET",
    side:"SELL",status:"NEW",reduceOnly:true,
    stopPrice:stop.stopPrice,quantity:2,executedQuantity:0}];
  const a=fixture({now,journal:j,positions:[position],openOrders,
    stop8:{planSha256:plan,stop,retirement:null}});
  const result=await a.monitor.tick({exitBoundary:{
    openTs:E+48*H,open:112,observedAt:now-500,
  }});
  assert.equal(result.status,"EXIT_DUE_NOT_AUTHORIZED");
  assert.equal(a.getWrites(),0);
  assert.equal(a.getOrders(),0);
  assert.equal(projectH48ShadowObservation(j,result).stop8Verified,true);
  assert.equal(projectH48ShadowObservation(j,result).exit?.requested,true);
  const missing=fixture({now,journal:j,positions:[position],openOrders,
    stop8:{planSha256:plan,stop:null,retirement:null}});
  const missingResult=await missing.monitor.tick({});
  assert.equal(missingResult.status,"HOLD");
  assert.equal(projectH48ShadowObservation(j,missingResult).stop8Verified,false);
  assert.equal(projectH48ShadowObservation(j,missingResult).position,undefined);
  assert.equal(projectH48ShadowObservation(j,missingResult).exit,undefined);
  const duplicate=fixture({now,journal:j,positions:[position],openOrders:[...openOrders,...openOrders],stop8:{planSha256:plan,stop,retirement:null}});
  const duplicateResult=await duplicate.monitor.tick({});
  assert.equal(duplicateResult.status,"HOLD");
  assert.equal(projectH48ShadowObservation(j,duplicateResult).stop8Verified,false);
  assert.equal(duplicate.getOrders(),0);
  assert.equal(missing.getOrders(),0);
});

test("protected OPEN grid checkpoint preserves current STOP8 observation in the HP wire contract",async()=>{
  const contract=createHypeH48TimeOnlyContract({
    positionId:"H48|HYPEUSDT|"+E,sourceSha:SHA,logicalEntryTs:E,
  });
  const grid=E+6*H,now=grid+1000,plan="a".repeat(64),entryId="h48e-"+"a".repeat(30);
  const j:H48ExecutionJournal={...newH48ExecutionJournal(SHA),
    revision:3,mode:"OPEN",
    research:{schema:"disdex-h48-r4-wsig-research-sequence/v1",
      sourceSha:SHA,lastEvaluatedEntryTs:E,nextBaseEligibleTs:E+48*H},
    position:{contract,quantity:2,entryPrice:110,entryClientOrderId:entryId,observedAt:E+1000},
  };
  const stop={...makeH48Stop8Intent({
    sourceSha:SHA,planSha256:plan,positionId:contract.positionId,
    entryClientOrderId:entryId,entryPrice:110,quantity:2,tickSize:0.1,now:E+2000,
  }),stage:"CONFIRMED" as const,submittedAt:E+2500,confirmedAt:E+3000};
  const position:DirectPosition={symbol:"HYPEUSDT",quantity:2,entryPrice:110,
    markPrice:112,unrealizedPnl:4,pnlPct:0.01,notionalUsd:224,
    positionSide:"BOTH",leverage:5,updatedAt:now};
  const openOrders:DirectOpenOrder[]=[{symbol:"HYPEUSDT",
    clientOrderId:stop.stopClientOrderId,type:"STOP_MARKET",
    side:"SELL",status:"NEW",reduceOnly:true,
    stopPrice:stop.stopPrice,quantity:2,executedQuantity:0}];
  const a=fixture({now,journal:j,positions:[position],openOrders,
    stop8:{planSha256:plan,stop,retirement:null}});
  const outcome=await a.monitor.tick(source(grid));
  assert.equal(outcome.status,"EXIT_NOT_DUE");
  assert.equal(outcome.reason,"BASE_WINDOW_SKIP");
  assert.equal(a.getWrites(),1);
  assert.equal(a.getState().mode,"OPEN");
  assert.equal(a.getState().research.lastEvaluatedEntryTs,grid);
  assert.equal(a.getState().research.nextBaseEligibleTs,E+48*H);
  assert.deepEqual(a.getState().position,j.position);
  assert.equal(a.getOrders(),0);
  const projection=projectH48ShadowObservation(j,outcome);
  assert.equal(projection.status,"OBSERVE");assert.equal(projection.stop8Verified,true);
  const wire=makeH48ShadowWireTick({sourceSha:SHA,asOf:now,formalCycle:"DD_STATE_REQUIRED",outcome,projection});
  const view=decodeH48ShadowDisplay(wire,{expectedSha:SHA,now,maxAgeMs:2000});
  assert.equal(view.status,"OBSERVE");
  assert.equal(view.protection,"REPORTED_VERIFIED");
  assert.equal(view.orderAuthority,false);assert.equal(view.formalDdVerified,false);
  const missing=fixture({now,journal:j,positions:[position],openOrders,
    stop8:{planSha256:plan,stop:null,retirement:null}});
  const held=await missing.monitor.tick(source(grid));
  assert.equal(held.status,"HOLD");
  assert.equal(missing.getWrites(),0);
  assert.equal(missing.getOrders(),0);
  const heldWire=makeH48ShadowWireTick({sourceSha:SHA,asOf:now,formalCycle:"DD_STATE_REQUIRED",
    outcome:held,projection:projectH48ShadowObservation(j,held)});
  const heldView=decodeH48ShadowDisplay(heldWire,{expectedSha:SHA,now,maxAgeMs:2000});
  assert.equal(heldView.status,"HOLD");assert.equal(heldView.protection,"UNKNOWN");
});
