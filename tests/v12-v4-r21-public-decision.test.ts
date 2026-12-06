import test from 'node:test';import assert from 'node:assert/strict';
import {createV4R21PublicDecisionSource} from '../lib/v12-v4-r21-public-decision';
import {observationAt,normalizeR21Raw,R21_SYMBOLS} from '../lib/stable4-r21-market-observation';
const H=3600000,M=300000,t=Math.floor(1800000000000/H)*H,asof=t+120000;
function rows(start:number,end:number,width:number){return Array.from({length:(end-start)/width},(_,i)=>[start+i*width,'100','101','99','100','100',start+(i+1)*width-1,'10000',100,'50','5000',0]);}
const candidate=(route:string)=>({route,effectiveSide:'SHORT',symbol:'ETHUSDT',rank:1,eligibleEntryTs:t});
const base:any={candidates:[candidate('REC_Y06_REV_D0_T72'),candidate('REC_X10')],errors:[],entryAtrByCandidate:{},sourceFingerprint:'a'.repeat(64)};
test('native public data reaches executable R21 batch while retaining the original kernel and cache',async()=>{
 let calls=0;
 const source=createV4R21PublicDecisionSource(async(venue,symbol,interval,start,end)=>{calls++;return rows(start,end,interval==='1h'?H:M);},()=>asof);
 const observation=await source.observe(asof);
 const data=Object.fromEntries(['BTC',...R21_SYMBOLS].map(symbol=>[symbol,normalizeR21Raw(rows(t-192*H,t,H),rows(t-51*H,t,M),rows(t-192*H,t,H),t)]));
 assert.deepEqual(observation?.candidates,observationAt(data,t));
 const decision=await source.attach(base,{},asof);
 assert.equal(calls,42);assert.equal(decision.adoptedR21?.sourceStatus,'AVAILABLE');
 assert.deepEqual(decision.candidates.map(c=>c.route),['REC_X10']);
 assert.equal(decision.errors.length,0);
 assert.equal(decision.adoptedR21?.legacyCertificateAccepted,false);
});
test('a failed public read or expired entry window never becomes a no-signal success or legacy fallback',async()=>{
 const source=createV4R21PublicDecisionSource(async()=>{throw Error('public gap');},()=>asof);
 const failed=await source.attach(base,{},asof);
 assert.equal(failed.candidates.length,0);assert.ok(failed.errors.includes('R21_SELECTED_SOURCE_UNAVAILABLE'));
 const late=await source.attach(base,{},t+16*60000);
 assert.equal(late.candidates.length,0);assert.equal(late.adoptedR21?.sourceStatus,'UNAVAILABLE');
});

test('a real kernel signal is converted into R21 SHORT 0.30 candidates with executable ATR input',async()=>{
 const market=(symbol:string,start:number,end:number,width:number)=>Array.from({length:(end-start)/width},(_,i)=>{
  const ts=start+i*width,price=(at:number)=>symbol==='BTCUSDT'?100:200-(at-(t-192*H))/H*.1;
  const o=price(ts),c=price(ts+width);
  return [ts,o,o+.06,c-.06,c,100,ts+width-1,10000,100,50,5000,0];
 });
 const source=createV4R21PublicDecisionSource(async(_venue,symbol,interval,start,end)=>market(symbol,start,end,interval==='1h'?H:M),()=>asof);
 const decision=await source.attach(base,{},asof);
 const entries=decision.candidates.filter(c=>c.route==='R21_OLD24');
 assert.ok(entries.length>0,'the original R21 kernel must actually fire on this causal market');
 assert.equal(decision.errors.length,0);
 for(const c of entries){
  assert.equal(c.effectiveSide,'SHORT');assert.equal(c.requestedGross,.30);
  assert.equal(c.orderEnabled,false);assert.equal(c.shadow,true);
  const key=[c.symbol,c.route,c.effectiveSide,t].join('|');
  assert.ok(decision.entryAtrByCandidate[key]>0);
 }
});
