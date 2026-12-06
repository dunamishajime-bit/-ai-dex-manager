import test from 'node:test';import assert from 'node:assert/strict';
import {assertV4CertifiedOrder} from '../lib/v12-v4-certified-gates';
import {STABLE4_V4_ADMISSION_CAPS as caps} from '../lib/v12-v4-production-lifecycle';
const sha='a'.repeat(40),id='ETHUSDT:R21_OLD24:SHORT:1800000000000';
const command:any={legId:id,action:'STOP',sequence:0,symbol:'ETHUSDT',positionSide:'SHORT',quantity:1,price:108,signalTs:1800000000000};
const owned:any={releaseSha:sha,state:{legs:{[id]:{qty:2,status:'OPEN',candidate:{symbol:'ETHUSDT',effectiveSide:'SHORT',route:'R21_OLD24'}}}}};
test('owned R21 STOP and reduce-only exits survive absent entry certification',async()=>{
 for(const action of ['STOP','EXIT']){
  assert.deepEqual(await assertV4CertifiedOrder(sha,{...command,action},owned),{authorizedReduction:true});
 }
 await assert.rejects(()=>assertV4CertifiedOrder(sha,{...command,action:'ENTRY'},owned),/R21_EXACT_NEW_ROUTE_ORDER_CERT_REQUIRED/);
});
test('R21 protections reject missing ownership, wrong release, side, symbol and excess quantity',async()=>{
 await assert.rejects(()=>assertV4CertifiedOrder(sha,command),/SIGNED_V4_OWNERSHIP/);
 await assert.rejects(()=>assertV4CertifiedOrder(sha,command,{...owned,releaseSha:'b'.repeat(40)}),/SIGNED_V4_OWNERSHIP/);
 for(const change of [{quantity:3},{symbol:'BTCUSDT'},{positionSide:'LONG'}]){
  await assert.rejects(()=>assertV4CertifiedOrder(sha,{...command,...change},owned),/OWNER_OR_QUANTITY_MISMATCH/);
 }
});
test('lifecycle admission uses the adopted portfolio and V4 aggregate limits',()=>{
 assert.deepEqual(caps,{v12:2,crypto:3,total:4.25,recovery:2});
});
