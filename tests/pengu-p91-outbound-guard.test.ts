import {strict as assert} from "node:assert";
import test from "node:test";
import {createPenguP91OutboundGuard} from "../lib/pengu-p91-outbound-guard";
const url="https://example.invalid/fapi/v3/order";
const order={method:"POST",body:"symbol=PENGUUSDT&side=SELL&type=MARKET&reduceOnly=false&newClientOrderId=p91-123"};
test("P91 outbound guard rejects an entry that becomes stale while an executor is waiting",async()=>{
 let now=10,calls=0;
 const guard=createPenguP91OutboundGuard(async()=>{calls++;return new Response("{}");});
 await assert.rejects(guard.run({id:"p91-123",valid:async()=>now<=15},async()=>{
  now=16; await guard.fetch(url,order);
 }),/P91_OUTBOUND_ENTRY_BLOCKED/);
 assert.equal(calls,0);
});
test("fresh matching P91 dispatches once, changed identity never dispatches, unscoped GET is unchanged",async()=>{
 let calls=0;
 const guard=createPenguP91OutboundGuard(async()=>{calls++;return new Response("{}");});
 await guard.run({id:"p91-123",valid:async()=>true},()=>guard.fetch(url,order));
 assert.equal(calls,1);
 await assert.rejects(guard.run({id:"different",valid:async()=>true},()=>guard.fetch(url,order)),/P91_OUTBOUND_ENTRY_BLOCKED/);
 assert.equal(calls,1);
 await guard.fetch(url,{method:"GET"});
 assert.equal(calls,2);
});
