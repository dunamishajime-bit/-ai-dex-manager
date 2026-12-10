import test from "node:test";
import assert from "node:assert/strict";
import { readV4SettledQ102Stop } from "../lib/v12-v4-peer-account-mark";

const now=1740000000000+60000;
const sha="1".repeat(40);
const cid="q102-stop-0123456789abcdef012345";
const peer:Parameters<typeof readV4SettledQ102Stop>[0]["peer"]={kind:"Q102",programSha:sha,programShaSource:"STATE",
 service:{unit:"disdex-quality102-causal-v1@"+sha+".service",active:true,retiredV12:false,mainPid:100,observedAt:now-20},
 raw:{version:1,strategyId:"QUALITY102_CAUSAL_V1",mode:"LIVE",runtimeCommitSha:sha,
  position:{symbol:"DEMOUSDT",side:-1,quantity:37.25,entryTs:now-3*3600000,
   residentStop:{protected:true,readBackStatus:"VERIFIED",clientOrderId:cid,orderId:920001,
    symbol:"DEMOUSDT",side:"BUY",quantity:37.25,originalQuantity:37.25,stopPrice:1.2345,lastReconciledAt:now-60000}}}};
const proof={symbol:"DEMOUSDT",clientOrderId:cid,orderId:920001,side:"BUY",type:"MARKET",origType:"STOP_MARKET",
 status:"FILLED",positionSide:"BOTH",workingType:"MARK_PRICE",reduceOnly:true,origQty:"37.25",executedQty:"37.25",stopPrice:"1.2345",updateTime:now-59000};
function input():Parameters<typeof readV4SettledQ102Stop>[0]{return {now,soleOwner:{owner:"Q102",symbol:"DEMOUSDT",side:"SHORT",qty:37.25},
  peer:structuredClone(peer),readOrder:async(symbol:string,id:string)=>{assert.equal(symbol,"DEMOUSDT");assert.equal(id,cid);return proof;}};}
test("signed full Q102 close only explains the mismatch; does not change ownership",async()=>{
 const x=input(); const prior=structuredClone(x.peer);
 assert.equal(await readV4SettledQ102Stop(x),true);
 assert.deepEqual(x.peer,prior);
});
test("unknown, expired, partial, cross-order or unverified fills never defer the original error",async()=>{
 for(const change of [{status:"EXPIRED"},{executedQty:"9"},{origQty:"37.2"},{orderId:1},{side:"SELL"},
  {clientOrderId:"foreign"},{origType:"MARKET"},{type:"STOP_MARKET",origType:"MARKET"},{workingType:"CONTRACT_PRICE"},{positionSide:"LONG"},{reduceOnly:false},{updateTime:now-66*60000},{updateTime:now+1}]){
  const x=input();x.readOrder=async()=>({...proof,...change});
  assert.equal(await readV4SettledQ102Stop(x),false);
 }
 const x=input();x.readOrder=async()=>{throw Error("timeout");};
 assert.equal(await readV4SettledQ102Stop(x),false);
});
test("untrusted Q102 owner stops before any venue call",async()=>{
 const x=input(); x.peer.raw.runtimeCommitSha="0".repeat(40);
 x.readOrder=async()=>{assert.fail("must not get a venue call");};
 assert.equal(await readV4SettledQ102Stop(x),false);
});
