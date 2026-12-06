import test from 'node:test';import assert from 'node:assert/strict';
import {validateRunnerBundleActivation,RUNNER_ORDER_PERMIT_RUNNERS} from '../lib/runner-order-permit';
const now=1800000000000,sha='a'.repeat(40),plan='b'.repeat(64),hold='c'.repeat(64),goal='8f987580-4c83-4838-b18f-92c4c2f256bf';
const permit:any={runner:'V52',approvedSha:sha,planSha256:'d'.repeat(64),approvalId:goal,killSwitchSha256:hold,bundleActivationPlanSha256:plan,expiresAt:now+10000};
function marker():any{return {schema:'disdex-runner-bundle-activation/v1',operator:'disdex-runner-bundle-order-enable',scope:'STABLE4_SCOPED_RUNNERS',executionPlanSha256:plan,approvalId:goal,killSwitchSha256:hold,active:true,issuedAt:now,expiresAt:now+10000,
 runners:RUNNER_ORDER_PERMIT_RUNNERS.map(runner=>({runner,sourceSha:sha,planSha256:'d'.repeat(64)}))};}
test('one Root bundle commit binds all six permits and never grants HYPE scope',()=>{
 assert.doesNotThrow(()=>validateRunnerBundleActivation(marker(),permit,now));
 const x=marker();x.runners.push({runner:'HYPE_TREND_LONG',sourceSha:sha,planSha256:'d'.repeat(64)});assert.throws(()=>validateRunnerBundleActivation(x,permit,now));
});
test('missing member, wrong goal/hold/plan/runtime, inactive and expired marker fail',()=>{
 for(const change of [(m:any)=>m.runners.pop(),(m:any)=>m.active=false,(m:any)=>m.approvalId='8b007d5a-f46c-4752-9f71-70d3967712c0',(m:any)=>m.killSwitchSha256='f'.repeat(64),(m:any)=>m.executionPlanSha256='f'.repeat(64),(m:any)=>m.runners.find((r:any)=>r.runner==='V52').sourceSha='f'.repeat(40),(m:any)=>m.expiresAt=now-1]){
  const m=marker();change(m);assert.throws(()=>validateRunnerBundleActivation(m,permit,now));
 }
});
