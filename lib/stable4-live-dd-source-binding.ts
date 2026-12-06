import {constants} from "node:fs";
import {open,lstat} from "node:fs/promises";
import {RUNNER_DD_IDS,type RunnerDdId} from "./disdex-runner-cumulative-dd";

export const STABLE4_DD_BINDING_ROOT="/etc/disdex/stable4-live-dd-bindings";
export type Stable4DdSourceBinding={
 schema:"stable4-live-dd-source-binding/v1";runner:RunnerDdId;runtimeSha:string;
 accountingSourceSha:string;baselineAt:number;ownerGoalId:string;issuedAt:number;
 orderAuthority:false;resetsAccounting:false;
};
const sha=/^[a-f0-9]{40}$/,uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
export function validateStable4DdSourceBinding(raw:unknown,input:{runner:string;runtimeSha:string;accountingSourceSha:string;baselineAt:number;now:number}):Stable4DdSourceBinding{
 const b=raw as Stable4DdSourceBinding;
 const keys=["schema","runner","runtimeSha","accountingSourceSha","baselineAt","ownerGoalId","issuedAt","orderAuthority","resetsAccounting"];
 if(!b||typeof b!=="object"||Array.isArray(b)||Object.keys(b).length!==keys.length||Object.keys(b).some(k=>!keys.includes(k))
  ||b.schema!=="stable4-live-dd-source-binding/v1"||!RUNNER_DD_IDS.includes(b.runner)
  ||b.runner!==input.runner||!sha.test(b.runtimeSha)||b.runtimeSha!==input.runtimeSha
  ||!sha.test(b.accountingSourceSha)||b.accountingSourceSha!==input.accountingSourceSha
  ||!Number.isSafeInteger(b.baselineAt)||b.baselineAt<=0||b.baselineAt!==input.baselineAt
  ||!uuid.test(b.ownerGoalId)||!Number.isSafeInteger(b.issuedAt)||b.issuedAt<b.baselineAt
  ||!Number.isSafeInteger(input.now)||b.issuedAt>input.now
  ||b.orderAuthority!==false||b.resetsAccounting!==false)throw Error("STABLE4_DD_SOURCE_BINDING_INVALID");
 return Object.freeze({...b});
}
export function stable4DdSourceBindingPath(runner:string,runtimeSha:string):string{
 if(!RUNNER_DD_IDS.includes(runner as RunnerDdId)||!sha.test(runtimeSha))throw Error("STABLE4_DD_BINDING_CONTEXT_INVALID");
 return STABLE4_DD_BINDING_ROOT+"/"+runner+"/"+runtimeSha+".json";
}
export async function readStable4DdSourceBinding(input:{runner:string;runtimeSha:string;accountingSourceSha:string;baselineAt:number;now:number}):Promise<Stable4DdSourceBinding>{
 if(process.platform!=="linux")throw Error("STABLE4_DD_BINDING_LINUX_ROOT_REQUIRED");
 const path=stable4DdSourceBindingPath(input.runner,input.runtimeSha);
 const before=await lstat(path);
 const f=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW);
 try{
  const s=await f.stat();
  if(!s.isFile()||s.uid!==0||s.gid!==0||(s.mode&0o222)!==0||s.size>8000||before.isSymbolicLink()
   ||before.dev!==s.dev||before.ino!==s.ino)throw Error("STABLE4_DD_BINDING_UNTRUSTED");
  const value=validateStable4DdSourceBinding(JSON.parse(await f.readFile("utf8")),input);
  const after=await lstat(path);
  if(after.dev!==s.dev||after.ino!==s.ino||after.size!==s.size||after.mtimeMs!==s.mtimeMs)throw Error("STABLE4_DD_BINDING_CHANGED");
  return value;
 }finally{await f.close();}
}
