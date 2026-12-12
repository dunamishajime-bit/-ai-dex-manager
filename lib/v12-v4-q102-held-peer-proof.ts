/** V4 scoped Q102 position age proof, used only with complete signed account reads.
 * No network, state writes, or order authority. Do not use in startup/flat recovery.
 * Native Q102 predicate and Linux process attestation are kept aligned with
 * proven pending owner evidence source 341586b0251c2b42b481269a358fe03a2fb82d19.
 */
import type {V4PeerSource,V4PeerLineageMode} from "./v12-v4-peer-state-owners";
type Row=Record<string,any>;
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
const heldQuoteBlocked=(tick?:Row)=>tick?.status==='blocked-local'&&tick.outcome==='blocked-local'&&
 tick.reason==='Q102 active mark quote is stale or invalid.';

function verifiedPositionAndStop(x:{positions:Row[];orders:Row[];state?:Row;tick?:Row;legacy?:Row;sha:string;marker:string;now:number;signedAge:number;runtime:NativeQ102Runtime;tickHour?:number}){
 const {positions,orders,state:s,tick:t,legacy,sha,marker,now,signedAge,runtime:r}=x,none=()=>[] as {symbol:string;side:'LONG'|'SHORT';quantity:number;price:number;stopClientOrderId:string}[];
 if(!qtime(now)||!Number.isFinite(signedAge)||signedAge<0||signedAge>30000||!/^[a-f0-9]{40}$/.test(sha)||sha===legacyQSha||marker.trim()!==sha||!isLegacyMonitor(legacy)||
   r.unit!==qUnit(sha)||r.cwd!==qCwd(sha)||!qtime(r.pid)||!/^[a-f0-9]{32}$/.test(r.invocation)||!/^[a-f0-9]{32}$/.test(r.boot)||!qtime(r.startedAt)||
   t?.schema!=='disdex-runner-tick/v1'||t.runnerId!=='QUALITY102_CAUSAL_V1'||t.runtimeSha!==sha||t.expectedSha!==sha||t.serviceUnit!==r.unit||t.workingDirectory!==r.cwd||t.mainPid!==r.pid||
   (!(t.status==='held'&&t.outcome==='held'&&t.reason==='QUALITY102_CAUSAL_V1_POSITION_HELD')&&!heldQuoteBlocked(t))||
   t.newOrdersAllowed!==false||t.ordersSent!==0||
   !qtime(t.tickStartedAt)||!qtime(t.tickCompletedAt)||t.tickStartedAt<r.startedAt||t.tickCompletedAt<t.tickStartedAt||t.tickCompletedAt>now||
   Math.floor(t.tickStartedAt/3600000)!==(x.tickHour??Math.floor(now/3600000))||t.tickCompletedAt-t.tickStartedAt>180000||
   s?.version!==1||s.mode!=='LIVE'||s.strategyId!=='QUALITY102_CAUSAL_V1'||s.runtimeCommitSha!==sha||s.pending!=null||
   s.initialDaemonReconciliation?.runtimeCommitSha!==sha||!qtime(s.initialDaemonReconciliation?.completedAt)||s.initialDaemonReconciliation.completedAt>now||
   !qtime(s.updatedAt)||s.updatedAt>now||!qtime(s.lastReconciledAt)||s.lastReconciledAt>now)return none();
 const p=s.position,stop=p?.residentStop,ledger=p?.stopLedger,plan=ledger?.plans?.[0],symbol=p?.symbol,
   side=p?.side===-1?'SHORT':p?.side===1?'LONG':undefined,exit=side==='SHORT'?'BUY':'SELL',q=qnum(p?.quantity),ep=qnum(p?.entryPrice),h=qnum(p?.hardStop),pr=qnum(stop?.stopPrice),id=stop?.clientOrderId,oid=orderKey(stop?.orderId);
 if(!side||typeof symbol!=='string'||!/^[A-Z0-9]+USDT$/.test(symbol)||/^(AMZN|META|MSFT|NVDA|TSLA)USDT$/.test(symbol)||!qtime(p.entryTs)||p.entryTs>t.tickCompletedAt||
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

type ReadField="pin"|"marker"|"state"|"legacy"|"tick";
export type V4HeldQ102KernelInput={
 source:V4PeerSource|undefined;mode:V4PeerLineageMode|undefined;positions:Row[];orders:Row[];
 capturedAt:number;clock:()=>number;
 read:(field:ReadField,sha:string)=>Promise<string>;
 attest:(sha:string,pid:number)=>Promise<NativeQ102Runtime>;
};
export type V4FreshQ102HeldProof={readonly kind:"Q102_HELD_STOP_VERIFIED"}|
 {readonly kind:"Q102_HELD_HOUR_WAIT_ONLY"|"Q102_HELD_QUOTE_WAIT_ONLY";readonly waitUntil:number};
const proofScope=new WeakMap<V4FreshQ102HeldProof,{source:V4PeerSource;capturedAt:number;hour:number;raw:string;waitOnly:boolean;sha:string;pid:number;native:NativeQ102Runtime;records:readonly string[]}>();
const BOUNDARY_WAIT_MS=180000;
const HOUR_MS=3600000;
const hour=(clock:number)=>Math.floor(clock/HOUR_MS);
const signedWindow=(capturedAt:number,at:number)=>qtime(capturedAt)&&qtime(at)&&capturedAt<=at&&at-capturedAt<=30000;
const validLegacyFree=(r:Row)=>!r.pending&&!r.pendingOrder&&!r.manualReview&&!r.manualReviewReason&&!r.executionReview&&!r.bootstrapRequired;
async function collectWithHourMode(x:V4HeldQ102KernelInput,allowWait:boolean):Promise<V4FreshQ102HeldProof|undefined>{
 const initialAt=x.clock(),v=x.source,age=initialAt-(v?.raw.updatedAt??NaN);
 if(x.mode!=="ATTEST_EACH_PEER"||!v||v.kind!=="Q102"||!qtime(v.raw.updatedAt)||age<=6*HOUR_MS||
   !v.raw.position||!validLegacyFree(v.raw)||!signedWindow(x.capturedAt,initialAt)||!v.service?.active||
   !/^[a-f0-9]{40}$/.test(v.programSha)||v.service.unit!==qUnit(v.programSha)||v.service.mainPid<=0||
   !qtime(v.service.observedAt)||v.service.observedAt>initialAt||initialAt-v.service.observedAt>15000)return;
 const sha=v.programSha;
 try{
  const fields=["pin","marker","state","legacy","tick"] as const;
  const records=()=>Promise.all(fields.map(k=>x.read(k,sha)));
  const first=await records(), manifest=JSON.parse(first[0]), state=JSON.parse(first[2]), legacy=JSON.parse(first[3]), tick=JSON.parse(first[4]);
  if(manifest?.schema!=="disdex-runner-pin-manifest/v1"||manifest.target!=="professional-dismanager.net"||
    manifest.runners?.QUALITY102_CAUSAL_V1?.sha!==sha||manifest.runners.QUALITY102_CAUSAL_V1.serviceUnit!==qUnit(sha)||
    JSON.stringify(state)!==JSON.stringify(v.raw)||!qtime(tick?.mainPid))return;
  const runtime=await x.attest(sha,tick.mainPid);
  const clock=x.clock(), currentHour=hour(initialAt), tickHour=hour(tick.tickStartedAt);
  const priorHour=tickHour!==currentHour, quoteBlocked=heldQuoteBlocked(tick), waitOnly=priorHour||quoteBlocked;
  // An unavailable price is grounds to pause entries, never to issue account-mark evidence.
  // A current-hour quote block needs a fresh signed read after at most three minutes.
  const waitUntil=priorHour?q102HeldHourWaitUntil(clock):Math.min(clock+BOUNDARY_WAIT_MS,(currentHour+1)*HOUR_MS);
  if(currentHour!==hour(clock)||(waitOnly&&!allowWait)||priorHour&&(tickHour!==currentHour-1||
    hour(tick.tickCompletedAt)!==tickHour||clock>=currentHour*HOUR_MS+BOUNDARY_WAIT_MS))return;
  const p=verifiedPositionAndStop({positions:x.positions,orders:x.orders,state,tick,legacy,sha,marker:first[1],
   now:clock,signedAge:clock-x.capturedAt,runtime,tickHour});
  if(p.length!==1)return;
  const [second,again]=await Promise.all([records(),x.attest(sha,tick.mainPid)]), at=x.clock();
  if(!signedWindow(x.capturedAt,at)||initialAt>at||hour(at)!==currentHour||waitOnly&&at>=waitUntil||
     again.boot!==runtime.boot||again.invocation!==runtime.invocation||again.pid!==runtime.pid||
     again.unit!==runtime.unit||again.cwd!==runtime.cwd||first.some((raw,i)=>raw!==second[i])||
     JSON.stringify(v.raw)!==JSON.stringify(state))return;
  const proof:V4FreshQ102HeldProof=waitOnly
   ?Object.freeze({kind:quoteBlocked?"Q102_HELD_QUOTE_WAIT_ONLY":"Q102_HELD_HOUR_WAIT_ONLY",waitUntil})
   :Object.freeze({kind:"Q102_HELD_STOP_VERIFIED"});
  proofScope.set(proof,{source:v,capturedAt:x.capturedAt,hour:currentHour,raw:JSON.stringify(state),waitOnly,sha,pid:tick.mainPid,native:runtime,records:first});
  return proof;
 }catch{return;}
}
export const collectFreshQ102Held=(x:V4HeldQ102KernelInput)=>collectWithHourMode(x,false);
export const collectQ102HeldForSignedAccount=(x:V4HeldQ102KernelInput)=>collectWithHourMode(x,true);
function matchesMode(p:V4FreshQ102HeldProof|undefined,source:V4PeerSource,at:number,capturedAt:number|undefined,wait:boolean){
 const scope=p&&proofScope.get(p);
 return !!scope&&scope.waitOnly===wait&&scope.source===source&&source.kind==="Q102"&&scope.hour===hour(at)&&
  scope.raw===JSON.stringify(source.raw)&&signedWindow(scope.capturedAt,at)&&
  (capturedAt===undefined||scope.capturedAt===capturedAt)&&(!wait||
   (p!==undefined&&p.kind!=="Q102_HELD_STOP_VERIFIED"&&at<p.waitUntil));
}
export const matchesFreshQ102Held=(p:V4FreshQ102HeldProof|undefined,source:V4PeerSource,at:number,capturedAt?:number)=>matchesMode(p,source,at,capturedAt,false);
export const matchesQ102HeldHourWait=(p:V4FreshQ102HeldProof|undefined,source:V4PeerSource,at:number,capturedAt:number)=>matchesMode(p,source,at,capturedAt,true);
export class V4Q102HourWait extends Error {
 constructor(readonly deadline:number,readonly proof?:V4FreshQ102HeldProof){
  super(proof?.kind==="Q102_HELD_QUOTE_WAIT_ONLY"?"V4_Q102_HELD_QUOTE_WAIT":"V4_Q102_HOURLY_CLOSED_TICK_WAIT");
 }
 retryAt(now:number){return Number.isSafeInteger(now)&&now<this.deadline?Math.min(60000,this.deadline-now):undefined;}
}
export const q102HeldHourWaitUntil=(at:number)=>hour(at)*HOUR_MS+BOUNDARY_WAIT_MS;

/** Read-only runtime dependency packaged in the same native V4 release. */
import {constants} from "node:fs";
import {execFile} from "node:child_process";
import {lstat,open,readFile,readlink,realpath} from "node:fs/promises";
import {dirname} from "node:path";
import {promisify} from "node:util";
const exec=promisify(execFile);
type RuntimeProcess={pid:number;parentPid:number;directory:string;uid:number;command:string;group:string;executable:string};
async function runtimeProcess(pid:number):Promise<RuntimeProcess>{
 const proc='/proc/'+pid;
 const [directory,command,identity,status,group,executable]=await Promise.all([
  readlink(proc+'/cwd'),readFile(proc+'/cmdline','utf8'),lstat(proc),readFile(proc+'/status','utf8'),
  readFile(proc+'/cgroup','utf8'),readlink(proc+'/exe'),
 ]);
 return {pid,parentPid:Number(/^PPid:\s+(\d+)$/m.exec(status)?.[1]),directory,uid:identity.uid,command,group,executable};
}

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


const heldPaths={pin:"/etc/disdex/runner-pins.json",state:"/var/lib/disdex/quality102-causal-v1/state.json",
 tick:"/var/lib/disdex/runner-health/ticks/quality102-causal-v1.json",legacy:"/var/lib/disdex/runner-health/heartbeats/quality102-causal-v1.json"};
type OwnershipMode={uid:number;gid:number;mode:number};
export function trustedV4HeldQ102Metadata(k:ReadField,parent:OwnershipMode,f:OwnershipMode,uid:number,gid:number){
 const ownedByRoot=k==="pin"||k==="marker"||k==="legacy";
 if(!Number.isSafeInteger(uid)||uid<1||!Number.isSafeInteger(gid)||gid<1||(f.mode&0o022)!==0||
    (ownedByRoot?f.uid!==0:f.uid!==uid))return false;
 if(k==="tick")return parent.uid===0&&parent.gid===gid&&(parent.mode&0o7777)===0o770&&f.gid===gid&&(f.mode&0o7777)===0o600;
 return (parent.mode&0o022)===0&&(k!=="pin"||parent.uid===0);
}
async function trustedHeldQ102Artifact(k:ReadField,sha:string) {
 const path=k==="marker"?qCwd(sha)+"/.disdex-release-sha":heldPaths[k];
 const hostUid=process.getuid?.(),hostGid=process.getgid?.();
 if(hostUid===undefined||hostGid===undefined||hostUid<1)throw Error("V4_HELD_Q102_WRONG_READER");
 const [entry,parent]=await Promise.all([lstat(path),lstat(dirname(path))]);
 const fd=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
 try{
  const f=await fd.stat();
  if(!f.isFile()||f.ino!==entry.ino||f.dev!==entry.dev||entry.isSymbolicLink()||!parent.isDirectory()||parent.isSymbolicLink()||
    f.size<1||f.size>1048576||!trustedV4HeldQ102Metadata(k,parent,f,hostUid,hostGid))
    throw Error("V4_HELD_Q102_ARTIFACT_UNTRUSTED");
  return await fd.readFile("utf8");
 }finally{await fd.close();}
}
export function collectNativeFreshQ102Held(x:Omit<V4HeldQ102KernelInput,"read"|"attest">){
 return collectQ102HeldForSignedAccount({...x,read:trustedHeldQ102Artifact,attest:q102NativeRuntime});
}

// Local heartbeat poll is a no-order cooldown state, not a fresh assertion
// about the venue. It intentionally has no signing/client/lease mutation path.
export async function waitLocallyForQ102HeldHour(proof:V4FreshQ102HeldProof|undefined,at:number,
 read:V4HeldQ102KernelInput["read"], attest:V4HeldQ102KernelInput["attest"]){
 const p=proof&&proofScope.get(proof);
 if(!proof||proof.kind==="Q102_HELD_STOP_VERIFIED"||!p||!p.waitOnly||p.hour!==hour(at)||at>=proof.waitUntil)return false;
 try{
  const check=["pin","marker","state","legacy","tick"] as const;
  const raw=await Promise.all(check.map(k=>read(k,p.sha)));
  if(raw.some((v,i)=>v!==p.records[i]))return false;
  const current=await attest(p.sha,p.pid);
  return current.boot===p.native.boot&&current.invocation===p.native.invocation&&current.pid===p.native.pid&&current.cwd===p.native.cwd&&current.unit===p.native.unit;
 }catch{return false;}
}
export const waitLocallyForNativeQ102HeldHour=(proof:V4FreshQ102HeldProof|undefined,at:number)=>
 waitLocallyForQ102HeldHour(proof,at,trustedHeldQ102Artifact,q102NativeRuntime);
export function mayV4WaitForQ102HourNoOrder(x:{
 verifiedNoV4Work:boolean;owners:readonly {owner:string}[];venuePositionCount:number;venueOpenOrderCount:number;
 observedAt:number;registry:{accountScope:string;updatedAt:number;entries:readonly {status:string}[]};
}){
 return x.verifiedNoV4Work===true&&x.owners.length===1&&x.owners[0].owner==="Q102"&&
  x.venuePositionCount===1&&x.venueOpenOrderCount===1&&x.registry.accountScope==="ASTER_FUTURES"&&
  qtime(x.registry.updatedAt)&&qtime(x.observedAt)&&x.registry.updatedAt<=x.observedAt&&
  x.observedAt-x.registry.updatedAt<=BOUNDARY_WAIT_MS&&x.registry.entries.every(row=>row.status==="RELEASED");
}
