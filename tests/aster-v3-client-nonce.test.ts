import test from "node:test";
import assert from "node:assert/strict";
import { AsterV3Client, AsterApiError } from "../lib/aster-v3-client";
const testKey = ("0x"+"11".repeat(32)) as `0x${string}`; // PUBLIC SYNTHETIC KEY, NEVER FUND
const user = "0x"+"22".repeat(20);
test("same signer across clients has unique nonces at one wall-clock instant", async()=>{
 const saved=Date.now; const nonces:string[]=[]; const fixed=saved(); Date.now=()=>fixed;
 try {
  const clients=Array.from({length:16},()=>new AsterV3Client({privateKey:testKey,userAddress:user,
   fetchImpl:async input=>{nonces.push(new URL(String(input)).searchParams.get("nonce")!);return new Response("[]");}}));
  await Promise.all(clients.map(c=>c.getBalances()));
  assert.equal(new Set(nonces).size,16);
 } finally {Date.now=saved;}
});
test("nonce-rejected signed GET is re-signed and retried within bound",async()=>{
 const nonces:string[]=[];
 const c=new AsterV3Client({privateKey:testKey,userAddress:user,readOnlyRateLimitMaxRetries:2,
  fetchImpl:async input=>{nonces.push(new URL(String(input)).searchParams.get("nonce")!);
   return nonces.length===1?new Response('{"code":-1022,"msg":"Nonce used"}',{status:400}):new Response("[]");}});
 await c.getBalances();
 assert.equal(nonces.length,2);assert.notEqual(nonces[0],nonces[1]);
});
test("nonce-rejected signed GET stops after configured retries",async()=>{
 let calls=0;
 const c=new AsterV3Client({privateKey:testKey,userAddress:user,readOnlyRateLimitMaxRetries:2,
 fetchImpl:async()=>{calls++;return new Response('{"code":-1022,"msg":"Nonce used"}',{status:400});}});
 await assert.rejects(c.getBalances(),(e:unknown)=>e instanceof AsterApiError);
 assert.equal(calls,3);
});
test("nonce error never causes POST or DELETE retransmission",async()=>{
 for(const method of ["POST","DELETE"] as const){
  let calls=0;
  const c=new AsterV3Client({privateKey:testKey,userAddress:user,readOnlyRateLimitMaxRetries:3,
   fetchImpl:async()=>{calls++;return new Response('{"code":-1022,"msg":"Nonce used"}',{status:400});}});
  await assert.rejects((c as any).request({method,path:"/fapi/v3/order",signed:true,orderMutation:true}),
   (e:unknown)=>e instanceof AsterApiError);
  assert.equal(calls,1);
 }
});
test("nonce recovery does not retry unsigned requests or HTTP 418",async()=>{
 for(const signed of [false,true]){
  let calls=0;
  const c=new AsterV3Client({privateKey:testKey,userAddress:user,readOnlyRateLimitMaxRetries:3,
   fetchImpl:async()=>{calls++;return new Response('{"msg":"Nonce used"}',{status:signed?418:400});}});
  await assert.rejects((c as any).request({method:"GET",path:"/fapi/v3/balance",signed}));
  assert.equal(calls,1);
 }
});

test("one transient local signer lock error recovers a signed GET before sending it", async () => {
 let signatures = 0;
 let sends = 0;
 const client = new AsterV3Client({privateKey:testKey,userAddress:user,
  fetchImpl:async () => { sends++; return new Response("[]"); }});
 const internals = client as unknown as {signParams: (params: Record<string, unknown>) => Promise<unknown>};
 const sign = internals.signParams.bind(client);
 internals.signParams = async (params) => {
  signatures++;
  if (signatures === 1) throw new Error("ASTER_NONCE_LOCK_BUSY");
  return sign(params);
 };
 await client.getBalances();
 assert.equal(signatures, 2);
 assert.equal(sends, 1);
});

test("local signer lock retry remains bounded and order methods never retry or send", async () => {
 for (const method of ["GET", "POST", "DELETE"] as const) {
  let signatures = 0;
  let sends = 0;
  const client = new AsterV3Client({privateKey:testKey,userAddress:user,
   fetchImpl:async () => { sends++; return new Response("[]"); }});
  const internals = client as unknown as {
   signParams: () => Promise<unknown>;
   request: (input:{method:typeof method;path:string;signed:boolean;orderMutation:boolean}) => Promise<unknown>;
  };
  internals.signParams = async () => { signatures++; throw new Error("ASTER_NONCE_LOCK_BUSY"); };
  await assert.rejects(internals.request({method,path:"/fapi/v3/order",signed:true,orderMutation:method!=="GET"}),
   {message:"ASTER_NONCE_LOCK_BUSY"});
  assert.equal(signatures, method === "GET" ? 2 : 1);
  assert.equal(sends, 0);
 }
});
