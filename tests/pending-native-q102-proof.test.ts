import {strict as A} from 'node:assert';
import test from 'node:test';
import {pendingNativeQ102Proof,validateQ102Worker} from '../lib/disdex-pending-owner-evidence';
import {validateOwnedPendingVenue} from '../lib/disdex-pending-owned-venue';
const H=3600000,now=500*H+1800000,sha='a'.repeat(40),unit='disdex-quality102-causal-v1@'+sha+'.service',cwd='/home/deploy/disdex-trading/releases/'+sha,id='q102-stop-'+'b'.repeat(22);
function sample():any{
 const q=10,price=10.4,orderId=123,side='BUY',symbol='TESTUSDT';
 const plan={clientOrderId:id,side,symbol,quantity:q,stopPrice:price,reduceOnly:true};
 const tick={schema:'disdex-runner-tick/v1',runnerId:'QUALITY102_CAUSAL_V1',runtimeSha:sha,expectedSha:sha,serviceUnit:unit,workingDirectory:cwd,mainPid:3,status:'held',outcome:'held',reason:'QUALITY102_CAUSAL_V1_POSITION_HELD',tickStartedAt:500*H+1800,tickCompletedAt:500*H+48000,newOrdersAllowed:false,ordersSent:0};
 const state={strategyId:'QUALITY102_CAUSAL_V1',version:1,mode:'LIVE',runtimeCommitSha:sha,updatedAt:498*H,lastReconciledAt:498*H+1200,initialDaemonReconciliation:{runtimeCommitSha:sha,completedAt:497*H+1000},position:{entryTs:498*H+1200,entryPrice:10,side:-1,quantity:q,symbol,hardStop:.045,stopLedger:{originalQuantity:q,fills:[],plans:[plan]},residentStop:{...plan,originalQuantity:q,protected:true,readBackStatus:'VERIFIED',orderId,lastReconciledAt:500*H+46000}}};
 return {state,tick,legacy:{schema:'disdex-runner-heartbeat/v1',mode:'MONITOR_ONLY',runtimeSha:'faa64802b343fb8815f99293f9b4084c12cc9233',expectedSha:'faa64802b343fb8815f99293f9b4084c12cc9233',serviceUnit:'disdex-quality102-causal-v1@faa64802b343fb8815f99293f9b4084c12cc9233.service',mainPid:0,safetyState:'BLOCKED'},marker:sha,sha,now,signedAge:1200,runtime:{unit,cwd,pid:3,boot:'c'.repeat(32),invocation:'d'.repeat(32),startedAt:496*H},positions:[{positionAmt:'-10',entryPrice:'10.0',notional:'-100',positionSide:'BOTH',symbol}],orders:[{...plan,origQty:'10',executedQty:'0',positionSide:'BOTH',type:'STOP_MARKET',status:'NEW',orderId}]};
}
test('only fresh signed rows establish present protection; hourly held tick proves identity only',()=>{const x=sample(),p=pendingNativeQ102Proof(x);A.equal(p.length,1);A.equal(p[0].side,'SHORT');const out=validateOwnedPendingVenue({positions:x.positions,orders:x.orders,states:{},runtimeSha:'f'.repeat(40),ownerPins:Object.fromEntries(['V12','Q102','PENGU','FET','V52','HYPE','IDLE','RESIDUAL'].map(k=>[k,sha])) as any,now,q102Proofs:p});A.equal(out.ownershipVerified,true);});
const deforms:Record<string,(x:any)=>void>={
 'old signed GET':x=>x.signedAge=30001,'unknown signed age':x=>x.signedAge=NaN,'future/negative signed age':x=>x.signedAge=-1,
 'missing native tick':x=>x.tick=undefined,'previous hour':x=>{x.tick.tickStartedAt-=H;x.tick.tickCompletedAt-=H;x.state.position.residentStop.lastReconciledAt-=H},'future native tick':x=>x.tick.tickCompletedAt=now+1,'unbound lifecycle':x=>x.state.initialDaemonReconciliation.runtimeCommitSha='0'.repeat(40),'unknown generation':x=>x.runtime.invocation='','prior boot tick':x=>x.runtime.startedAt=now-1000,'pid reused or wrong':x=>x.tick.mainPid=4,'unexpected legacy LIVE':x=>x.legacy.mode='LIVE','stale SHA masquerade':x=>x.tick.runtimeSha='0'.repeat(40),'marker drift':x=>x.marker='0'.repeat(40),'erroneous status':x=>x.tick.reason='FAILED','tick placed order':x=>x.tick.ordersSent=1,'pending intent':x=>x.state.pending={}, 'not current native readback':x=>x.state.position.residentStop.lastReconciledAt=x.tick.tickStartedAt-1,'unverified STOP':x=>x.state.position.residentStop.protected=false,'missing stop':x=>x.orders=[],'foreign STOP':x=>x.orders[0].clientOrderId='other','wrong exchange order id':x=>x.orders[0].orderId=999,'partial':x=>x.orders[0].executedQty='1','new status false':x=>x.orders[0].status='PARTIALLY_FILLED','not reduce-only':x=>x.orders[0].reduceOnly=false,'wrong trigger':x=>x.orders[0].stopPrice=11,'wrong stop direction':x=>x.orders[0].side='SELL','wrong qty':x=>x.orders[0].origQty='11','wrong position side':x=>x.positions[0].positionAmt='10','hedge side':x=>x.positions[0].positionSide='SHORT','old entry price':x=>x.positions[0].entryPrice=12, 'plan differs':x=>x.state.position.stopLedger.plans[0].stopPrice=12,'two STOPs':x=>x.orders.push({...x.orders[0],orderId:124}),'pending partial lifecycle':x=>x.state.position.stopLedger.fills=[{}],'other owner collision':x=>x.state.position.stopLedger.plans.push(x.state.position.stopLedger.plans[0]),'stock lane':x=>{x.positions[0].symbol=x.orders[0].symbol=x.state.position.symbol=x.state.position.residentStop.symbol=x.state.position.stopLedger.plans[0].symbol='AMZNUSDT'}
};for(const [why,f] of Object.entries(deforms))test(why+' refused',()=>{const x=sample();f(x);A.deepEqual(pendingNativeQ102Proof(x),[]);});
test('worker binding rejects wrapper substitution, other cgroup and non-child',()=>{
 const d='/home/deploy/disdex-trading/releases/'+'e'.repeat(40)+'/node_modules/tsx/dist',g='/system.slice/test.slice/'+unit,s='scripts/disdex-quality102-causal-v1-live-runner.ts',cmd=(v:string[])=>v.join('\0')+'\0';
 const mk=(pid:number,parentPid:number,v:string[])=>({pid,parentPid,uid:1000,directory:cwd,executable:'/usr/bin/node',group:'0::'+g+'\n',command:cmd(v)});
 const t={uid:1000,cwd,unit,cgroup:g,main:mk(2,1,['node',cwd+'/node_modules/.bin/tsx',s,'--daemon']),worker:mk(3,2,['/usr/bin/node','--require',d+'/preflight.cjs','--import','file://'+d+'/loader.mjs',s,'--daemon']),tsxDist:d};
 A.equal(validateQ102Worker(t),3);for(const patch of [{parentPid:99},{directory:'/tmp'},{executable:'/bin/node'},{uid:0},{group:'0::/unrelated/'+unit},{command:'node fake'},{pid:2}])A.throws(()=>validateQ102Worker({...t,worker:{...t.worker,...patch}}));
});

test('a legitimate fresh native held tick works at start and minute 59; previous hour cannot authorize minute 60 or 61',()=>{
 for(const [millis,ok] of [[48000,true],[59*60000,true],[60*60000,false],[61*60000,false]] as const){const x=sample();x.now=500*H+millis;A.equal(pendingNativeQ102Proof(x).length,ok?1:0);}
 const live=sample();live.now=501*H+60000;for(const k of ['tickStartedAt','tickCompletedAt'])live.tick[k]+=H;
 live.state.position.residentStop.lastReconciledAt+=H;A.equal(pendingNativeQ102Proof(live).length,1);
 const inFlight=sample();inFlight.tick.status='started';inFlight.tick.tickCompletedAt=undefined;A.deepEqual(pendingNativeQ102Proof(inFlight),[]);
});
test('current LIVE heartbeat contradiction cannot borrow the retired monitor exception',()=>{const x=sample();x.legacy.runtimeSha=sha;x.legacy.expectedSha=sha;x.legacy.mode='LIVE';A.deepEqual(pendingNativeQ102Proof(x),[]);});


function entrySample() {
 const x=sample();
 Object.assign(x.tick,{status:'completed',outcome:'completed',reason:'QUALITY102_CAUSAL_V1_ENTRY_FILLED',newOrdersAllowed:true,ordersSent:1});
 x.state.position.entryTs=x.tick.tickStartedAt+500;
 return x;
}
test('the fill tick also proves ownership when a fresh signed read verifies the full resident STOP',()=>{
 const x=entrySample(),p=pendingNativeQ102Proof(x);
 A.equal(p.length,1);
 const owners=Object.fromEntries(['V12','Q102','PENGU','FET','V52','HYPE','IDLE','RESIDUAL'].map(k=>[k,sha]));
 const result=validateOwnedPendingVenue({positions:x.positions,orders:x.orders,states:{},runtimeSha:'f'.repeat(40),ownerPins:owners as any,now,q102Proofs:p});
 A.equal(result.ownershipVerified,true);
});
test('a fill tick cannot attest an earlier position or an unconfirmed STOP',()=>{
 const wrongEntry=entrySample();wrongEntry.state.position.entryTs=wrongEntry.tick.tickStartedAt-1;
 A.deepEqual(pendingNativeQ102Proof(wrongEntry),[]);
 const absentStop=entrySample();absentStop.orders=[];
 A.deepEqual(pendingNativeQ102Proof(absentStop),[]);
 const wrongCounters=entrySample();wrongCounters.tick.ordersSent=0;
 A.deepEqual(pendingNativeQ102Proof(wrongCounters),[]);
});
