import {constants} from 'node:fs';
import {execFile} from 'node:child_process';
import {lstat,open,readFile,readlink,realpath} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {dirname} from 'node:path';
import {promisify} from 'node:util';
import {resolveResidentStopOwnerPins,v4ProofsFromIndependentEvidence,v4ProofsFromBoundLedger,q102ProofsFromIndependentEvidence,observeResidentProtection} from './resident-stop-observation';
import type {ResidentStopOwnerPins} from './resident-stop-observation';
import type {validateOwnedPendingVenue} from './disdex-pending-owned-venue';
import {parseV4SystemdShow} from './v12-v4-peer-service-attestation';

type Row=Record<string,any>;
const MANIFEST='/etc/disdex/runner-pins.json';
const PATHS:Record<string,string>={
 PENGU:'/var/lib/disdex/pengu-dual-ls-v2/runner-live.json',
 FET:'/var/lib/disdex/fet-brk48-residual/state.json',
 HYPE:'/var/lib/disdex/hype-zec-long/runner.json',
 IDLE:'/var/lib/disdex/idle-priority/state.json',
 RESIDUAL:'/var/lib/disdex/idle-priority/residual-long-state.json',
 V4_LEDGER:'/var/lib/disdex/v12-v4/orders.json',
 V4_HEARTBEAT:'/var/lib/disdex/runner-health/heartbeats/v12-v4.json',
 V4_RUNNER_HEARTBEAT:'/var/lib/disdex/v12-v4/heartbeat.json',
 Q102_TICK:'/var/lib/disdex/runner-health/ticks/quality102-causal-v1.json',
 Q102_STATE:'/var/lib/disdex/quality102-causal-v1/state.json',
 Q102_HEARTBEAT:'/var/lib/disdex/runner-health/heartbeats/quality102-causal-v1.json',
 V52_STATE:'/var/lib/disdex/v52-aster-only/runner-live.json',
 MARGIN:'/var/lib/disdex/shared/margin-risk/guard-live.json',
};
function hash(raw:string){return createHash('sha256').update(raw).digest('hex');}
const exec=promisify(execFile);
type V4Runtime={unit:string;pid:number;cwd:string};

/** A peer's entry block does not release or reassign a verified resident STOP. */
export function pendingV4OwnerProofs(
 orders:Row[],ledger:Row|undefined,heartbeat:Row|undefined,marker:string,now:number,sha:string,runtime:V4Runtime,
){
 const unit=`disdex-v12-v4@${sha}.service`,cwd=`/home/deploy/disdex-trading/releases/${sha}`;
 const peerUnavailable=/^V4_PEER_ATTESTATION_RETRY_REQUIRED:V4_PEER_UNIT_NOT_RUNNING_OR_WRONG_SHA:disdex-(?:pengu-dual-ls-v2|hype-long|idle-priority-short|quality102-causal-v1|v52-aster-only|fet-brk48)@[a-f0-9]{40}\.service$/;
 const ownHealthy=heartbeat?.safetyState==='HEALTHY'&&Number.isSafeInteger(heartbeat.lastTickAt)&&
  heartbeat.lastTickAt>0&&heartbeat.lastTickAt<=now&&now-heartbeat.lastTickAt<=180000;
 const ownPeerBlock=heartbeat?.safetyState==='BLOCKED'&&peerUnavailable.test(heartbeat.reason);
 if(!/^[a-f0-9]{40}$/.test(sha)||runtime.unit!==unit||runtime.cwd!==cwd||!Number.isSafeInteger(runtime.pid)||runtime.pid<1||
   heartbeat?.schema!=='disdex-v12-v4-runner-heartbeat/v1'||heartbeat.releaseSha!==sha||
   heartbeat.runtimeSha!==sha||heartbeat.expectedSha!==sha||heartbeat.serviceUnit!==unit||
   heartbeat.workingDirectory!==cwd||heartbeat.mainPid!==runtime.pid||heartbeat.mode!=='LIVE'||
   heartbeat.operationMode!=='CERTIFIED'||heartbeat.liveEnabled!==true||heartbeat.limitedLive!==false||
   heartbeat.orderEnabled!==false||!(ownHealthy||ownPeerBlock)||
   !Number.isSafeInteger(heartbeat.heartbeatAt)||heartbeat.heartbeatAt>now||now-heartbeat.heartbeatAt>180000||
   ledger?.schema!==2||ledger.state?.initial?.holdProtected!==false||ledger.state?.executionReview!=null)
  return [];
 return v4ProofsFromBoundLedger(orders,ledger,marker,sha).filter(proof=>{
  const intent=ledger.intents?.[proof.stopClientOrderId];
  const leg=ledger.state.legs?.[intent?.legId];
  const order=orders.find(row=>row.clientOrderId===proof.stopClientOrderId);
  return intent?.action==='STOP'&&intent.stage==='ACKNOWLEDGED'&&leg?.status==='OPEN'&&
   leg.qty===proof.quantity&&ledger.protections?.[intent.legId]?.stopClientOrderId===proof.stopClientOrderId&&
   order?.status==='NEW'&&Number(order.executedQty)===0;
 });
}

type RuntimeProcess={pid:number;parentPid:number;directory:string;uid:number;command:string;group:string;executable:string};
export function pendingV4WorkerPid(input:{unit:string;cwd:string;uid:number;main:RuntimeProcess;worker?:RuntimeProcess;tsxDist?:string}):number {
 const {unit,cwd,uid,main,worker,tsxDist}=input;
 const fail=():never=>{throw Error('PENDING_OWNER_V4_RUNTIME_UNVERIFIED');};
 const checked=(p:RuntimeProcess)=>p.directory===cwd&&p.uid===uid&&p.executable==='/usr/bin/node'&&
  p.group.trim().split('\n').some(line=>line.endsWith('/'+unit));
 const command=(args:string[])=>args.join('\0')+'\0';
 const script='scripts/v12-v4-production-runner.ts';
 if(!checked(main))return fail();
 if(main.command===command(['/usr/bin/node','--import',cwd+'/node_modules/tsx/dist/loader.mjs',cwd+'/'+script,'--daemon']))
  return worker&&worker.pid!==main.pid?fail():main.pid;
 if(!worker||!tsxDist||!checked(worker)||worker.parentPid!==main.pid||worker.group!==main.group||
    main.command!==command(['node',cwd+'/node_modules/.bin/tsx',script,'--daemon'])||
    worker.command!==command(['/usr/bin/node','--require',tsxDist+'/preflight.cjs',
      '--import',new URL(tsxDist+'/loader.mjs','file:///').href,script,'--daemon']))return fail();
 return worker.pid;
}

async function runtimeProcess(pid:number):Promise<RuntimeProcess>{
 const proc='/proc/'+pid;
 const [directory,command,identity,status,group,executable]=await Promise.all([
  readlink(proc+'/cwd'),readFile(proc+'/cmdline','utf8'),lstat(proc),readFile(proc+'/status','utf8'),
  readFile(proc+'/cgroup','utf8'),readlink(proc+'/exe'),
 ]);
 return {pid,parentPid:Number(/^PPid:\s+(\d+)$/m.exec(status)?.[1]),directory,uid:identity.uid,command,group,executable};
}

async function observeV4Runtime(sha:string,heartbeatPid:unknown):Promise<V4Runtime>{
 const unit=`disdex-v12-v4@${sha}.service`,cwd=`/home/deploy/disdex-trading/releases/${sha}`;
 const {stdout}=await exec('/usr/bin/systemctl',['show',unit,'--no-pager',
  '--property=Id,ActiveState,SubState,MainPID,WorkingDirectory,ExecStart'],{timeout:5000});
 const {mainPid}=parseV4SystemdShow(stdout,unit,Date.now());
 const [main,mark]=await Promise.all([runtimeProcess(mainPid),lstat(cwd+'/.disdex-release-sha')]);
 const uid=process.getuid?.();
 if(uid===undefined||!mark.isFile()||mark.isSymbolicLink()||mark.uid!==0||(mark.mode&0o222)!==0||
    typeof heartbeatPid!=='number'||!Number.isSafeInteger(heartbeatPid)||heartbeatPid<1)
  throw Error('PENDING_OWNER_V4_RUNTIME_UNVERIFIED');
 let worker,tsxDist;
 if(heartbeatPid!==mainPid){
  const cli=await realpath(cwd+'/node_modules/.bin/tsx');
  if(!/^\/home\/deploy\/disdex-trading\/releases\/[a-f0-9]{40}\/node_modules\/tsx\/dist\/cli\.mjs$/.test(cli))
   throw Error('PENDING_OWNER_V4_RUNTIME_UNVERIFIED');
  tsxDist=dirname(cli);
  const files=await Promise.all([cli,tsxDist+'/preflight.cjs',tsxDist+'/loader.mjs'].map(path=>lstat(path)));
  if(files.some(file=>!file.isFile()||file.uid!==0||(file.mode&0o022)!==0))
   throw Error('PENDING_OWNER_V4_RUNTIME_UNVERIFIED');
  worker=await runtimeProcess(heartbeatPid);
 }
 return {unit,pid:pendingV4WorkerPid({unit,cwd,uid,main,worker,tsxDist}),cwd};
}


type NativeQ102Runtime={unit:string;cwd:string;pid:number;boot:string;invocation:string;startedAt:number};
const qscript='scripts/disdex-quality102-causal-v1-live-runner.ts';
const legacyQSha='faa64802b343fb8815f99293f9b4084c12cc9233';
const qUnit=(sha:string)=>'disdex-quality102-causal-v1@'+sha+'.service';
const qCwd=(sha:string)=>'/home/deploy/disdex-trading/releases/'+sha;
function isLegacyMonitor(x:any){return x?.schema==='disdex-runner-heartbeat/v1'&&x.mode==='MONITOR_ONLY'&&
 x.runtimeSha===legacyQSha&&x.expectedSha===legacyQSha&&x.serviceUnit===qUnit(legacyQSha)&&x.mainPid===0&&x.safetyState==='BLOCKED';}
const qtime=(x:unknown):x is number=>typeof x==='number'&&Number.isSafeInteger(x)&&x>0;
const qnum=(x:unknown):number=>typeof x==='number'&&Number.isFinite(x)?x:
 typeof x==='string'&&/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(x)&&Number.isFinite(Number(x))?Number(x):NaN;
const orderKey=(v:unknown)=>typeof v==='number'&&Number.isSafeInteger(v)&&v>0?String(v):
 typeof v==='string'&&/^[1-9][0-9]{0,20}$/.test(v)?v:undefined;

/** Unit and direct TypeScript worker are checked together, never inferred from a heartbeat alone. */
export function validateQ102Worker(x:{uid:number;cwd:string;unit:string;cgroup:string;main:RuntimeProcess;worker:RuntimeProcess;tsxDist:string}):number{
 const {uid,cwd,unit,cgroup,main,worker,tsxDist}=x, cmd=(args:string[])=>args.join('\0')+'\0';
 const good=(p:RuntimeProcess)=>p.uid===uid&&p.directory===cwd&&p.executable==='/usr/bin/node'&&
   p.group.trim()==='0::'+cgroup&&Number.isSafeInteger(p.pid)&&p.pid>1;
 if(!cgroup.startsWith('/system.slice/')||!cgroup.endsWith('/'+unit)||!good(main)||!good(worker)||
    main.pid===worker.pid||worker.parentPid!==main.pid||
    main.command!==cmd(['node',cwd+'/node_modules/.bin/tsx',qscript,'--daemon'])||
    worker.command!==cmd(['/usr/bin/node','--require',tsxDist+'/preflight.cjs','--import',
      new URL(tsxDist+'/loader.mjs','file:///').href,qscript,'--daemon']))
   throw Error('PENDING_OWNER_Q102_WORKER_UNVERIFIED');
 return worker.pid;
}

async function q102NativeRuntime(sha:string,workerPid:unknown):Promise<NativeQ102Runtime>{
 const fail=():never=>{throw Error('PENDING_OWNER_Q102_RUNTIME_UNVERIFIED');};
 if(!/^[a-f0-9]{40}$/.test(sha)||sha===legacyQSha||!qtime(workerPid))return fail();
 const cwd=qCwd(sha),unit=qUnit(sha);
 const sys=async(args:string[])=>(await exec('/usr/bin/systemctl',args,{timeout:3500})).stdout.trim();
 const props=(s:string)=>Object.fromEntries(s.split('\n').map(line=>{const i=line.indexOf('=');return [line.slice(0,i),line.slice(i+1)];}));
 const [show,old,units,marker,cli,boot0,up]=await Promise.all([
   sys(['show',unit,'--property=Id,LoadState,ActiveState,SubState,MainPID,User,WorkingDirectory,ControlGroup,InvocationID,ExecMainStartTimestampMonotonic']),
   sys(['show',qUnit(legacyQSha),'--property=LoadState,ActiveState,SubState,MainPID']),
   sys(['list-units','--state=active,activating,reloading,deactivating','disdex-quality102-causal-v1@*.service','--no-legend','--plain','--no-pager']),
   lstat(cwd+'/.disdex-release-sha'),realpath(cwd+'/node_modules/.bin/tsx'),readFile('/proc/sys/kernel/random/boot_id','utf8'),readFile('/proc/uptime','utf8')]);
 const z=props(show),o=props(old),boot=boot0.trim().replace(/-/g,''),pid=Number(z.MainPID),uid=process.getuid?.();
 if(uid===undefined||uid<1||z.Id!==unit||z.LoadState!=='loaded'||z.ActiveState!=='active'||z.SubState!=='running'||
   z.User!=='deploy'||z.WorkingDirectory!==cwd||!qtime(pid)||!/^[a-f0-9]{32}$/.test(z.InvocationID)||
   !/^[a-f0-9]{32}$/.test(boot)||units.split('\n').length!==1||units.split(/\s+/)[0]!==unit||
   o.LoadState!=='masked'||o.ActiveState!=='inactive'||o.SubState!=='dead'||o.MainPID!=='0'||
   !marker.isFile()||marker.isSymbolicLink()||marker.uid!==0||(marker.mode&0o222)!==0||
   !/^\/home\/deploy\/disdex-trading\/releases\/[a-f0-9]{40}\/node_modules\/tsx\/dist\/cli\.mjs$/.test(cli))return fail();
 const dist=dirname(cli),names=[cli,dist+'/preflight.cjs',dist+'/loader.mjs',cwd+'/'+qscript];
 const files=await Promise.all(names.map(name=>lstat(name)));
 if(files.some(f=>!f.isFile()||f.isSymbolicLink()||f.uid!==0||(f.mode&0o022)!==0))return fail();
 const [main,worker]=await Promise.all([runtimeProcess(pid),runtimeProcess(workerPid)]);
 validateQ102Worker({uid,cwd,unit,cgroup:z.ControlGroup,main,worker,tsxDist:dist});
 const micro=Number(z.ExecMainStartTimestampMonotonic),uptime=Number(up.split(' ')[0]);
 if(!qtime(micro)||!Number.isFinite(uptime)||uptime<=0||micro/1e6>uptime)return fail();
 return {unit,cwd,pid:workerPid,boot,invocation:z.InvocationID,startedAt:Math.floor(Date.now()-uptime*1000+micro/1000)};
}

/** Clock for the authenticated GETs: the dedicated one-shot process is strictly older than ALL its reads. */
function qSignedAge(runtimeSha:string):number{
 const cwd=qCwd(runtimeSha),script=cwd+'/scripts/ops/root/disdex-pending-exposure-readonly-reconcile.ts';
 if(!/^[a-f0-9]{40}$/.test(runtimeSha)||process.cwd()!==cwd||process.execPath!=='/usr/bin/node'||
    process.argv.length!==3||process.argv[1]!==script||!['--verify-owned','--apply-refresh'].includes(process.argv[2]))return Infinity;
 return process.uptime()*1000;
}

export function pendingNativeQ102Proof(x:{positions:Row[];orders:Row[];state?:Row;tick?:Row;legacy?:Row;sha:string;marker:string;now:number;signedAge:number;runtime:NativeQ102Runtime}){
 const {positions,orders,state:s,tick:t,legacy,sha,marker,now,signedAge,runtime:r}=x,none=()=>[] as {symbol:string;side:'LONG'|'SHORT';quantity:number;price:number;stopClientOrderId:string}[];
 const held=t?.status==='held'&&t.outcome==='held'&&t.reason==='QUALITY102_CAUSAL_V1_POSITION_HELD'&&t.newOrdersAllowed===false&&t.ordersSent===0;
 const protectedEntry=t?.status==='completed'&&t.outcome==='completed'&&t.reason==='QUALITY102_CAUSAL_V1_ENTRY_FILLED'&&t.newOrdersAllowed===true&&t.ordersSent===1;
 if(!qtime(now)||!Number.isFinite(signedAge)||signedAge<0||signedAge>30000||!/^[a-f0-9]{40}$/.test(sha)||sha===legacyQSha||marker.trim()!==sha||!isLegacyMonitor(legacy)||
   r.unit!==qUnit(sha)||r.cwd!==qCwd(sha)||!qtime(r.pid)||!/^[a-f0-9]{32}$/.test(r.invocation)||!/^[a-f0-9]{32}$/.test(r.boot)||!qtime(r.startedAt)||
   t?.schema!=='disdex-runner-tick/v1'||t.runnerId!=='QUALITY102_CAUSAL_V1'||t.runtimeSha!==sha||t.expectedSha!==sha||t.serviceUnit!==r.unit||t.workingDirectory!==r.cwd||t.mainPid!==r.pid||
   (!held&&!protectedEntry)||
   !qtime(t.tickStartedAt)||!qtime(t.tickCompletedAt)||t.tickStartedAt<r.startedAt||t.tickCompletedAt<t.tickStartedAt||t.tickCompletedAt>now||
   Math.floor(t.tickStartedAt/3600000)!==Math.floor(now/3600000)||t.tickCompletedAt-t.tickStartedAt>180000||
   s?.version!==1||s.mode!=='LIVE'||s.strategyId!=='QUALITY102_CAUSAL_V1'||s.runtimeCommitSha!==sha||s.pending!=null||
   s.initialDaemonReconciliation?.runtimeCommitSha!==sha||!qtime(s.initialDaemonReconciliation?.completedAt)||s.initialDaemonReconciliation.completedAt>now||
   !qtime(s.updatedAt)||s.updatedAt>now||!qtime(s.lastReconciledAt)||s.lastReconciledAt>now)return none();
 const p=s.position,stop=p?.residentStop,ledger=p?.stopLedger,plan=ledger?.plans?.[0],symbol=p?.symbol,
   side=p?.side===-1?'SHORT':p?.side===1?'LONG':undefined,exit=side==='SHORT'?'BUY':'SELL',q=qnum(p?.quantity),ep=qnum(p?.entryPrice),h=qnum(p?.hardStop),pr=qnum(stop?.stopPrice),id=stop?.clientOrderId,oid=orderKey(stop?.orderId);
 if(!side||typeof symbol!=='string'||!/^[A-Z0-9]+USDT$/.test(symbol)||/^(AMZN|META|MSFT|NVDA|TSLA)USDT$/.test(symbol)||!qtime(p.entryTs)||p.entryTs>t.tickCompletedAt||(protectedEntry&&p.entryTs<t.tickStartedAt)||
   !(q>0&&ep>0&&h>0&&h<=.15&&pr>0)||!oid||!/^q102-stop-[a-f0-9]{22}$/.test(id??'')||
   stop.protected!==true||stop.readBackStatus!=='VERIFIED'||!qtime(stop.lastReconciledAt)||stop.lastReconciledAt<t.tickStartedAt||stop.lastReconciledAt>t.tickCompletedAt||
   stop.symbol!==symbol||stop.side!==exit||qnum(stop.quantity)!==q||qnum(stop.originalQuantity)!==q||
   qnum(ledger?.originalQuantity)!==q||!Array.isArray(ledger?.fills)||ledger.fills.length!==0||!Array.isArray(ledger?.plans)||ledger.plans.length!==1||
   plan?.clientOrderId!==id||plan?.symbol!==symbol||plan?.side!==exit||plan?.reduceOnly!==true||qnum(plan?.quantity)!==q||qnum(plan?.stopPrice)!==pr)return none();
 const vv=positions.filter(row=>row.symbol===symbol&&qnum(row.positionAmt)!==0),oo=orders.filter(row=>row.symbol===symbol||row.clientOrderId===id||orderKey(row.orderId)===oid);
 if(vv.length!==1||oo.length!==1)return none();
 const v=vv[0],o=oo[0],tol=Math.max(1e-8,ep*.0002);
 if(v.positionSide!=='BOTH'||qnum(v.positionAmt)!==(side==='SHORT'?-q:q)||qnum(v.entryPrice)!==ep||!Number.isFinite(qnum(v.notional))||qnum(v.notional)===0||
   o.symbol!==symbol||o.positionSide!=='BOTH'||o.side!==exit||o.type!=='STOP_MARKET'||o.status!=='NEW'||o.reduceOnly!==true||o.clientOrderId!==id||
   orderKey(o.orderId)!==oid||qnum(o.origQty)!==q||qnum(o.executedQty)!==0||qnum(o.stopPrice)!==pr||
   (side==='SHORT'?pr>ep*(1+h)+tol:pr<ep*(1-h)-tol))return none();
 return [{symbol,side:side as 'SHORT'|'LONG',quantity:q,price:pr,stopClientOrderId:id}];
}
export function validatePendingPinMetadata(input:{uid:number;mode:number;regular:boolean;symlink:boolean;
 parentUid:number;parentMode:number;parentDirectory:boolean;parentSymlink:boolean}):void {
 if(input.uid!==0||!input.regular||input.symlink||(input.mode&0o022)!==0
   ||input.parentUid!==0||!input.parentDirectory||input.parentSymlink||(input.parentMode&0o022)!==0){
  throw Error('PENDING_OWNER_PIN_FILE_UNTRUSTED');
 }
}

async function canonicalManifest(){
 const target=await lstat(MANIFEST),parent=await lstat(dirname(MANIFEST));
 const fd=await open(MANIFEST,constants.O_RDONLY|constants.O_NOFOLLOW);
 try{
  const actual=await fd.stat();
  validatePendingPinMetadata({uid:actual.uid,mode:actual.mode,regular:actual.isFile(),symlink:target.isSymbolicLink(),
   parentUid:parent.uid,parentMode:parent.mode,parentDirectory:parent.isDirectory(),parentSymlink:parent.isSymbolicLink()});
  if(actual.ino!==target.ino||actual.dev!==target.dev)throw Error('PENDING_OWNER_PIN_REPLACED');
  const raw=await fd.readFile('utf8'),manifest=JSON.parse(raw);
  if(manifest.target!=='professional-dismanager.net')throw Error('PENDING_OWNER_PIN_TARGET_MISMATCH');
  return {raw,pins:resolveResidentStopOwnerPins(manifest)};
 }finally{await fd.close();}
}

export type PendingOwnerEvidence={input:Parameters<typeof validateOwnedPendingVenue>[0];verifyUnchanged:()=>Promise<void>};

/** Reads no private credentials and never writes the shared observer/state. */
export async function collectPendingOwnerEvidence(positions:Row[],orders:Row[],runtimeSha:string):Promise<PendingOwnerEvidence>{
 const manifest=await canonicalManifest();
 const paths={...PATHS,
  V4_MARKER:`/home/deploy/disdex-trading/releases/${manifest.pins.V12}/.disdex-release-sha`,
  Q102_MARKER:`/home/deploy/disdex-trading/releases/${manifest.pins.Q102}/.disdex-release-sha`};
 const records:Record<string,{path:string;raw?:string;value?:Row}>={};
 await Promise.all(Object.entries(paths).map(async([key,path])=>{
  try{
   const st=await lstat(path);
   if(!st.isFile()||st.isSymbolicLink()||(st.mode&0o002)!==0)throw Error('not trusted state');
   const raw=await readFile(path,'utf8');
   records[key]={path,raw,value:key.endsWith('_MARKER')?undefined:JSON.parse(raw)};
  }catch{records[key]={path};}
 }));
 const now=Date.now();
 const states=Object.fromEntries(['PENGU','FET','HYPE','IDLE','RESIDUAL'].map(key=>[key,records[key].value??{}]));
 let v4Proofs=v4ProofsFromIndependentEvidence(orders,records.V4_LEDGER.value,records.V4_HEARTBEAT.value,
   records.V4_MARKER.raw??'',now,manifest.pins.V12);
 let v4Runtime:V4Runtime|undefined;
 if(v4Proofs.length===0&&orders.some(order=>/^v12-v4-[a-f0-9]{28}$/.test(order.clientOrderId??''))){
  const runtime=await observeV4Runtime(manifest.pins.V12,records.V4_RUNNER_HEARTBEAT.value?.mainPid);
  v4Proofs=pendingV4OwnerProofs(orders,records.V4_LEDGER.value,records.V4_RUNNER_HEARTBEAT.value,
   records.V4_MARKER.raw??'',Date.now(),manifest.pins.V12,runtime);
  if(v4Proofs.length>0)v4Runtime=runtime;
 }
 let q102Proofs=q102ProofsFromIndependentEvidence(orders,records.Q102_STATE.value,records.Q102_HEARTBEAT.value,
   records.Q102_MARKER.raw??'',now,manifest.pins.Q102);
 let nativeQ:NativeQ102Runtime|undefined;
 if(q102Proofs.length===0&&isLegacyMonitor(records.Q102_HEARTBEAT.value)&&orders.some(o=>/^q102-stop-[a-f0-9]{22}$/.test(o.clientOrderId??''))){
  const tick=records.Q102_TICK.value,sha=manifest.pins.Q102;
  const rt=await q102NativeRuntime(sha,tick?.mainPid);
  q102Proofs=pendingNativeQ102Proof({positions,orders,state:records.Q102_STATE.value,tick,legacy:records.Q102_HEARTBEAT.value,
    marker:records.Q102_MARKER.raw??'',now:Date.now(),signedAge:qSignedAge(runtimeSha),sha,runtime:rt});
  if(q102Proofs.length)nativeQ=rt;
 }
 const input={positions,orders,states,runtimeSha,ownerPins:manifest.pins as ResidentStopOwnerPins,now,
  v4Proofs,q102Proofs,v52State:records.V52_STATE.value,margin:records.MARGIN.value};
 const observation=observeResidentProtection(positions,orders,states,runtimeSha,now,v4Proofs,q102Proofs,manifest.pins);
 const required=new Set<string>();
 for(const row of observation.positions){
  if(row.strategy==='V12_V4')for(const key of ['V4_LEDGER',v4Runtime?'V4_RUNNER_HEARTBEAT':'V4_HEARTBEAT','V4_MARKER'])required.add(key);
  else if(row.strategy==='Q102')for(const key of ['Q102_STATE','Q102_HEARTBEAT','Q102_MARKER'])required.add(key);
  else if(row.strategy==='V52')for(const key of ['V52_STATE','MARGIN'])required.add(key);
  else if(Object.hasOwn(records,row.strategy))required.add(row.strategy);
 }
 return {input,verifyUnchanged:async()=>{
  const current=await canonicalManifest();
  if(hash(current.raw)!==hash(manifest.raw))throw Error('PENDING_OWNER_PIN_CHANGED_DURING_PROOF');
  if(v4Runtime){
   const observed=await observeV4Runtime(manifest.pins.V12,records.V4_RUNNER_HEARTBEAT.value?.mainPid);
   if(observed.pid!==v4Runtime.pid)throw Error('PENDING_OWNER_V4_RUNTIME_CHANGED_DURING_PROOF');
  }
  if(nativeQ){
   const rt=await q102NativeRuntime(manifest.pins.Q102,nativeQ.pid);
   if(qSignedAge(runtimeSha)>30000||rt.boot!==nativeQ.boot||rt.invocation!==nativeQ.invocation||rt.pid!==nativeQ.pid||
      Math.floor(Date.now()/3600000)!==Math.floor(Number(records.Q102_TICK.value?.tickStartedAt)/3600000))
    throw Error('PENDING_OWNER_Q102_GENERATION_OR_SIGNED_SNAPSHOT_CHANGED');
   required.add('Q102_TICK');
  }
  for(const key of required){
   const record=records[key];
   if(record.raw===undefined||hash(await readFile(record.path,'utf8'))!==hash(record.raw)){
    throw Error('PENDING_OWNER_STATE_CHANGED_DURING_PROOF');
   }
  }
 }};
}
