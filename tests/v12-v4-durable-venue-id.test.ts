import test from 'node:test';import assert from 'node:assert/strict';
import {mkdtempSync,rmSync} from 'node:fs';import {tmpdir} from 'node:os';import {join} from 'node:path';
import {V4ExecutionStore} from '../lib/v12-v4-execution-store';
import {V4DurableOrderDispatcher} from '../lib/v12-v4-durable-orders';
test('durable order reconciliation retains huge decimal IDs and rejects rounded numeric IDs',async()=>{
 for(const id of ['90071992547409931234',90071992547409931234]){
 const dir=mkdtempSync(join(tmpdir(),'dd-id-'));try{
  const store=new V4ExecutionStore(join(dir,'state.json'),'a'.repeat(40));store.initialize({equityUsd:1000,foreign:[],holdProtected:false});let cid='';
  const gateway:any={executeExit:async()=>({executionUnknown:false}),queryOrderSameId:async()=>({symbol:'XRPUSDT',clientOrderId:cid,orderId:id,side:'SELL',status:'FILLED',reduceOnly:true})};
  const bridge=new V4DurableOrderDispatcher(store,gateway,{assertAuthority:async()=>{},assertAccountLease:async()=>{},reserveShared:async()=>{}});
  cid=bridge.prepare({legId:'XRPUSDT:r:LONG:3600000',action:'EXIT',sequence:0,symbol:'XRPUSDT',positionSide:'LONG',quantity:2,price:100,signalTs:3600000},3600000);
  await bridge.submit(cid,3600001);
  if(typeof id==='number')await assert.rejects(bridge.reconcile(cid,3600002),/VENUE_ORDER_ID_INVALID/);
  else{await bridge.reconcile(cid,3600002);assert.equal(store.read().intents[cid].venueOrderId,id);}
 }finally{rmSync(dir,{recursive:true,force:true});}}
});
