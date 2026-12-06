import {readStable4DdSourceBinding,validateStable4DdSourceBinding,type Stable4DdSourceBinding} from "./stable4-live-dd-source-binding";
import {hasValidRunnerOrderPermit,type RunnerOrderPermitRunner} from "./runner-order-permit";
import {constants} from "node:fs";
import {open} from "node:fs/promises";
import {isAbsolute} from "node:path";
import {evaluateRunnerDdEntry,RUNNER_DD_IDS,type RunnerDdId,type RunnerDdState} from "./disdex-runner-cumulative-dd";
export const STABLE4_LIVE_DD_PATH="/var/lib/disdex/shared/stable4-live/dd-ledger.json";
export const STABLE4_LIVE_INTENT_PATH="/var/lib/disdex/shared/stable4-live/intents.jsonl";
export type Stable4LiveIntent={schema:"stable4-live-order-intent/v1";runner:RunnerDdId;runtimeSha:string;clientOrderId:string;symbol:string;side:"BUY"|"SELL";reduceOnly:boolean;atMs:number};
export class Stable4PreOrderRejection extends Error {
 readonly executionUnknown=false;
 constructor(reason:string){super(reason);this.name="Stable4PreOrderRejection";}
}
function orderChildren(path:string,params:Record<string,unknown>):Record<string,unknown>[]{
 if(path!=="/fapi/v3/batchOrders")return [params];
 let children:unknown=params.batchOrders;
 if(typeof children==="string"){try{children=JSON.parse(children);}catch{return [];}}
 if(!Array.isArray(children)||children.length===0||children.length>100||children.some(p=>!p||typeof p!=="object"||Array.isArray(p)))return [];
 return children as Record<string,unknown>[];
}
function protective(params:Record<string,unknown>):boolean{
 return params.reduceOnly===true||params.reduceOnly==="true"||params.closePosition===true||params.closePosition==="true";
}
export function isNewExposureOrder(method:string,path:string,params:Record<string,unknown>):boolean{
 if(!["POST","PUT"].includes(method)||!["/fapi/v3/order","/fapi/v3/algoOrder","/fapi/v3/batchOrders"].includes(path))return false;
 const children=orderChildren(path,params);return children.length===0||children.some(p=>!protective(p));
}
export function assertStable4EntryDd(raw:unknown,runner:string,runtimeSha:string,atMs=Date.now(),binding?:Stable4DdSourceBinding):void{
 const snapshot=raw as {schema?:string;state?:RunnerDdState;liveEvidence?:{source?:string;status?:string;baselineAt?:number}};
 if(!snapshot||snapshot.schema!=="stable4-cumulative-dd-ledger/v1"||snapshot.liveEvidence?.source!=="SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE"
  ||snapshot.liveEvidence.status!=="RECONCILED"||!Number.isSafeInteger(snapshot.liveEvidence.baselineAt)||(snapshot.liveEvidence.baselineAt??0)<=0)
  throw Error("STABLE4_LIVE_DD_MARK_UNVERIFIED");
 if(!RUNNER_DD_IDS.includes(runner as RunnerDdId))throw Error("STABLE4_LIVE_DD_RUNNER_INVALID");
 let accountingSourceSha=runtimeSha;
 if(binding){
  validateStable4DdSourceBinding(binding,{runner,runtimeSha,accountingSourceSha:snapshot.state?.releaseSha||"",baselineAt:snapshot.liveEvidence.baselineAt!,now:atMs});
  accountingSourceSha=binding.accountingSourceSha;
 }
 const admission=evaluateRunnerDdEntry(snapshot.state,runner as RunnerDdId,atMs,accountingSourceSha,.30,120000);
 if(admission.status!=="ENTRY_ALLOWED_BY_THIS_DD_ONLY")throw Error(admission.reason);
}
async function readSnapshot(path:string):Promise<unknown>{
 if(!isAbsolute(path))throw Error("STABLE4_LIVE_DD_PATH_INVALID");
 const f=await open(path,constants.O_RDONLY|(constants.O_NOFOLLOW||0));
 try{
  const s=await f.stat();if(!s.isFile()||s.size>8_000_000||(process.platform!=="win32"&&((s.mode&0o007)!==0||![0,process.getuid?.()].includes(s.uid))))
   throw Error("STABLE4_LIVE_DD_FILE_UNSAFE");
  return JSON.parse(await f.readFile("utf8"));
 }finally{await f.close();}
}
export async function assertCurrentStable4PreOrderDd(env:Record<string,string|undefined>=process.env):Promise<void>{
 if(env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true")return;
 const runner=String(env.DISDEX_STABLE4_DD_RUNNER||"");
 const runtimeSha=String(env.DISDEX_RELEASE_SHA||env.DISDEX_RUNTIME_COMMIT_SHA||"");
 try{
  await readCurrentStable4DdAdmission({runner,runtimeSha,path:env.DISDEX_STABLE4_DD_STATE_PATH});
 }
 catch(e){throw new Stable4PreOrderRejection(e instanceof Error?e.message:"STABLE4_LIVE_DD_CHECK_FAILED");}
}
export async function readCurrentStable4DdAdmission(input:{runner:string;runtimeSha:string;path?:string}){
 const {runner,runtimeSha}=input;
 const raw=await readSnapshot(input.path||STABLE4_LIVE_DD_PATH) as {state?:RunnerDdState;liveEvidence?:{baselineAt?:number}};
 const atMs=Date.now();
 const binding=raw?.state?.releaseSha&&raw.state.releaseSha!==runtimeSha
  ?await readStable4DdSourceBinding({runner,runtimeSha,accountingSourceSha:raw.state.releaseSha,baselineAt:raw.liveEvidence?.baselineAt||0,now:atMs}):undefined;
 assertStable4EntryDd(raw,runner,runtimeSha,atMs,binding);
 return {state:raw.state!,baselineAt:raw.liveEvidence!.baselineAt!};
}
export async function assertCurrentStable4EntryPermit(runner:string,runtimeSha:string,env:Record<string,string|undefined>=process.env):Promise<void>{
 // HYPE retains its independent H48 certificate and permit gates; this six-Runner
 // permission cannot authorize or replace the H48 contract.
 if(runner==="HYPE")return;
 const names:Record<string,RunnerOrderPermitRunner>={V4:"V12_V4",PENGU:"PENGU_V8",Q102:"QUALITY102_CAUSAL_V1",V52:"V52",FET:"FET_BRK48_RESIDUAL",IDLE:"IDLE_PRIORITY_SHORT"};
 const scoped=names[runner];
 if(!scoped||env.DISDEX_RUNNER_ORDER_SOURCE_SHA!==runtimeSha)throw new Stable4PreOrderRejection("STABLE4_SCOPED_PERMIT_CONTEXT_INVALID");
 const valid=await hasValidRunnerOrderPermit({
  runtimeSha,runner:scoped,scope:scoped,operation:`${scoped}_SCOPED_ORDER_ENABLE`,
  planSha256:String(env.DISDEX_RUNNER_ORDER_PLAN_SHA256||""),approvalId:String(env.DISDEX_RUNNER_ORDER_APPROVAL_ID||""),
  permitPath:env.DISDEX_RUNNER_ORDER_PERMIT_PATH,
 });
 if(!valid)throw new Stable4PreOrderRejection("STABLE4_SCOPED_PERMIT_NOT_VALID");
}
export async function assertCurrentStable4EntryAdmission(env:Record<string,string|undefined>=process.env):Promise<void>{
 if(env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true")return;
 await assertCurrentStable4PreOrderDd(env);
 await assertCurrentStable4EntryPermit(String(env.DISDEX_STABLE4_DD_RUNNER||""),String(env.DISDEX_RELEASE_SHA||env.DISDEX_RUNTIME_COMMIT_SHA||""),env);
}
export async function prepareStable4SignedOrder(method:string,path:string,params:Record<string,unknown>,env:Record<string,string|undefined>=process.env):Promise<void>{
 if(env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true")return;
 const order=(method==="POST"||method==="PUT")&&["/fapi/v3/order","/fapi/v3/algoOrder","/fapi/v3/batchOrders"].includes(path);
 if(!order)return;
 const entry=isNewExposureOrder(method,path,params),runner=String(env.DISDEX_STABLE4_DD_RUNNER||"");
 const runtimeSha=String(env.DISDEX_RELEASE_SHA||env.DISDEX_RUNTIME_COMMIT_SHA||"");
 if(entry)await assertCurrentStable4EntryAdmission(env);
 // Tracking is mandatory before new exposure; tracking failure never prevents
 // an existing protected position's reduce-only exit/STOP.
 try{
  if(!RUNNER_DD_IDS.includes(runner as RunnerDdId)||!/^[a-f0-9]{40}$/.test(runtimeSha))throw Error("STABLE4_LIVE_DD_CONTEXT_INVALID");
  const children=orderChildren(path,params);if(children.length===0)throw Error("STABLE4_LIVE_BATCH_INVALID");
  for(const child of children){
  const clientOrderId=String(child.newClientOrderId||child.origClientOrderId||child.clientAlgoId||"");
  const symbol=String(child.symbol||"").toUpperCase(),side=String(child.side||"").toUpperCase();
  if(!/^[A-Za-z0-9_.:/-]{1,128}$/.test(clientOrderId)||!/^[A-Z0-9_]+USDT$/.test(symbol)||!["BUY","SELL"].includes(side))
   throw Error("STABLE4_LIVE_ORDER_OWNERSHIP_REQUIRED");
  const target=env.DISDEX_STABLE4_INTENT_PATH||STABLE4_LIVE_INTENT_PATH;
  if(!isAbsolute(target))throw Error("STABLE4_LIVE_INTENT_PATH_INVALID");
  const row:Stable4LiveIntent={schema:"stable4-live-order-intent/v1",runner:runner as RunnerDdId,runtimeSha,clientOrderId,symbol,side:side as "BUY"|"SELL",reduceOnly:protective(child),atMs:Date.now()};
  const bytes=Buffer.from(JSON.stringify(row)+"\n");if(bytes.length>4096)throw Error("STABLE4_LIVE_INTENT_TOO_LARGE");
  const f=await open(target,constants.O_WRONLY|constants.O_APPEND|constants.O_CREAT|(constants.O_NOFOLLOW||0),0o660);
  try{const s=await f.stat();if(!s.isFile())throw Error("STABLE4_LIVE_INTENT_UNSAFE");
   const write=await f.write(bytes);if(write.bytesWritten!==bytes.length)throw Error("STABLE4_LIVE_INTENT_SHORT_WRITE");
   await f.sync();
  }finally{await f.close();}
  }
 }catch(e){
  if(entry)throw new Stable4PreOrderRejection(e instanceof Error?e.message:"STABLE4_LIVE_OWNERSHIP_RECORD_FAILED");
  console.warn(JSON.stringify({event:"STABLE4_PROTECTIVE_INTENT_TRACKING_DEGRADED",ordersAuthorized:false}));
 }
}
