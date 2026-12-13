import test from "node:test";
import assert from "node:assert/strict";
import {createProductionState} from "../lib/v12-v4-production-lifecycle";
import {verifyV4ResidentStops} from "../lib/v12-v4-resident-stop-owners";
import {attestV4HypeCertificateWithRetry,verifyV4NativeHypePeerStop} from "../lib/v12-v4-hype-native-peer";
import type {V4PeerSource} from "../lib/v12-v4-peer-state-owners";
import {makeH48Stop8Intent} from "../lib/hype-h48-resident-stop8";

test("V4 revalidates a temporarily mismatched HYPE issuance receipt before accepting a peer",async()=>{
 const events:string[]=[];
 await attestV4HypeCertificateWithRetry(async()=>{
  events.push("verify");
  if(events.length===1)throw Error("H48_STOP8_ROOT_GRANT_INVALID:IMMUTABLE_RECEIPT_NOT_ATTESTED");
 },async()=>{events.push("wait");});
 assert.deepEqual(events,["verify","wait","verify"]);
});

test("V4 rejects persistent receipt errors and does not retry invalid signatures",async()=>{
 let checks=0;
 let waited=0;
 const pause=async(ms:number)=>{waited+=ms;};
 await assert.rejects(attestV4HypeCertificateWithRetry(async()=>{
  checks++;
  throw Error("H48_STOP8_ROOT_GRANT_INVALID:IMMUTABLE_RECEIPT_NOT_ATTESTED");
 },pause),/IMMUTABLE_RECEIPT_NOT_ATTESTED/);
 assert.equal(checks,21);
 assert.equal(waited,5_000);
 await assert.rejects(attestV4HypeCertificateWithRetry(async()=>{
  throw Error("H48_STOP8_ROOT_GRANT_INVALID:OWNER_TOKEN_SIGNATURE");
 },pause),/OWNER_TOKEN_SIGNATURE/);
 assert.equal(waited,5_000);
});
test("two overlapping same-symbol virtual legs each own exact venue STOP quantity",()=>{
 const state=createProductionState({equityUsd:1000,foreign:[],holdProtected:false}) as any;
 state.legs={
  l1:{id:"l1",qty:2,candidate:{symbol:"ADAUSDT",effectiveSide:"LONG"},status:"OPEN"},
  l2:{id:"l2",qty:3,candidate:{symbol:"ADAUSDT",effectiveSide:"LONG"},status:"OPEN"},
 };
 const intents:any={
  cid1:{legId:"l1",action:"STOP",stage:"ACKNOWLEDGED",clientOrderId:"cid1",command:{price:0.92}},
  cid2:{legId:"l2",action:"STOP",stage:"ACKNOWLEDGED",clientOrderId:"cid2",command:{price:0.91}},
 };
 const orders:any=[
  {symbol:"ADAUSDT",clientOrderId:"cid1",status:"NEW",type:"STOP_MARKET",
   reduceOnly:true,side:"SELL",origQty:"2",executedQty:"0",stopPrice:"0.92"},
  {symbol:"ADAUSDT",clientOrderId:"cid2",status:"NEW",type:"STOP_MARKET",
   reduceOnly:true,side:"SELL",origQty:"3",executedQty:"0",stopPrice:"0.91"},
 ];
 assert.deepEqual(verifyV4ResidentStops(state,intents,orders),
  {verifiedLegs:2,uniqueStopOrders:2,ready:true});
 assert.throws(()=>verifyV4ResidentStops(state,intents,[orders[0]]),/OWNER_MISSING/);
 assert.throws(()=>verifyV4ResidentStops(state,intents,
  [orders[0],{...orders[1],origQty:"1"}]),/QUANTITY_MISMATCH/);
 assert.throws(()=>verifyV4ResidentStops(state,intents,[...orders,
  {...orders[0],clientOrderId:"unknown"}]),/UNATTRIBUTED_RESIDENT_STOP/);
 assert.throws(()=>verifyV4ResidentStops(state,intents,[orders[0],
  {...orders[1],reduceOnly:false}]),/IDENTITY_INVALID/);
 // Restart verification must preserve the normalized, durably submitted trigger.
 for(const stopPrice of ["0.5","0","NaN",undefined]){
  assert.throws(()=>verifyV4ResidentStops(state,intents,
   [orders[0],{...orders[1],stopPrice}]),/STOP_TRIGGER_MISMATCH/);
 }
 assert.throws(()=>verifyV4ResidentStops(state,
  {...intents,cid2:{...intents.cid2,command:undefined}},orders),/STOP_TRIGGER_MISMATCH/);
});

test("native HYPE peer owns exactly the signed STOP8 with current quantity and trigger",()=>{
 const sourceSha="a".repeat(40),planSha256="b".repeat(64),now=Date.UTC(2026,10,24);
 const stop={...makeH48Stop8Intent({sourceSha,planSha256,positionId:"H48|HYPEUSDT|"+now,
   entryClientOrderId:"h48e-"+"3".repeat(30),entryPrice:10,quantity:2,tickSize:.01,now}),
   stage:"CONFIRMED" as const,submittedAt:now+1,confirmedAt:now+2};
 const peer:V4PeerSource={kind:"HYPE_LONG",programSha:sourceSha,raw:{},
   nativeHype:{planSha256,tickCompletedAt:now+3,stop}};
 const order={symbol:"HYPEUSDT",clientOrderId:stop.stopClientOrderId,status:"NEW",type:"STOP_MARKET",
   reduceOnly:true,side:"SELL" as const,origQty:"2",executedQty:"0",stopPrice:String(stop.stopPrice)};
 assert.doesNotThrow(()=>verifyV4NativeHypePeerStop([peer],[order]));
 for(const orders of [[],[order,order],[{...order,origQty:"1"}],
   [{...order,stopPrice:"8"}],[{...order,reduceOnly:false}]]){
  assert.throws(()=>verifyV4NativeHypePeerStop([peer],orders),/SIGNED_RESIDENT_STOP_MISMATCH/);
 }
 assert.throws(()=>verifyV4NativeHypePeerStop(
   [{...peer,nativeHype:{...peer.nativeHype!,stop:null}}],[order]),/ORPHANED_NATIVE_STOP/);
});
