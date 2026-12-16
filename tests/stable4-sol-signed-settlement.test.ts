import test from "node:test";
import assert from "node:assert/strict";
import {parseStable4ManualCloseProofs,verifyStable4ManualClose,type Stable4ManualCloseProof} from "../lib/stable4-live-manual-close";
import {createProductionState} from "../lib/v12-v4-production-lifecycle";
import {reconcileV4ExternalFlatClose} from "../lib/v12-v4-venue-exit";
import type {V4ExecutionDocument} from "../lib/v12-v4-execution-store";

const symbol="SOLUSDT",baseline={schema:"stable4-live-baseline/v1",atMs:1000,releaseSha:"a".repeat(40),equityUsd:100,ownerGoalId:"22222222-2222-4222-8222-222222222222"} as const;
const entry={symbol,id:"90071992547409930",orderId:"90071992547409931",side:"SELL",positionSide:"BOTH",
 qty:"1",price:"30",commission:"0.012",commissionAsset:"USDT",time:1300} as const;
const closing=[
 ["90071992547409932","0.1","28","0.00112"],["90071992547409933","0.2","29","0.00232"],["90071992547409934","0.7","30","0.0084"],
].map(([id,qty,price,commission])=>({symbol,id,orderId:"90071992547409935",side:"BUY" as const,positionSide:"BOTH" as const,
 qty,price,commission,commissionAsset:"USDT",time:1700}));
const closeOrder={symbol,orderId:closing[0].orderId,clientOrderId:"owner-sol-close",side:"BUY" as const,
 positionSide:"BOTH" as const,type:"MARKET",status:"FILLED",reduceOnly:true,closePosition:false,executedQty:"1",avgPrice:"29.60"};

test("shared DD binds all three signed fills of the same close to V4",()=>{
 const proof:Stable4ManualCloseProof={schema:"stable4-dd-owner-manual-close/v1",baselineAt:1000,runner:"V4",symbol,
  orderId:closeOrder.orderId,clientOrderId:closeOrder.clientOrderId,fillId:closing[0].id,atMs:1700,
  side:"BUY",quantity:1,price:29.6,reconciliationRunId:"1",
  fills:closing.map(f=>({fillId:f.id,atMs:f.time,quantity:Number(f.qty),price:Number(f.price)}))};
 assert.deepEqual(parseStable4ManualCloseProofs(proof,baseline),[proof]);
 assert.equal(verifyStable4ManualClose(proof,closeOrder,closing).runner,"V4");
 assert.throws(()=>verifyStable4ManualClose(proof,closeOrder,closing.slice(0,-1)),/MANUAL_CLOSE_PROOF_INVALID/);
 assert.throws(()=>verifyStable4ManualClose(proof,closeOrder,[closing[0],closing[0],closing[2]]),/MANUAL_CLOSE_PROOF_INVALID/);
 assert.throws(()=>verifyStable4ManualClose(proof,{...closeOrder,reduceOnly:false},closing),/MANUAL_CLOSE_PROOF_INVALID/);
});

test("native V4 journals each SOL fill and retains the already-terminal resident STOP intent",()=>{
 const state=createProductionState({equityUsd:100,foreign:[],holdProtected:false});
 const legId="sol-test",stopId="sol-stop";
 const stopIntent={action:"STOP",stage:"TERMINAL",legId,clientOrderId:stopId,venueOrderId:"90071992547409936"};
 const old={schema:2,revision:1,releaseSha:baseline.releaseSha,state:{...state,legs:{[legId]:{
  id:legId,candidate:{symbol,route:"REC_X10",effectiveSide:"SHORT"},status:"OPEN",qty:1,reservationUsd:0,
  exitRemainingQty:0,entryNotional:30,entryTs:1200,feesUsd:.012,realizedUsd:0,fundingUsd:0,
 }}},intents:{entry:{action:"ENTRY",stage:"TERMINAL",legId,venueOrderId:entry.orderId},[stopId]:stopIntent},
 protections:{[legId]:{legId,phase:"STOP_CONFIRMED",stopClientOrderId:stopId,protectedQty:1,updatedAt:1300}}} as unknown as V4ExecutionDocument;
 const stop={symbol,side:"BUY" as const,type:"STOP_MARKET",status:"EXPIRED",reduceOnly:true,
  origQty:"1",executedQty:"0",orderId:stopIntent.venueOrderId,clientOrderId:stopId};
 const witness={positions:[],openOrders:[],pendingCount:0,stop,trades:[entry,...closing],funding:[],observedAt:2000,closeOrder};
 const next=reconcileV4ExternalFlatClose(old,witness);
 assert.equal(next.state.legs[legId].status,"CLOSED");
 assert.equal(next.state.legs[legId].qty,0);
 assert.equal(next.protections[legId].phase,"CLOSED");
 assert.deepEqual(next.intents[stopId],old.intents[stopId]);
 assert.ok(Math.abs(next.state.legs[legId].realizedUsd-.4)<1e-9);
 assert.deepEqual(next.state.journal.filter(e=>e.type==="EXIT_FILL").map(e=>e.eventId),
  closing.map(f=>"venue-exit:"+symbol+":"+f.id));
 assert.throws(()=>reconcileV4ExternalFlatClose(old,{...witness,trades:[entry,...closing.slice(0,-1)]}),
  /V4_EXTERNAL_CLOSE_TRADE_OWNERSHIP_MISMATCH/);
 assert.throws(()=>reconcileV4ExternalFlatClose(old,{...witness,stop:{...stop,executedQty:".1"}}),
  /V4_EXTERNAL_CLOSE_STOP_OR_ENTRY_NOT_ATTESTED/);
});
