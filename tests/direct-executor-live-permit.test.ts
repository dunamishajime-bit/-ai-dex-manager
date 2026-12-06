import test from 'node:test';import assert from 'node:assert/strict';
import {mkdtemp,writeFile,rm} from 'node:fs/promises';import {tmpdir} from 'node:os';import {join} from 'node:path';
import {AsterDirectTradeExecutor} from '../lib/direct-trade-executor';
test('executor checks formal scope before any venue margin or quote call',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'executor-permit-'));const names=['DISDEX_STABLE4_DD_PREORDER_REQUIRED','DISDEX_STABLE4_DD_RUNNER','DISDEX_RELEASE_SHA','DISDEX_STABLE4_DD_STATE_PATH','DISDEX_RUNNER_ORDER_SOURCE_SHA'];const old=names.map(k=>process.env[k]);
 try{const sha='a'.repeat(40),now=Date.now(),ids=['V4','Q102','PENGU','FET','IDLE','HYPE','V52'];
  await writeFile(join(dir,'dd.json'),JSON.stringify({schema:'stable4-cumulative-dd-ledger/v1',liveEvidence:{source:'SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE',status:'RECONCILED',baselineAt:now-1000},state:{schema:'disdex-runner-cumulative-dd/v1',releaseSha:sha,updatedAt:now,proofId:'synthetic-signed-mark',accountEquityUsd:100,netMtmPnlUsd:Object.fromEntries(ids.map(r=>[r,0])),runners:Object.fromEntries(ids.map(r=>[r,{index:1,peak:1,currentDd:0,maximumDd:0}]))}}),{mode:0o600});
  Object.assign(process.env,{DISDEX_STABLE4_DD_PREORDER_REQUIRED:'true',DISDEX_STABLE4_DD_RUNNER:'V52',DISDEX_RELEASE_SHA:sha,DISDEX_STABLE4_DD_STATE_PATH:join(dir,'dd.json')});delete process.env.DISDEX_RUNNER_ORDER_SOURCE_SHA;
  let calls=0;const client=new Proxy({}, {get:()=>async()=>{calls++;throw Error('VENUE_MUST_NOT_BE_CALLED');}}) as any;
  const result=await new AsterDirectTradeExecutor(client).executeMarket({requestId:'fixture',clientOrderId:'entry',symbol:'TSLAUSDT',side:'BUY',quantity:1,expectedPrice:100,maxSlippageBps:10,reason:'fixture',requireVenueMargin5xCross:true});
  assert.equal(result.status,'REJECTED');assert.match(String(result.error),/SCOPED_PERMIT/);assert.equal(calls,0);
 }finally{names.forEach((k,i)=>{if(old[i]===undefined)delete process.env[k];else process.env[k]=old[i];});await rm(dir,{recursive:true,force:true});}
});
