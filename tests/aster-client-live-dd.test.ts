import test from 'node:test';import assert from 'node:assert/strict';
import {AsterV3Client} from '../lib/aster-v3-client';import {Stable4PreOrderRejection} from '../lib/stable4-live-preorder-dd';
const names=['DISDEX_STABLE4_DD_PREORDER_REQUIRED','DISDEX_STABLE4_DD_RUNNER','DISDEX_RELEASE_SHA','DISDEX_STABLE4_DD_STATE_PATH','DISDEX_STABLE4_INTENT_PATH'];
test('the real Aster client rejects entry before signing or fetch, but sends protection once',async()=>{
 const old=names.map(k=>process.env[k]);let sent=0,signed=0;
 try{
  process.env.DISDEX_STABLE4_DD_PREORDER_REQUIRED='true';process.env.DISDEX_STABLE4_DD_RUNNER='IDLE';process.env.DISDEX_RELEASE_SHA='a'.repeat(40);process.env.DISDEX_STABLE4_DD_STATE_PATH='/missing-dd-mark';process.env.DISDEX_STABLE4_INTENT_PATH='/missing-directory/intents';
  const client=new AsterV3Client({fetchImpl:async()=>{sent++;return new Response('{"orderId":90071992547409931234,"status":"NEW"}',{status:200});}});
  (client as any).signParams=async(params:any)=>{signed++;return {signedParams:params,signature:'synthetic-mock-only'};};
  await assert.rejects(client.placeMarketOrder({symbol:'BTCUSDT',side:'BUY',quantity:'1',newClientOrderId:'entry'}),e=>e instanceof Stable4PreOrderRejection);
  assert.equal(sent,0);assert.equal(signed,0);
  const result=await client.placeMarketOrder({symbol:'BTCUSDT',side:'SELL',quantity:'1',newClientOrderId:'exit',reduceOnly:true});
  assert.equal(sent,1);assert.equal(signed,1);assert.equal(result.orderId,'90071992547409931234');
 }finally{names.forEach((k,i)=>{if(old[i]===undefined)delete process.env[k];else process.env[k]=old[i];});}
});
