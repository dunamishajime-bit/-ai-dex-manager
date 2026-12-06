import test from 'node:test';import assert from 'node:assert/strict';
import {mkdtemp,readFile,writeFile,rm} from 'node:fs/promises';import {join} from 'node:path';import {tmpdir} from 'node:os';
import {Stable4LiveDdWriter} from '../lib/stable4-live-dd-writer';
const baseline={schema:'stable4-live-baseline/v1',atMs:1000,releaseSha:'a'.repeat(40),equityUsd:100,ownerGoalId:'8f987580-4c83-4838-b18f-92c4c2f256bf'} as const;
function venue(){let now=2000;return {setTime(t:number){now=t;},client:{
 getBalances:async()=>[{asset:'USDT',balance:'100'}],getPositions:async()=>[],getOrder:async(symbol:string,id:string)=>({symbol,clientOrderId:id,orderId:'90071992547409931'}),
 getUserTrades:async()=>[],getIncomeHistory:async()=>[]}};}
test('signed flat marks advance three actual observations and restart without reinitialization',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-writer-'));try{const v=venue();let w=new Stable4LiveDdWriter(dir,baseline,v.client);
  await w.step(2000);await w.step(3000);w=new Stable4LiveDdWriter(dir,baseline,v.client);await w.step(4000);
  const s=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));assert.equal(s.state.updatedAt,4000);assert.equal(s.liveEvidence.status,'RECONCILED');assert.equal(s.liveEvidence.baselineAt,1000);
  await assert.rejects(w.step(4000),/CLOCK/);
 }finally{await rm(dir,{recursive:true,force:true});}
});
test('Runner DD survives restart, recovery of price and UTC boundary',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-writer-'));try{
  await writeFile(join(dir,'intents.jsonl'),JSON.stringify({schema:'stable4-live-order-intent/v1',runner:'FET',runtimeSha:baseline.releaseSha,clientOrderId:'entry',symbol:'FETUSDT',side:'BUY',reduceOnly:false,atMs:1500})+'\n');
  const v=venue();let mark=-31;v.client.getPositions=async()=>[{symbol:'FETUSDT',positionAmt:'1',unRealizedProfit:String(mark)}] as any;
  v.client.getUserTrades=async(_symbol?:string,input?:{fromId?:string})=>input?.fromId?[]:[{symbol:'FETUSDT',id:'90071992547409932',orderId:'90071992547409931',side:'BUY',qty:'1',time:1600}] as any;
  await new Stable4LiveDdWriter(dir,baseline,v.client).step(2000);mark=0;
  await new Stable4LiveDdWriter(dir,baseline,v.client).step(86402000);
  const s=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));assert.ok(s.state.runners.FET.maximumDd>=.30);assert.equal(s.state.runners.IDLE.maximumDd,0);
 }finally{await rm(dir,{recursive:true,force:true});}
});
test('failed signed GET immediately marks invalid without changing the real processing time',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-writer-'));try{const v=venue();const w=new Stable4LiveDdWriter(dir,baseline,v.client);await w.step(2000);
  v.client.getBalances=async()=>{throw Error('SIGNED_READ_FAILED');};await assert.rejects(w.step(3000),/SIGNED_READ_FAILED/);
  const s=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));assert.equal(s.state.updatedAt,2000);assert.equal(s.liveEvidence.status,'UNRECONCILED');
 }finally{await rm(dir,{recursive:true,force:true});}
});
test('the committed accounting checkpoint restores a missing public snapshot after a crash',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-writer-'));try{const v=venue();await new Stable4LiveDdWriter(dir,baseline,v.client).step(2000);
  await rm(join(dir,'dd-ledger.json'));await new Stable4LiveDdWriter(dir,baseline,v.client).step(3000);
  const s=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));assert.equal(s.state.updatedAt,3000);
 }finally{await rm(dir,{recursive:true,force:true});}
});
test('a new reconciliation never republishes a previous healthy status before signed reads finish',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-writer-'));try{const v=venue();const w=new Stable4LiveDdWriter(dir,baseline,v.client);await w.step(2000);
  v.client.getBalances=async()=>{throw Error('SIGNED_READ_FAILED');};await assert.rejects(w.step(3000));
  let observed='';v.client.getBalances=async()=>{observed=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8')).liveEvidence.status;return [{asset:'USDT',balance:'100'}];};
  await w.step(4000);assert.notEqual(observed,'RECONCILED');
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('the retained USDF balance stays outside USDT equity and must match after restart', async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-usdf-writer-'));
 try{
  const v=venue(), b={...baseline,retainedUsdfDust:'0.0015'};
  let dust='0.00150000';
  v.client.getBalances=async()=>[{asset:'USDT',balance:'100'},{asset:'USDF',balance:dust}];
  await new Stable4LiveDdWriter(dir,b,v.client).step(2000);
  const healthy=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));
  assert.equal(healthy.state.accountEquityUsd,100);
  assert.equal(healthy.liveEvidence.status,'RECONCILED');
  dust='0.00150001';
  await assert.rejects(new Stable4LiveDdWriter(dir,b,v.client).step(3000),/USDF_DUST_CHANGED/);
  const blocked=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));
  assert.equal(blocked.state.updatedAt,2000);
  assert.equal(blocked.liveEvidence.status,'UNRECONCILED');
 }finally{await rm(dir,{recursive:true,force:true});}
});
