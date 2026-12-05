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
export function assertStable4EntryDd(raw:unknown,runner:string,runtimeSha:string,atMs=Date.now()):void{
 const snapshot=raw as {schema?:string;state?:RunnerDdState;liveEvidence?:{source?:string;status?:string;baselineAt?:number}};
 if(!snapshot||snapshot.schema!=="stable4-cumulative-dd-ledger/v1"||snapshot.liveEvidence?.source!=="SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE"
  ||snapshot.liveEvidence.status!=="RECONCILED"||!Number.isSafeInteger(snapshot.liveEvidence.baselineAt)||(snapshot.liveEvidence.baselineAt??0)<=0)
  throw Error("STABLE4_LIVE_DD_MARK_UNVERIFIED");
 if(!RUNNER_DD_IDS.includes(runner as RunnerDdId))throw Error("STABLE4_LIVE_DD_RUNNER_INVALID");
 const admission=evaluateRunnerDdEntry(snapshot.state,runner as RunnerDdId,atMs,runtimeSha,.30,120000);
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
 try{assertStable4EntryDd(await readSnapshot(env.DISDEX_STABLE4_DD_STATE_PATH||STABLE4_LIVE_DD_PATH),runner,runtimeSha);}
 catch(e){throw new Stable4PreOrderRejection(e instanceof Error?e.message:"STABLE4_LIVE_DD_CHECK_FAILED");}
}
export async function prepareStable4SignedOrder(method:string,path:string,params:Record<string,unknown>,env:Record<string,string|undefined>=process.env):Promise<void>{
 if(env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true")return;
 const order=(method==="POST"||method==="PUT")&&["/fapi/v3/order","/fapi/v3/algoOrder","/fapi/v3/batchOrders"].includes(path);
 if(!order)return;
 const entry=isNewExposureOrder(method,path,params),runner=String(env.DISDEX_STABLE4_DD_RUNNER||"");
 const runtimeSha=String(env.DISDEX_RELEASE_SHA||env.DISDEX_RUNTIME_COMMIT_SHA||"");
 if(entry)await assertCurrentStable4PreOrderDd(env);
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
