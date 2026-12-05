import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,writeFile,readFile,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {prepareStable4SignedOrder,Stable4PreOrderRejection,isNewExposureOrder} from '../lib/stable4-live-preorder-dd';
test('a rejected entry has a typed local rejection and never creates an intent',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-wire-'));try{
  const env={DISDEX_STABLE4_DD_PREORDER_REQUIRED:'true',DISDEX_STABLE4_DD_RUNNER:'V4',DISDEX_RELEASE_SHA:'a'.repeat(40),DISDEX_STABLE4_DD_STATE_PATH:join(dir,'missing'),DISDEX_STABLE4_INTENT_PATH:join(dir,'intents')};
  await assert.rejects(prepareStable4SignedOrder('POST','/fapi/v3/order',{symbol:'BTCUSDT',side:'BUY',newClientOrderId:'entry'},env),(error:unknown)=>typeof Stable4PreOrderRejection==='function'&&error instanceof Stable4PreOrderRejection);
  await assert.rejects(readFile(join(dir,'intents')),{code:'ENOENT'});
 }finally{await rm(dir,{recursive:true,force:true});}
});
test('batch protection requires every child order to reduce exposure',()=>{
 const close={symbol:'BTCUSDT',side:'SELL',reduceOnly:'true'};
 assert.equal(isNewExposureOrder('POST','/fapi/v3/batchOrders',{batchOrders:JSON.stringify([close])}),false);
 assert.equal(isNewExposureOrder('POST','/fapi/v3/batchOrders',{reduceOnly:true,batchOrders:JSON.stringify([close,{...close,reduceOnly:false}])}),true);
 assert.equal(isNewExposureOrder('POST','/fapi/v3/batchOrders',{batchOrders:'invalid'}),true);
});
test('a protective reduce-only exit is not obstructed by a missing DD snapshot',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-exit-'));try{
  const env={DISDEX_STABLE4_DD_PREORDER_REQUIRED:'true',DISDEX_STABLE4_DD_RUNNER:'V4',DISDEX_RELEASE_SHA:'a'.repeat(40),DISDEX_STABLE4_DD_STATE_PATH:join(dir,'missing'),DISDEX_STABLE4_INTENT_PATH:join(dir,'intents')};
  await prepareStable4SignedOrder('POST','/fapi/v3/order',{symbol:'BTCUSDT',side:'SELL',newClientOrderId:'close',reduceOnly:true},env);
  const intent=JSON.parse(await readFile(join(dir,'intents'),'utf8'));assert.equal(intent.reduceOnly,true);assert.equal(intent.runner,'V4');
 }finally{await rm(dir,{recursive:true,force:true});}
});
