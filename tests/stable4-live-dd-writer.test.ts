import {createHash} from "node:crypto";
import {parseStable4OperatorRoundTrips} from "../lib/stable4-live-manual-roundtrip";
import test from 'node:test';import assert from 'node:assert/strict';
import {mkdtemp,readFile,writeFile,rm} from 'node:fs/promises';import {join} from 'node:path';import {tmpdir} from 'node:os';
import {Stable4LiveDdWriter} from '../lib/stable4-live-dd-writer';
import {parseStable4ManualCloseProofs,type Stable4ManualCloseProof} from '../lib/stable4-live-manual-close';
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

test('a signed manual close resolves the existing runner position and preserves DD across restart',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-manual-close-'));
 try{
  await new Stable4LiveDdWriter(dir,baseline,venue().client).step(1200);
  const proof:Stable4ManualCloseProof={schema:'stable4-dd-owner-manual-close/v1',baselineAt:1000,runner:'V4',
   symbol:'AAVEUSDT',clientOrderId:'owner-close',orderId:'90071992547409932',fillId:'90071992547409942',
   atMs:1700,side:'BUY',quantity:0.4,price:92.43,reconciliationRunId:'123'};
  const intent={schema:'stable4-live-order-intent/v1',runner:'V4',runtimeSha:baseline.releaseSha,
   clientOrderId:'strategy-entry',symbol:proof.symbol,side:'SELL',reduceOnly:false,atMs:1500};
  const original=JSON.stringify(intent)+'\n';
  await writeFile(join(dir,'intents.jsonl'),original);
  let closeReduceOnly=true;
  const client={
   getBalances:async()=>[{asset:'USDT',balance:(100-0.01450080-0.72-0.01478880+0.00058003).toFixed(8)}],
   getPositions:async()=>[],
   getOrder:async(symbol:string,id:string)=>id===proof.clientOrderId
    ?{symbol,clientOrderId:id,orderId:proof.orderId,side:'BUY',type:'MARKET',status:'FILLED',reduceOnly:closeReduceOnly,executedQty:'0.4',avgPrice:'92.43'}
    :{symbol,clientOrderId:id,orderId:'90071992547409931'},
   getUserTrades:async(_symbol:string,input:{fromId?:string})=>input.fromId?[]:[
    {symbol:proof.symbol,id:'90071992547409941',orderId:'90071992547409931',side:'SELL',qty:'0.4',time:1600},
    {symbol:proof.symbol,id:proof.fillId,orderId:proof.orderId,side:'BUY',qty:'0.4',price:'92.43',positionSide:'BOTH',time:1700}
   ],
   getIncomeHistory:async()=>[
    {symbol:proof.symbol,tranId:'1',tradeId:'90071992547409941',incomeType:'COMMISSION',asset:'USDT',income:'-0.01450080',time:1600},
    {symbol:'',tranId:'2',tradeId:'0',incomeType:'APOLLOX_DEX_REBATE_RECOMMENDED',asset:'USDT',income:'0.00058003',time:1650},
    {symbol:proof.symbol,tranId:'3',tradeId:proof.fillId,incomeType:'REALIZED_PNL',asset:'USDT',income:'-0.72',time:1700},
    {symbol:proof.symbol,tranId:'4',tradeId:proof.fillId,incomeType:'COMMISSION',asset:'USDT',income:'-0.01478880',time:1700}
   ],
  };
  await assert.rejects(new Stable4LiveDdWriter(dir,baseline,client).step(2000),/FILL_OWNER_UNRESOLVED/);
  await assert.rejects(new Stable4LiveDdWriter(dir,baseline,client,[{...proof,fillId:'99'}]).step(2500),/MANUAL_CLOSE_PROOF_INVALID/);
  await new Stable4LiveDdWriter(dir,baseline,client,[proof]).step(3000);
  await new Stable4LiveDdWriter(dir,baseline,client,[proof]).step(86403000);
  const snapshot=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));
  assert.equal(snapshot.liveEvidence.status,'RECONCILED');
  assert.equal(snapshot.liveEvidence.ownedFills,2);
  assert.equal(snapshot.liveEvidence.baselineAt,1000);
  assert.equal(snapshot.state.releaseSha,baseline.releaseSha);
  assert.equal(snapshot.state.updatedAt,86403000);
  assert.ok(snapshot.state.runners.V4.maximumDd>0);
  assert.equal(snapshot.state.runners.PENGU.maximumDd,0);
  assert.equal(await readFile(join(dir,'intents.jsonl'),'utf8'),original);
  closeReduceOnly=false;
  await assert.rejects(new Stable4LiveDdWriter(dir,baseline,client,[proof]).step(86404000),/MANUAL_CLOSE_PROOF_INVALID/);
  const rejected=JSON.parse(await readFile(join(dir,'dd-ledger.json'),'utf8'));
  assert.equal(rejected.liveEvidence.status,'UNRECONCILED');
  assert.deepEqual(rejected.state,snapshot.state);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('Q102 external close and the historical V4 close survive a writer restart in the same baseline', async () => {
 const dir = await mkdtemp(join(tmpdir(), 'dd-two-owner-closes-'));
 try {
  await new Stable4LiveDdWriter(dir, baseline, venue().client).step(1200);
  const v4: Stable4ManualCloseProof = {
   schema: 'stable4-dd-owner-manual-close/v1', baselineAt: baseline.atMs, runner: 'V4', symbol: 'AAVEUSDT',
   clientOrderId: 'v4-manual', orderId: '11', fillId: '12', atMs: 1700, side: 'BUY',
   quantity: 1, price: 95, reconciliationRunId: '101',
  };
  const q102: Stable4ManualCloseProof = {
   ...v4, runner: 'Q102', symbol: 'FETUSDT', clientOrderId: 'q102-external', orderId: '21',
   fillId: '22', atMs: 1900, quantity: 10, price: 3, reconciliationRunId: '102',
  };
  const proofs = [v4, q102];
  const intents = proofs.map(close => ({
   schema: 'stable4-live-order-intent/v1', runner: close.runner, runtimeSha: baseline.releaseSha,
   clientOrderId: close.runner + '-entry', symbol: close.symbol, side: 'SELL', reduceOnly: false, atMs: close.atMs - 200,
  }));
  await writeFile(join(dir, 'intents.jsonl'), intents.map(row => JSON.stringify(row) + '\n').join(''));
  const client = {
   getBalances: async () => [{asset: 'USDT', balance: '105'}],
   getPositions: async () => [],
   getOrder: async (symbol: string, clientOrderId: string) => {
    const close = proofs.find(row => row.clientOrderId === clientOrderId);
    return close ? {
     symbol, clientOrderId, orderId: close.orderId, side: close.side, type: 'MARKET', status: 'FILLED',
     reduceOnly: true, executedQty: close.quantity, avgPrice: close.price,
    } : {symbol, clientOrderId, orderId: symbol === 'AAVEUSDT' ? '10' : '20'};
   },
   getUserTrades: async (symbol: string, input: {fromId?: string}) => {
    const close = proofs.find(row => row.symbol === symbol);
    return !close || input.fromId ? [] : [
     {symbol, id: symbol === 'AAVEUSDT' ? '9' : '19', orderId: symbol === 'AAVEUSDT' ? '10' : '20',
      side: 'SELL', qty: String(close.quantity), time: close.atMs - 100},
     {symbol, id: close.fillId, orderId: close.orderId, positionSide: 'BOTH', side: 'BUY',
      qty: String(close.quantity), price: String(close.price), time: close.atMs},
    ];
   },
   getIncomeHistory: async () => [{symbol: q102.symbol, tranId: '1', tradeId: q102.fillId,
    asset: 'USDT', incomeType: 'REALIZED_PNL', income: '5', time: q102.atMs}],
  };
  assert.deepEqual(parseStable4ManualCloseProofs(v4, baseline), [v4]);
  const bundle = {schema: 'stable4-dd-owner-manual-close-set/v1', proofs};
  assert.deepEqual(parseStable4ManualCloseProofs(bundle, baseline), proofs);
  assert.throws(() => parseStable4ManualCloseProofs({...bundle, proofs: [v4, {...q102, fillId: v4.fillId, symbol: v4.symbol}]}, baseline), /PROOF_INVALID/);
  await assert.rejects(new Stable4LiveDdWriter(dir, baseline, client, [v4]).step(2000), /FILL_OWNER_UNRESOLVED/);
  await new Stable4LiveDdWriter(dir, baseline, client, proofs).step(3000);
  await new Stable4LiveDdWriter(dir, baseline, client, proofs).step(86403000);
  const snapshot = JSON.parse(await readFile(join(dir, 'dd-ledger.json'), 'utf8'));
  assert.equal(snapshot.liveEvidence.status, 'RECONCILED');
  assert.equal(snapshot.liveEvidence.ownedFills, 4);
  assert.equal(snapshot.liveEvidence.baselineAt, baseline.atMs);
  assert.equal(snapshot.state.releaseSha, baseline.releaseSha);
  assert.equal(snapshot.state.accountEquityUsd, 105);
  assert.equal(snapshot.state.updatedAt, 86403000);
 } finally {
  await rm(dir, {recursive: true, force: true});
 }
});

test('first trades after the Aster seven-day window reconcile signed fees and survive restart', async () => {
 const day = 24 * 60 * 60 * 1000;
 const symbol = 'RENDERUSDT';
 const openedAt = baseline.atMs + 8 * day;
 const closedAt = openedAt + 60 * 60 * 1000;
 const settledAt = closedAt + 2000;
 const sale = {symbol, id:'90071992547409940', orderId:'31', time:openedAt, qty:'2', side:'SELL'};
 const cover = {symbol, id:'90071992547409941', orderId:'32', time:closedAt, qty:'2', side:'BUY'};
 const tradeReads: {startTime?:number; endTime?:number; fromId?:string; limit:number}[] = [];
 const dir = await mkdtemp(join(tmpdir(), 'dd-recent-first-trades-'));
 try {
  const intents = [sale, cover].map(({orderId, time, side}) => JSON.stringify({
   schema:'stable4-live-order-intent/v1', runner:'Q102', runtimeSha:baseline.releaseSha,
   clientOrderId:orderId, symbol, side, reduceOnly:side==='BUY', atMs:time-50,
  })).join('\n') + '\n';
  await writeFile(join(dir, 'intents.jsonl'), intents);
  const income = [
   {tranId:'11', tradeId:sale.id, incomeType:'COMMISSION', income:'-0.1', time:openedAt-650},
   {tranId:'12', tradeId:cover.id, incomeType:'COMMISSION', income:'-0.1', time:closedAt-450},
   {tranId:'12', tradeId:cover.id, incomeType:'REALIZED_PNL', income:'-2', time:closedAt-450},
  ].map(row => ({...row, symbol, asset:'USDT'}));
  const client = {
   getBalances:async()=>[{asset:'USDT', balance:'97.8'}],
   getPositions:async()=>[],
   getOrder:async(s:string, id:string)=>({symbol:s, clientOrderId:id, orderId:id}),
   getUserTrades:async(s:string, query:typeof tradeReads[number])=>{
    tradeReads.push(query);
    assert.equal(s, symbol);
    if (query.fromId) return [];
    if (query.startTime === undefined || query.endTime === undefined) return [];
    const {startTime, endTime} = query;
    assert.ok(endTime - startTime <= 7 * day);
    return [sale, cover].filter(row => startTime <= row.time && row.time <= endTime);
   },
   getIncomeHistory:async()=>income,
  };
  const result = await new Stable4LiveDdWriter(dir, baseline, client).step(settledAt);
  assert.equal(result.ownedFills, 2);
  assert.equal(result.incomeRows, 3);
  assert.equal(tradeReads.length, 2);
  assert.equal(tradeReads[0].startTime, baseline.atMs + 1);
  assert.equal(tradeReads[0].endTime! + 1, tradeReads[1].startTime);
  assert.equal(tradeReads[1].endTime, settledAt);
  await new Stable4LiveDdWriter(dir, baseline, client).step(settledAt + 10_000);
  assert.deepEqual(tradeReads[2], {fromId:'90071992547409942', limit:1000});
  const snapshot = JSON.parse(await readFile(join(dir, 'dd-ledger.json'), 'utf8'));
  assert.equal(snapshot.liveEvidence.status, 'RECONCILED');
  assert.ok(snapshot.state.runners.Q102.maximumDd > 0);
  assert.equal(snapshot.state.runners.V4.maximumDd, 0);
  assert.equal(await readFile(join(dir, 'intents.jsonl'), 'utf8'), intents);
 } finally {
  await rm(dir, {recursive:true, force:true});
 }
});

test("signed operator settlement survives writer restart without crediting a Runner", async()=>{
 const dir=await mkdtemp(join(tmpdir(),"dd-operator-roundtrip-"));
 try {
  const exchange=venue();
  await new Stable4LiveDdWriter(dir,baseline,exchange.client).step(1200);
  const previous=JSON.parse(await readFile(join(dir,"dd-ledger.json"),"utf8"));
  const symbol="OPERATORUSDT";
  const tradeRows=[
   {symbol,orderId:"90071992547409971",id:"90071992547409991",time:1500,qty:"2",price:"4",side:"SELL",positionSide:"BOTH"},
   {symbol,orderId:"90071992547409972",id:"90071992547409992",time:1900,qty:"2",price:"3.5",side:"BUY",positionSide:"BOTH"},
  ] as const;
  const digest=(value:string)=>createHash("sha256").update(value).digest("hex");
  const [opening,closing]=tradeRows.map(trade=>({
   orderSha256:digest(trade.orderId),fillSha256:digest(trade.id),
   atMs:trade.time,quantity:Number(trade.qty),price:Number(trade.price),side:trade.side,
  }));
  const certificate={schema:"stable4-dd-operator-round-trips/v1",baselineAt:baseline.atMs,
   reconciliationRunId:"12345",trades:[{symbol,opening,closing}]};
  const proofs=parseStable4OperatorRoundTrips(certificate,baseline,2000);
  assert.throws(()=>parseStable4OperatorRoundTrips({...certificate,baselineAt:999},baseline,2000),/PROOF_INVALID/);
  assert.throws(()=>parseStable4OperatorRoundTrips({...certificate,trades:[{symbol,opening,closing:opening}]},baseline,2000),/PROOF_INVALID/);
  exchange.client.getBalances=async()=>[{asset:"USDT",balance:"100.75"}];
  exchange.client.getUserTrades=async (sym?:string,options?:{fromId?:string,startTime?:number,endTime?:number})=>{
   assert.equal(sym,symbol);
   return (options?.fromId?[]:tradeRows.filter(t=>t.time>=(options?.startTime??0)&&t.time<=(options?.endTime??Infinity))) as any;
  };
  exchange.client.getIncomeHistory=async()=>[
   {symbol,asset:"USDT",incomeType:"COMMISSION",income:"-0.1",time:1500,tranId:"200",tradeId:tradeRows[0].id},
   {symbol,asset:"USDT",incomeType:"COMMISSION",income:"-0.15",time:1900,tranId:"201",tradeId:tradeRows[1].id},
   {symbol,asset:"USDT",incomeType:"REALIZED_PNL",income:"1",time:1900,tranId:"202",tradeId:tradeRows[1].id},
  ] as any;
  const first=await new Stable4LiveDdWriter(dir,baseline,exchange.client,[],proofs).step(2400);
  const next=await new Stable4LiveDdWriter(dir,baseline,exchange.client,[],proofs).step(3600);
  assert.equal(first.operatorFills,2);
  assert.equal(next.operatorFills,2);
  const state=JSON.parse(await readFile(join(dir,"dd-ledger.json"),"utf8"));
  assert.equal(state.state.accountEquityUsd,100.75);
  assert.deepEqual(state.state.runners,previous.state.runners);
  assert.deepEqual(state.state.netMtmPnlUsd,previous.state.netMtmPnlUsd);
  assert.equal(state.liveEvidence.status,"RECONCILED");
 } finally {
  await rm(dir,{recursive:true,force:true});
 }
});


function externalAccount() {
 const symbol='APTUSDT';
 const makeIntent=(symbol:string,clientOrderId:string,atMs:number,side:'BUY'|'SELL'='SELL')=>({
  schema:'stable4-live-order-intent/v1',runner:'V4',runtimeSha:baseline.releaseSha,clientOrderId,
  symbol,side,reduceOnly:false,atMs,
 });
 const journal=JSON.stringify(makeIntent('BTCUSDT','prior-runner-order',1300))+'\n';
 type Order={symbol:string;orderId:string;clientOrderId:string;side:'BUY'|'SELL';reduceOnly:boolean;type:string;
  origType:string;positionSide:string;closePosition:boolean;status:string;origQty:string;executedQty:string;time:number;updateTime:number};
 const trade=(orderId:string,id:string,time:number,side:'BUY'|'SELL',qty:string)=>({
  symbol,orderId,id,time,side,qty,price:'2.00',positionSide:'BOTH',
 });
 const first=trade('90071992547409931','90071992547409831',2210,'SELL','0.1');
 const second=trade(first.orderId,'90071992547409832',2215,'SELL','0.2');
 const close=trade('90071992547409932','90071992547409833',3210,'BUY','0.3');
 const order=(t:typeof first,overrides:Partial<Order>={}):Order=>({
  symbol,orderId:t.orderId,clientOrderId:'outside-'+t.orderId,side:t.side,reduceOnly:t.side==='BUY',
  type:'MARKET',origType:'MARKET',positionSide:'BOTH',closePosition:false,status:'FILLED',
  // The production Aster sample reported its order record after the fill.
  origQty:'0.30',executedQty:'0.30',time:t.time+30,updateTime:t.time+10,...overrides,
 });
 let wallet='100';
 let positions: Array<{symbol:string;positionAmt:string;positionSide:string;unRealizedProfit:string}>=[];
 let openOrders: Array<{symbol:string;clientOrderId:string}>=[];
 let fills: (typeof first)[]=[];
 let income: {symbol:string;asset:string;incomeType:string;income:string;time:number;tradeId:string;tranId:string}[]=[];
 const proofs=new Map<string,Order>(),lookups:string[]=[];
 const client={
  getBalances:async()=>[{asset:'USDT',balance:wallet}],
  getPositions:async()=>positions,
  getOpenOrders:async()=>openOrders,
  getOrder:async(s:string,id:string)=>{
   if(s===symbol&&id==='runner-entry')return order(first,{clientOrderId:id});
   throw Object.assign(Error('ORDER_NOT_FOUND'),{code:-2013});
  },
  getOrderByVenueId:async(s:string,id:string)=>{
   assert.equal(s,symbol);
   lookups.push(id);
   const proof=proofs.get(id);
   assert.ok(proof);
   return proof;
  },
  getUserTrades:async(s:string,query:{fromId?:string;startTime?:number;endTime?:number})=>s!==symbol?[]:fills.filter(fill=>
   query.fromId ? BigInt(fill.id)>=BigInt(query.fromId)
                : fill.time>=query.startTime!&&fill.time<=query.endTime!),
  getIncomeHistory:async({startTime,endTime}:{startTime:number;endTime:number})=>
   income.filter(row=>row.time>=startTime&&row.time<=endTime),
 };
 function open(){
  proofs.set(first.orderId,order(first,{origQty:'1.0',status:'CANCELED'}));
  fills=[first,second];wallet='99.95';
  positions=[{symbol,positionAmt:'-0.3',positionSide:'BOTH',unRealizedProfit:'0'}];
  income=[{symbol,asset:'USDT',incomeType:'COMMISSION',income:'-0.05',time:first.time,tradeId:first.id,tranId:'1'}];
 }
 function settle(){
  proofs.set(close.orderId,order(close));fills=[first,second,close];wallet='100.75';positions=[];
  income.push({symbol,asset:'USDT',incomeType:'REALIZED_PNL',income:'0.8',time:close.time,tradeId:close.id,tranId:'2'});
 }
 return {symbol,client,journal,makeIntent,first,close,proofs,lookups,open,settle,
  pending(value:boolean){openOrders=value?[{symbol,clientOrderId:'unsettled-stop'}]:[];}};
}

test('signed, independently opened manual trades remain separate, then auto-reconcile after exact settlement',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-signed-external-'));
 try{
  const account=externalAccount(), file=join(dir,'intents.jsonl');
  await writeFile(file,account.journal);
  let writer=new Stable4LiveDdWriter(dir,baseline,account.client,[],[],true);
  await writer.step(2000);
  account.open();
  await assert.rejects(writer.step(3000),/OPERATOR_INVENTORY_UNSETTLED/);
  let snapshot=JSON.parse(await readFile(writer.ledgerPath,'utf8'));
  assert.equal(snapshot.liveEvidence.status,'UNRECONCILED');
  assert.equal(snapshot.state.updatedAt,2000);
  account.settle();
  writer=new Stable4LiveDdWriter(dir,baseline,account.client,[],[],true);
  const mark=await writer.step(4000);
  assert.equal(mark.externalFills,3);
  assert.equal(mark.ownedFills,0);
  snapshot=JSON.parse(await readFile(writer.ledgerPath,'utf8'));
  assert.equal(snapshot.state.accountEquityUsd,100.75);
  assert.equal(snapshot.liveEvidence.externalReconciliationSince,2000);
  assert.ok(Object.values(snapshot.state.runners).every(row=>(row as {maximumDd:number}).maximumDd===0));
  const book=JSON.parse(await readFile(writer.bookPath,'utf8'));
  assert.equal(book.committedOperatorPnlUsd,.75);
  await writer.step(5000);
  assert.deepEqual(account.lookups,[account.first.orderId,account.close.orderId]);
  assert.equal(await readFile(file,'utf8'),account.journal);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('signed income discovers a closed manual trade on a symbol never used by a Runner',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-unknown-symbol-'));
 try{
  const account=externalAccount();
  await writeFile(join(dir,'intents.jsonl'),account.journal);
  const writer=new Stable4LiveDdWriter(dir,baseline,account.client,[],[],true);
  await writer.step(2000);
  account.open();account.settle();
  assert.equal((await writer.step(4000)).externalFills,3);
  const replay=JSON.parse(await readFile(writer.ledgerPath,'utf8'));
  assert.equal(replay.liveEvidence.status,'RECONCILED');
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('a Runner-owned manual reduction and a lingering protection order both fail closed',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-native-settlement-'));
 try{
  const account=externalAccount(), file=join(dir,'intents.jsonl');
  await writeFile(file,account.journal);
  const writer=new Stable4LiveDdWriter(dir,baseline,account.client,[],[],true);
  await writer.step(2000);
  account.open();account.settle();account.pending(true);
  await assert.rejects(writer.step(4000),/PENDING_OR_STOP_UNVERIFIED/);
  account.pending(false);
  await writeFile(file,account.journal+JSON.stringify(account.makeIntent(account.symbol,'runner-entry',2150))+'\n');
  await assert.rejects(writer.step(5000),/RUNNER_SETTLEMENT_REQUIRED/);
  const blocked=JSON.parse(await readFile(writer.ledgerPath,'utf8'));
  assert.equal(blocked.liveEvidence.status,'UNRECONCILED');
  assert.equal(blocked.state.updatedAt,2000);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('terminal quantity, reduce-only evidence and append-only Runner intent history are required',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-invalid-external-'));
 try{
  const account=externalAccount(), file=join(dir,'intents.jsonl');
  await writeFile(file,account.journal);
  const writer=new Stable4LiveDdWriter(dir,baseline,account.client,[],[],true);
  await writer.step(2000);
  account.open();account.settle();
  const opening=account.proofs.get(account.first.orderId)!;
  opening.executedQty='0.29';
  await assert.rejects(writer.step(4000),/EXTERNAL_ORDER_UNVERIFIED/);
  opening.executedQty='0.30';
  account.proofs.get(account.close.orderId)!.reduceOnly=false;
  await assert.rejects(writer.step(5000),/EXTERNAL_REVERSAL_UNVERIFIED/);
  await writeFile(file,account.journal.replace('prior-runner-order','prior-runner-other'));
  await assert.rejects(writer.step(6000),/JOURNAL_CHECKPOINT_CHANGED/);
  const blocked=JSON.parse(await readFile(writer.ledgerPath,'utf8'));
  assert.equal(blocked.liveEvidence.status,'UNRECONCILED');
  assert.equal(blocked.state.updatedAt,2000);
 }finally{await rm(dir,{recursive:true,force:true});}
});
