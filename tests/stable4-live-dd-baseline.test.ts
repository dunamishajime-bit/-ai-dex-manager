import test from 'node:test';import assert from 'node:assert/strict';
import {buildFlatLiveDdBaseline} from '../lib/stable4-live-dd-baseline';
const sha='a'.repeat(40),goal='8b007d5a-f46c-4752-9f71-70d3967712c0',now=1800000000000;
function samples():any[]{return [2,1,0].map(age=>({observedAt:now-age*1000,balances:[{asset:'USDT',balance:'100'}],positions:[{symbol:'BTCUSDT',positionAmt:'0'}],openOrders:[],signedGet:true,mutationCount:0}));}
test('only three fresh signed flat observations establish a first Native accounting baseline',()=>{
 const b=buildFlatLiveDdBaseline(samples(),sha,goal,now);assert.equal(b.equityUsd,100);assert.equal(b.atMs,now);assert.equal(b.basis,'FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT');assert.equal(b.historicalRunnerPnlCertified,false);
});
test('missing signed evidence, orders, nonzero position, stale marks and balance changes fail',()=>{
 for(const change of [(s:any[])=>s.pop(),(s:any[])=>s[0].signedGet=false,(s:any[])=>s[0].mutationCount=1,(s:any[])=>s[1].positions[0].positionAmt='1',(s:any[])=>s[0].openOrders.push({symbol:'BTCUSDT'}),(s:any[])=>s[1].balances[0].balance='101',(s:any[])=>s[0].observedAt=now-120001,(s:any[])=>s[1].observedAt=s[0].observedAt]){
  const s=samples();change(s);assert.throws(()=>buildFlatLiveDdBaseline(s,sha,goal,now));
 }
});

test('stable signed USDF dust is pinned without increasing USDT equity',()=>{
 const s=samples();
 for(const x of s)x.balances.push({asset:'USDF',balance:'0.00150000'});
 const b=buildFlatLiveDdBaseline(s,sha,goal,now);
 assert.equal(b.equityUsd,100);
 assert.equal(b.retainedUsdfDust,'0.0015');
});
test('a change in dust, oversize balance, or other collateral still blocks initialization',()=>{
 for(const [asset,amount,last] of [
  ['USDF','0.0015','0.00150001'],['USDF','0.002000000000000001','0.002000000000000001'],
  ['USDF','0.0015','0'],['USDF','0.0015',null],['USDF','-0.0015','-0.0015'],
  ['USDC','0.0015','0.0015']
 ]){
  const s=samples();
  for(const x of s)x.balances.push({asset,balance:amount});
  if(last===null)s[2].balances.pop(); else s[2].balances[1].balance=last;
  assert.throws(()=>buildFlatLiveDdBaseline(s,sha,goal,now),/ASSETS_UNVERIFIED/);
 }
});
