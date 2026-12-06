import test from 'node:test';import assert from 'node:assert/strict';
import {mkdtemp,writeFile,readFile,rm} from 'node:fs/promises';import {tmpdir} from 'node:os';import {join} from 'node:path';
import {prepareStable4SignedOrder} from '../lib/stable4-live-preorder-dd';
test('a healthy DD mark cannot replace the final exact scoped order permit',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'dd-permit-'));try{
  const sha='a'.repeat(40),now=Date.now(),ids=['V4','Q102','PENGU','FET','IDLE','HYPE','V52'];
  const snapshot={schema:'stable4-cumulative-dd-ledger/v1',liveEvidence:{source:'SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE',status:'RECONCILED',baselineAt:now-1000},state:{schema:'disdex-runner-cumulative-dd/v1',releaseSha:sha,updatedAt:now,proofId:'signed-fixture',accountEquityUsd:100,netMtmPnlUsd:Object.fromEntries(ids.map(r=>[r,0])),runners:Object.fromEntries(ids.map(r=>[r,{index:1,peak:1,currentDd:0,maximumDd:0}]))}};
  const state=join(dir,'dd.json');await writeFile(state,JSON.stringify(snapshot),{mode:0o600});
  const env={DISDEX_STABLE4_DD_PREORDER_REQUIRED:'true',DISDEX_STABLE4_DD_RUNNER:'V52',DISDEX_RELEASE_SHA:sha,DISDEX_STABLE4_DD_STATE_PATH:state,DISDEX_STABLE4_INTENT_PATH:join(dir,'intent')};
  await assert.rejects(prepareStable4SignedOrder('POST','/fapi/v3/order',{symbol:'TSLAUSDT',side:'BUY',newClientOrderId:'entry'},env),/SCOPED_PERMIT/);
  await assert.rejects(readFile(join(dir,'intent')),{code:'ENOENT'});
 }finally{await rm(dir,{recursive:true,force:true});}
});
