import {execFile} from "node:child_process";
import {readFile} from "node:fs/promises";
import {promisify} from "node:util";
import type {H48NativeShadowSource} from "./hype-h48-shadow-observability";

const execute=promisify(execFile);
export type H48NativeJournalPin=Readonly<{
  expectedSha:string;serviceUnit:string;releaseRoot:string;maxAgeMs:number;
  expectedExecPath:string;expectedExecArgv:string;
}>;
export type H48NativeJournalReader=Readonly<{
  run:(program:"systemctl"|"journalctl",args:readonly string[])=>Promise<string>;
  readReleaseMarker:(path:string)=>Promise<string>;
}>;
const deny=():never=>{throw Error("NATIVE_SHADOW_JOURNAL_UNVERIFIED");};
const localReader:H48NativeJournalReader={
  run:async(program,args)=>{
    const {stdout,stderr}=await execute("/usr/bin/"+program,[...args],{timeout:5000,maxBuffer:2*1024*1024});
    if(stderr.trim())deny();
    return stdout;
  },
  readReleaseMarker:async(path)=>readFile(path,"utf8"),
};
const nativeArgs="scripts/disdex-hype-h48-native-shadow.ts --protected-stop8-shadow --daemon";
/** Proposed direct-Node service contract. No default executable/argv or
 * automatic discovery. A wrapper or a differently formatted systemd record
 * remains HOLD until the actual service is independently reviewed. */
export function isH48NativeJournalPin(pin:unknown):pin is H48NativeJournalPin{
  if(!pin||typeof pin!=="object"||Array.isArray(pin))return false;
  const p=pin as Partial<H48NativeJournalPin>;
  if(typeof p.expectedSha!=="string"||!(/^[a-f0-9]{40}$/.test(p.expectedSha))||
     p.serviceUnit!=="disdex-h48-native-shadow@"+p.expectedSha+".service"||
     p.releaseRoot!=="/home/deploy/disdex-trading/releases/"+p.expectedSha||
     typeof p.maxAgeMs!=="number"||!Number.isSafeInteger(p.maxAgeMs)||p.maxAgeMs<=0||
     typeof p.expectedExecPath!=="string"||
     !(/^\/(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*\/)*node$/.test(p.expectedExecPath)))return false;
  return [p.expectedExecPath,"node"].some(exe=>
    p.expectedExecArgv===exe+" "+nativeArgs||
    p.expectedExecArgv===exe+" --import tsx "+nativeArgs);
}
function inspectExecStart(raw:string,pin:H48NativeJournalPin,pid:string):boolean{
  if(!raw.startsWith("{ ")||!raw.endsWith(" }"))return false;
  const body=raw.slice(2,-2);
  if(/[{}\r\n]/.test(body)||!body.endsWith(" ;"))return false;
  const parts=body.slice(0,-2).split(" ; ");
  const fields=new Map<string,string>();
  for(const part of parts){
    const at=part.indexOf("=");
    if(at<=0||fields.has(part.slice(0,at)))return false;
    const key=part.slice(0,at);
    if(!["path","argv[]","ignore_errors","start_time","stop_time","pid","code","status"].includes(key))return false;
    fields.set(key,part.slice(at+1));
  }
  return fields.get("path")===pin.expectedExecPath&&
    fields.get("argv[]")===pin.expectedExecArgv&&
    (!fields.has("pid")||fields.get("pid")===pid)&&
    (!fields.has("ignore_errors")||fields.get("ignore_errors")==="no");
}
function inspectUnit(raw:string,pin:H48NativeJournalPin){
  const values=new Map<string,string>();
  for(const line of raw.trim().split(/\r?\n/)){
    const at=line.indexOf("=");
    if(at<=0||values.has(line.slice(0,at)))deny();
    values.set(line.slice(0,at),line.slice(at+1));
  }
  const id=values.get("InvocationID"),pid=values.get("MainPID");
  const start=values.get("ExecStart")??"";
  // Root-owned unit definition and release pin are independently reviewed.
  // Never use the existing TREND instance as a Native source.
  if(values.get("Id")!==pin.serviceUnit||values.get("LoadState")!=="loaded"||
     values.get("ActiveState")!=="active"||values.get("SubState")!=="running"||
     values.get("WorkingDirectory")!==pin.releaseRoot||
     !id||!(/^[a-f0-9]{32}$/).test(id)||!pid||!(/^[1-9][0-9]*$/).test(pid)||
     !inspectExecStart(start,pin,pid))return deny();
  return {id,pid};
}
/** Concrete local journal reader, opt-in only after independent review of a
 * dedicated service identity. No unit installation/start, no credentials,
 * no automatic discovery or default policy. This proposed unit-name contract
 * is not evidence that the service exists. HP currently leaves it unconfigured.
 */
export function makeH48NativeJournalSource(
  reviewedPin:H48NativeJournalPin,reader:H48NativeJournalReader=localReader,
):H48NativeShadowSource{
  const pin={...reviewedPin};
  if(!isH48NativeJournalPin(pin))return deny();
  const show=async()=>inspectUnit(await reader.run("systemctl",["show",pin.serviceUnit,
    "--no-pager","--property=Id,LoadState,ActiveState,SubState,WorkingDirectory,InvocationID,MainPID,ExecStart"]),pin);
  return {expectedSha:pin.expectedSha,maxAgeMs:pin.maxAgeMs,readCompleteOrderedLog:async()=>{
    const marker=pin.releaseRoot+"/.disdex-release-sha";
    if((await reader.readReleaseMarker(marker)).trim()!==pin.expectedSha)return deny();
    const before=await show();
    const raw=await reader.run("journalctl",["--no-pager","--quiet","--output=json","--lines=64",
      "_SYSTEMD_UNIT="+pin.serviceUnit,"_SYSTEMD_INVOCATION_ID="+before.id]);
    const after=await show();
    if(after.id!==before.id||after.pid!==before.pid||
      (await reader.readReleaseMarker(marker)).trim()!==pin.expectedSha)return deny();
    const text=raw.trim();
    if(!text)return [];
    const lines=text.split(/\r?\n/);
    if(lines.length>64)return deny();
    const cursors=new Set<string>();
    return lines.map(line=>{
      const row:unknown=JSON.parse(line);
      if(!row||typeof row!=="object"||Array.isArray(row))return deny();
      const value=row as Record<string,unknown>;
      // Keep the complete invocation tail; do not filter away a foreign-process
      // record and then revive a prior success. Trusted journal metadata is
      // a display provenance check, not independent venue or Root attestation.
      if(value._SYSTEMD_UNIT!==pin.serviceUnit||value._SYSTEMD_INVOCATION_ID!==before.id||
         value._PID!==before.pid||value._TRANSPORT!=="stdout"||
         typeof value.__CURSOR!=="string"||!value.__CURSOR||cursors.has(value.__CURSOR)||
         typeof value.MESSAGE!=="string")return deny();
      cursors.add(value.__CURSOR);
      return value.MESSAGE;
    });
  }};
}