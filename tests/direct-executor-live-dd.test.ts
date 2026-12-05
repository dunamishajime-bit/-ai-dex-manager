import test from 'node:test';import assert from 'node:assert/strict';
import {AsterDirectTradeExecutor} from '../lib/direct-trade-executor';
test('executor turns a local DD rejection into a known unsubmitted result without venue calls',async()=>{
 const keys=['DISDEX_STABLE4_DD_PREORDER_REQUIRED','DISDEX_STABLE4_DD_STATE_PATH'];const old=keys.map(k=>process.env[k]);let calls=0;
 try{process.env.DISDEX_STABLE4_DD_PREORDER_REQUIRED='true';process.env.DISDEX_STABLE4_DD_STATE_PATH='/missing-dd-mark';
  const client=new Proxy({}, {get:()=>async()=>{calls++;throw Error('VENUE_MUST_NOT_BE_CALLED');}}) as any;
  const executor=new AsterDirectTradeExecutor(client);
  const result=await executor.executeMarket({requestId:'synthetic-request',clientOrderId:'entry',symbol:'BTCUSDT',side:'BUY',quantity:1,expectedPrice:100,maxSlippageBps:10,reason:'fixture'});
  assert.equal(result.status,'REJECTED');assert.equal(result.submittedQuantity,0);assert.equal(result.executedQuantity,0);assert.equal(result.executionUnknown,false);assert.equal(calls,0);
 }finally{keys.forEach((k,i)=>{if(old[i]===undefined)delete process.env[k];else process.env[k]=old[i];});}
});
