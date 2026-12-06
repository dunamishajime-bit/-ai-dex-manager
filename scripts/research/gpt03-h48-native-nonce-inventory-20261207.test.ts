/** Offline integration fixture. Requires the shared-nonce Aster client from
 * master e4fcaa0a or its reviewed successor. Run in an isolated test process
 * with no live credentials, real HTTP transport or shared-state configuration.
 * This fixture never proves Linux cross-process storage or venue acceptance.
 */
import {strict as assert} from "node:assert";
import {test} from "node:test";
import {AsterV3Client} from "../../lib/aster-v3-client";
import {AsterDirectTradeExecutor} from "../../lib/direct-trade-executor";
import {readAuthenticatedH48Inventory} from "../../lib/hype-h48-authenticated-readback";
import type {AccountLockHandle,AccountLockDocument} from "../../lib/disdex-account-order-lock";

const key=("0x"+"11".repeat(32)) as `0x${string}`; // public synthetic fixture; never fund
const user="0x"+"22".repeat(20);
const makeLease=():AccountLockHandle=>{
  const acquiredAt=Date.now()-1000;
  const doc:AccountLockDocument={schema:"disdex-account-lock/v1",accountScope:"ASTER_FUTURES",
    ownerId:"FIXTURE_ONLY",leaseId:"FIXTURE_LEASE",acquiredAt,expiresAt:acquiredAt+120000,reservations:[]};
  const deny=async():Promise<never>=>{throw Error("FIXTURE_LEASE_MUTATION_FORBIDDEN");};
  return {ownerId:doc.ownerId,leaseId:doc.leaseId,acquiredAt,renewalIntervalMs:1000,
    document:async()=>({...doc}),renew:deny,reserve:deny,releaseReservation:deny,release:deny};
};
function fixture(rejectAll=false){
  // A caller must not point an offline fixture at shared production files.
  for(const k of ["DISDEX_ASTER_NONCE_STATE_DIR","DISDEX_ACCOUNT_LOCK_PATH","DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH"])
    assert.ok(!process.env[k]?.trim(),"FIXTURE_SHARED_STATE_CONFIG_FORBIDDEN");
  const nonces:string[]=[];
  const paths:string[]=[];
  let first=true;
  const fetchImpl:typeof fetch=async(input,init)=>{
    const url=new URL(String(input));
    assert.equal(init?.method,"GET","No mutation may reach this fixture");
    paths.push(url.pathname);
    if(url.pathname==="/fapi/v3/time")return Response.json({serverTime:Date.now()});
    const nonce=url.searchParams.get("nonce");
    assert.ok(nonce&&/^\d+$/.test(nonce));
    nonces.push(nonce);
    if(rejectAll||first){first=false;return new Response('{"msg":"Nonce used"}',{status:400});}
    if(url.pathname==="/fapi/v3/positionRisk"||url.pathname==="/fapi/v3/openOrders")return Response.json([]);
    if(url.pathname==="/fapi/v3/balance")return Response.json([{asset:"USDT",balance:"1000",availableBalance:"1000"}]);
    throw Error("UNEXPECTED_FIXTURE_ENDPOINT");
  };
  const client=()=>new AsterV3Client({privateKey:key,userAddress:user,fetchImpl,
    readOnlyRateLimitMaxRetries:2});
  return {nonces,paths,client};
}
test("Native inventory through exact master client: signed GET nonce retry, two clients, no mutation",async()=>{
  const f=fixture();
  for(let i=0;i<2;i++){
    const a=await readAuthenticatedH48Inventory({executor:new AsterDirectTradeExecutor(f.client()),lease:makeLease()});
    assert.equal(a.source,"ASTER_SIGNED_READ_ONLY");
    assert.deepEqual(a.positions,[]);assert.deepEqual(a.openOrders,[]);
  }
  assert.equal(f.nonces.length,7);
  assert.equal(new Set(f.nonces).size,7);
  assert.equal(f.paths.length,9);
  assert.equal(f.paths[0],"/fapi/v3/positionRisk");
  assert.equal(f.paths[1],"/fapi/v3/positionRisk");
});
test("Native inventory refuses partial data when signed GET nonce retries exhaust",async()=>{
  const f=fixture(true);
  await assert.rejects(readAuthenticatedH48Inventory({executor:new AsterDirectTradeExecutor(f.client()),lease:makeLease()}),/Nonce used/i);
  assert.equal(f.paths.length,3);
  assert.ok(f.paths.every(p=>p==="/fapi/v3/positionRisk"));
  assert.equal(new Set(f.nonces).size,3);
});
