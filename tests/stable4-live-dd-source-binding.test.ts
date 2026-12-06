import test from 'node:test';import assert from 'node:assert/strict';
import {initializeRunnerCumulativeDd,advanceRunnerCumulativeDd} from '../lib/disdex-runner-cumulative-dd';
import {assertStable4EntryDd} from '../lib/stable4-live-preorder-dd';
import {validateStable4DdSourceBinding,stable4DdSourceBindingPath} from '../lib/stable4-live-dd-source-binding';
const a='a'.repeat(40),b='b'.repeat(40),now=1800000000000;
const ids=['V4','Q102','PENGU','FET','IDLE','HYPE','V52'];
const pnl=(h:number)=>Object.fromEntries(ids.map(r=>[r,r==='HYPE'?h:0])) as any;
const first=initializeRunnerCumulativeDd({atMs:now-1000,exactReleaseSha:a,proofId:'baseline-unit',accountEquityUsd:100,externalNetFlowUsd:0,netMtmPnlUsd:pnl(0),provenance:'SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED'});
const base={schema:'stable4-live-dd-source-binding/v1',runner:'HYPE',runtimeSha:b,accountingSourceSha:a,baselineAt:now-1000,ownerGoalId:'8f987580-4c83-4838-b18f-92c4c2f256bf',issuedAt:now,orderAuthority:false,resetsAccounting:false} as const;
const evidence={source:'SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE',status:'RECONCILED',baselineAt:now-1000};
test('separate Runner source uses the same persistent accounting history without granting orders',()=>{
 const input={runner:'HYPE',runtimeSha:b,accountingSourceSha:a,baselineAt:now-1000,now};
 const binding=validateStable4DdSourceBinding(base,input);
 assert.equal(binding.orderAuthority,false);assert.equal(binding.resetsAccounting,false);
 const raw={schema:'stable4-cumulative-dd-ledger/v1',state:first,liveEvidence:evidence};
 assert.throws(()=>assertStable4EntryDd(raw,'HYPE',b,now),/SOURCE_UNAVAILABLE/);
 assert.doesNotThrow(()=>assertStable4EntryDd(raw,'HYPE',b,now,binding));
 assert.equal(raw.state,first);
 for(const patch of [{runner:'V4'},{runtimeSha:a},{accountingSourceSha:b},{baselineAt:now},{resetsAccounting:true},{orderAuthority:true},{issuedAt:now+1}]){
  assert.throws(()=>validateStable4DdSourceBinding({...base,...patch},input),/SOURCE_BINDING_INVALID/);
 }
 assert.throws(()=>stable4DdSourceBindingPath('../HYPE',b),/CONTEXT_INVALID/);
});
test('source release, restart and UTC rollover cannot erase already observed DD',()=>{
 const loss=advanceRunnerCumulativeDd(first,{atMs:now,exactReleaseSha:a,proofId:'loss-unit',accountEquityUsd:69,externalNetFlowUsd:0,netMtmPnlUsd:pnl(-31),provenance:'SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED'});
 const raw=JSON.parse(JSON.stringify({schema:'stable4-cumulative-dd-ledger/v1',state:loss,liveEvidence:evidence}));
 assert.throws(()=>assertStable4EntryDd(raw,'HYPE',b,now,base),/MAX_DD_EXCEEDED/);
 const next=advanceRunnerCumulativeDd(loss,{atMs:now+86400000,exactReleaseSha:a,proofId:'next-day-unit',accountEquityUsd:100,externalNetFlowUsd:0,netMtmPnlUsd:pnl(0),provenance:'SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED'});
 assert.equal(next.runners.HYPE.maximumDd,loss.runners.HYPE.maximumDd);
 assert.throws(()=>assertStable4EntryDd({...raw,state:next},'HYPE',b,now+86400000,base),/MAX_DD_EXCEEDED/);
});
