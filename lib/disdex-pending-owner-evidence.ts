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
 const q102Proofs=q102ProofsFromIndependentEvidence(orders,records.Q102_STATE.value,records.Q102_HEARTBEAT.value,
   records.Q102_MARKER.raw??'',now,manifest.pins.Q102);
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
  for(const key of required){
   const record=records[key];
   if(record.raw===undefined||hash(await readFile(record.path,'utf8'))!==hash(record.raw)){
    throw Error('PENDING_OWNER_STATE_CHANGED_DURING_PROOF');
   }
  }
 }};
}
