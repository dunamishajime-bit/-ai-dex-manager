import test from "node:test";
import assert from "node:assert/strict";
import fixture from "./fixtures/v12-v4-native-route-20261009.json";
import {adaptProductionCandidates} from "../lib/v12-v4-production-features";
import {createProductionState,planProductionEntry,applyProductionEvent} from "../lib/v12-v4-production-lifecycle";
import type {V4EntryFillProof} from "../lib/v12-v4-venue-fills";
import {reconcileV4EntryTrades,V4EntryTradeHistoryPending} from "../lib/v12-v4-venue-fills";
async function setup(){
 const candidate={...adaptProductionCandidates({...fixture,source:{...fixture.source,side:"SHORT",sourceEngine:"buildV12Signals"}}).candidates[0],requestedGross:.5};
 let state=createProductionState({equityUsd:1000,foreign:[],holdProtected:false});
 const event=await planProductionEntry(state,{candidate,ts:candidate.eligibleEntryTs,eventId:"reserve",referencePrice:100,minimumOrderNotionalUsd:5,
 quantityNormalizer:{normalizeMarketQuantity:async(_s:string,q:number,p:number)=>({quantity:q,quantityText:String(q),notional:q*p})} as any});
 state=applyProductionEvent(state,event);
 return {state,id:event.leg.id,ts:event.ts,symbol:candidate.symbol};
}
test("signed entry trades are idempotent across restart, with actual commissions and terminal proof",async()=>{
 const {state,id,ts,symbol}=await setup();
 const proof:V4EntryFillProof={order:{symbol,clientOrderId:"v12-v4-example",orderId:42,status:"FILLED",side:"SELL",quantity:5,executedQuantity:5,averagePrice:100,quoteQuantity:500},
 trades:[{symbol,id:7,orderId:42,side:"SELL",price:"100",qty:"2",commission:"0.2",commissionAsset:"USDT",time:ts},
 {symbol,id:8,orderId:42,side:"SELL",price:"100",qty:"3",commission:"0.3",commissionAsset:"USDT",time:ts}]};
 const next=reconcileV4EntryTrades(state,id,"v12-v4-example",proof,ts+1);
 assert.equal(next.legs[id].qty,5);assert.equal(next.legs[id].feesUsd,.5);assert.equal(next.legs[id].status,"OPEN");
 assert.deepEqual(reconcileV4EntryTrades(next,id,"v12-v4-example",proof,ts+2),next);
});
test("terminal ACK without complete trade history cannot release reservation",async()=>{
 const {state,id,ts,symbol}=await setup();
 const proof:V4EntryFillProof={order:{symbol,clientOrderId:"cid",orderId:42,status:"FILLED",side:"SELL",quantity:5,executedQuantity:5,averagePrice:100,quoteQuantity:500},
 trades:[{symbol,id:7,orderId:42,side:"SELL",price:"100",qty:"2",commission:"0.2",commissionAsset:"USDT",time:ts}]};
 assert.throws(()=>reconcileV4EntryTrades(state,id,"cid",proof,ts+1),V4EntryTradeHistoryPending);
 assert.throws(()=>reconcileV4EntryTrades(state,id,"cid",{...proof,order:{...proof.order,quoteQuantity:499}},ts+1),
  /TRADE_QUOTE_HISTORY_CONFLICT/);
 assert.equal(state.legs[id].qty,0);assert.equal(state.legs[id].reservationUsd,500);
});

test("signed fills larger than the venue's executed quantity are a conflict, not missing history",async()=>{
 const {state,id,ts,symbol}=await setup();
 const proof:V4EntryFillProof={order:{symbol,clientOrderId:"cid",orderId:42,status:"PARTIALLY_FILLED",side:"SELL",
  quantity:5,executedQuantity:2,averagePrice:100,quoteQuantity:200},
  trades:[{symbol,id:7,orderId:42,side:"SELL",price:"100",qty:"3",commission:"0",commissionAsset:"USDT",time:ts}]};
 assert.throws(()=>reconcileV4EntryTrades(state,id,"cid",proof,ts+1),/TRADE_HISTORY_QTY_CONFLICT/);
 assert.equal(state.legs[id].qty,0);
});
test("a trade belonging to another order never enters the V4 leg",async()=>{
 const {state,id,ts,symbol}=await setup();
 const proof:V4EntryFillProof={order:{symbol,clientOrderId:"cid",orderId:42,status:"PARTIALLY_FILLED",side:"SELL",quantity:5,executedQuantity:2,averagePrice:100,quoteQuantity:200},
 trades:[{symbol,id:7,orderId:43,side:"SELL",price:"100",qty:"2",commission:"0.2",commissionAsset:"USDT",time:ts}]};
 assert.throws(()=>reconcileV4EntryTrades(state,id,"cid",proof,ts+1),/TRADE_ORDER_IDENTITY/);
});

test("signed split fills reconcile when the order VWAP is rounded to its reported precision",async()=>{
 const {state,id,ts,symbol}=await setup();
 const proof:V4EntryFillProof={order:{symbol,clientOrderId:"cid",orderId:42,status:"FILLED",side:"SELL",
  quantity:3.24,executedQuantity:3.24,averagePrice:8.03725,averagePriceText:"8.03725",quoteQuantity:26.04068},
  trades:[
   {symbol,id:7,orderId:42,side:"SELL",price:"8.038",qty:"0.80",commission:"0",commissionAsset:"USDT",time:ts},
   {symbol,id:8,orderId:42,side:"SELL",price:"8.037",qty:"2.44",commission:"0",commissionAsset:"USDT",time:ts}
  ]};
 const next=reconcileV4EntryTrades(state,id,"cid",proof,ts+1);
 assert.ok(Math.abs(next.legs[id].qty-3.24)<1e-12);
 assert.equal(next.legs[id].status,"OPEN");
 assert.ok(Math.abs(next.legs[id].entryNotional-26.04068)<1e-12);
 assert.deepEqual(reconcileV4EntryTrades(next,id,"cid",proof,ts+2),next);
 for(const patch of [
  {averagePrice:8.03726,averagePriceText:"8.03726"},
  {averagePriceText:"8.03725000"},
  {averagePriceText:undefined},
  {quoteQuantity:26.04069},
 ]){
  assert.throws(()=>reconcileV4EntryTrades(state,id,"cid",{...proof,order:{...proof.order,...patch}},ts+1),
   /TRADE_QUOTE_HISTORY_CONFLICT/);
 }
 assert.equal(state.legs[id].qty,0);
});
