/** Offline fabricated fixture only. No runner, credentials, adapter or venue requests. */
import test from "node:test";
import assert from "node:assert/strict";
import {HOUR,createProductionState,applyProductionEvent,planProductionEntry,replayProductionJournal,productionGross,type State} from "../lib/v12-v4-production-lifecycle";
import {evaluateV12V4Routes,type V12V4ShadowCandidate} from "../lib/v12-multilogic-v4-shadow";
import {reconcileV4ExitTrades} from "../lib/v12-v4-venue-exit";
const ts=200*HOUR;
const initial={equityUsd:1000,foreign:[],holdProtected:false};
const normalizer:any={normalizeMarketQuantity:async(_s:string,q:number,p:number)=>({quantity:q,quantityText:String(q),notional:q*p})};
function candidate(route:string,side:"LONG"|"SHORT",family:"RECOVERY_X"|"RECOVERY_Y_REVERSAL"):V12V4ShadowCandidate{
 const c=evaluateV12V4Routes({symbol:"ETHUSDT",sourceSide:"SHORT",sourceSignalTs:ts,age:2,volRatio:.5,er24:.5})[0];
 return {...c,symbol:"ETHUSDT",route,effectiveSide:side,family,requestedGross:.1};
}
function reserve(state:State,c:V12V4ShadowCandidate,id:string,observedAtMs:number){
 return planProductionEntry(state,{candidate:c,ts,eventId:id,observedAtMs,referencePrice:100,minimumOrderNotionalUsd:5,quantityNormalizer:normalizer,entryAtr:2});
}
test("GPT01 offline reversal cannot reserve through partial opposing close or incomplete trade proof",async()=>{
 const long=candidate("REC_X01_TIME_24H","LONG","RECOVERY_X");
 const reverse=candidate("REC_Y15_REV_D0_T3","SHORT","RECOVERY_Y_REVERSAL");
 let state=createProductionState(initial);
 const r=await reserve(state,long,"reserve-long",ts);
 const id=r.leg.id;
 state=applyProductionEvent(state,r);
 await assert.rejects(reserve(state,reverse,"reverse-pending",ts),/PREEMPT_CLOSE_FILL_REQUIRED/);
 state=applyProductionEvent(state,{type:"ENTRY_FILL",id,eventId:"fixture-entry",ts:ts+1,qty:1,price:100,feeUsd:0});
 state=applyProductionEvent(state,{type:"ENTRY_TERMINAL",id,eventId:"fixture-terminal",ts:ts+2});
 state=applyProductionEvent(state,{type:"EXIT_REQUEST",id,eventId:"fixture-close-request",ts:ts+3,qty:1});
 const order:any={symbol:"ETHUSDT",clientOrderId:"offline-fixture-close",orderId:51,side:"SELL",reduceOnly:true,quantity:1};
 const a={symbol:"ETHUSDT",id:1,orderId:51,side:"SELL",price:"99",qty:"0.4",commission:"0",commissionAsset:"USDT",time:ts+4};
 const b={symbol:"ETHUSDT",id:2,orderId:51,side:"SELL",price:"99",qty:"0.6",commission:"0",commissionAsset:"USDT",time:ts+6};
 const full={...order,status:"FILLED",executedQuantity:1,averagePrice:99,quoteQuantity:99};
 assert.throws(()=>reconcileV4ExitTrades(state,id,order.clientOrderId,full,[],ts+5,ts+5),/HISTORY_INCOMPLETE/);
 assert.equal(state.legs[id].qty,1);
 state=reconcileV4ExitTrades(state,id,order.clientOrderId,{...order,status:"PARTIALLY_FILLED",executedQuantity:.4,averagePrice:99,quoteQuantity:39.6},[a],ts+5,ts+5).state;
 assert.equal(state.legs[id].status,"PENDING_EXIT");
 assert.equal(state.legs[id].qty,.6);
 await assert.rejects(reserve(state,reverse,"reverse-partial",ts+5),/PREEMPT_CLOSE_FILL_REQUIRED/);
 state=reconcileV4ExitTrades(state,id,order.clientOrderId,full,[a,b],ts+7,ts+7).state;
 assert.equal(state.legs[id].status,"CLOSED");
 assert.equal(state.legs[id].qty,0);
 assert.equal(productionGross(state).v12,0);
 assert.deepEqual(replayProductionJournal(initial,state.journal),state);
 const plan=await reserve(state,reverse,"reverse-after-reconciled-close",ts+8);
 assert.equal(plan.leg.status,"PENDING_ENTRY");
 assert.equal(plan.leg.qty,0);
 assert.equal(state.legs[id].status,"CLOSED");
});
test("GPT01 offline reverse cannot reserve through a foreign symbol owner",async()=>{
 const state=createProductionState({...initial,foreign:[{owner:"Q102",symbol:"ETHUSDT",side:"LONG",qty:1,gross:.1,pendingGross:0,crypto:true}]});
 const reverse=candidate("REC_Y15_REV_D0_T3","SHORT","RECOVERY_Y_REVERSAL");
 await assert.rejects(reserve(state,reverse,"reverse-foreign",ts),/FOREIGN_SYMBOL_OWNERSHIP/);
 assert.equal(state.foreign.length,1);
 assert.equal(Object.keys(state.legs).length,0);
});
