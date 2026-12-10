import test from 'node:test';import assert from 'node:assert/strict';
import {AsterDirectTradeExecutor} from '../lib/direct-trade-executor';
test('executor turns a local DD rejection into a known unsubmitted result without venue calls',async()=>{
 const keys=['DISDEX_STABLE4_DD_PREORDER_REQUIRED','DISDEX_STABLE4_DD_STATE_PATH'];const old=keys.map(k=>process.env[k]);let calls=0;
 try{process.env.DISDEX_STABLE4_DD_PREORDER_REQUIRED='true';process.env.DISDEX_STABLE4_DD_STATE_PATH='/missing-dd-mark';
  const client=new Proxy({}, {get:()=>async()=>{calls++;throw Error('VENUE_MUST_NOT_BE_CALLED');}}) as any;
  const executor=new AsterDirectTradeExecutor(client);
  const result=await executor.executeMarket({requestId:'synthetic-request',clientOrderId:'entry',symbol:'BTCUSDT',side:'BUY',quantity:1,expectedPrice:100,maxSlippageBps:10,reason:'fixture'});
  assert.equal(result.status,'REJECTED');assert.equal(result.submittedQuantity,0);assert.equal(result.executedQuantity,0);assert.equal(result.executionUnknown,false);assert.equal(result.localPreTransmissionRejection,'STABLE4_DD');assert.equal(calls,0);
 }finally{keys.forEach((k,i)=>{if(old[i]===undefined)delete process.env[k];else process.env[k]=old[i];});}
});

test('executor preserves whole numbers ending in zero in the reduce-only order payload',async()=>{
 const submitted:string[]=[];
 const client={
  getBookTickers:async()=>[{symbol:"HYPEUSDT",bidPrice:"100",askPrice:"100",bidQty:"50",askQty:"50",time:Date.now()}],
  getExchangeInfo:async()=>({symbols:[{symbol:"HYPEUSDT",status:"TRADING",quantityPrecision:0,filters:[
   {filterType:"MARKET_LOT_SIZE",minQty:"1",maxQty:"1000",stepSize:"1"},
  ]}]}),
  placeMarketOrder:async(input:{quantity:string;newClientOrderId:string})=>{
   submitted.push(input.quantity);
   return {orderId:"100",clientOrderId:input.newClientOrderId,symbol:"HYPEUSDT",side:"SELL",status:"NEW",executedQty:"0",avgPrice:"0",cumQuote:"0"};
  },
 } as unknown as ConstructorParameters<typeof AsterDirectTradeExecutor>[0];
 const executor=new AsterDirectTradeExecutor(client);
 const result=await executor.executeMarket({
  requestId:"whole-lot-fixture",clientOrderId:"whole-lot-fixture",symbol:"HYPEUSDT",
  side:"SELL",quantity:10,reduceOnly:true,expectedPrice:100,maxSlippageBps:10,reason:"fixture",
 });
 assert.equal(result.submittedQuantity,10);
 assert.deepEqual(submitted,["10"]);
});
