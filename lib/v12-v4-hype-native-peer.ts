import {createHash} from "node:crypto";
import {constants} from "node:fs";
import {open,readFile} from "node:fs/promises";
import {setTimeout as wait} from "node:timers/promises";
import type {AsterOrderResponse} from "./aster-v3-client";
import {DEFAULT_RUNNER_TICK_HEARTBEAT_ROOT,runnerTickHeartbeatPath} from "./disdex-runner-tick-heartbeat";
import {FileH48ExecutionJournalStore} from "./hype-h48-journal-store";
import {FileH48Stop8Store} from "./hype-h48-stop8-journal-store";
import {checkH48Stop8ScopedCertificateEvidence} from "./hype-h48-stop8-root-authority";
import {observeCurrentV4PeerService,observeV4PeerService} from "./v12-v4-peer-service-attestation";
import type {V4PeerSource} from "./v12-v4-peer-state-owners";

const LIVE="/var/lib/disdex/hype-h48/live/";
const fail=(reason:string):never=>{throw Error("V4_HYPE_NATIVE_PEER_"+reason)};
export class V4NativeHypeTickUnavailable extends Error {
  constructor() {
    super("V4_HYPE_NATIVE_PEER_CURRENT_TICK_UNAVAILABLE");
    this.name = "V4NativeHypeTickUnavailable";
  }
}
const H48_CERTIFICATE_REPLACEMENT_ERRORS=new Set([
  "H48_STOP8_ROOT_GRANT_INVALID:IMMUTABLE_RECEIPT_NOT_ATTESTED",
  "H48_STOP8_ROOT_GRANT_INVALID:ROOT_FILE_CHANGED_DURING_READ",
]);

// Root publishes the certificate and its receipt separately while holding the account lock.
// A contention-only V4 observation can see the two generations before that transaction ends.
export async function attestV4HypeCertificateWithRetry(
  verify:()=>Promise<unknown>, pause:(ms:number)=>Promise<void>=wait,
):Promise<void>{
  for(let attempt=0;;attempt++){
    try{
      await verify();
      return;
    }catch(error){
      if(!(error instanceof Error)||!H48_CERTIFICATE_REPLACEMENT_ERRORS.has(error.message)||attempt>=20)throw error;
      await pause(250);
    }
  }
}

async function readTick(){
  const path=runnerTickHeartbeatPath(DEFAULT_RUNNER_TICK_HEARTBEAT_ROOT,"HYPE_TREND_LONG");
  const file=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try{
    const s=await file.stat();
    if(!s.isFile()||s.size<=0||s.size>64_000||(s.mode&0o022)!==0||![0,1000].includes(s.uid))
      return fail("TICK_FILE_UNTRUSTED");
    return JSON.parse(await file.readFile("utf8"));
  }finally{await file.close();}
}

export async function attestV4NativeHypePeer(path:string):Promise<V4PeerSource>{
  const identity=await observeCurrentV4PeerService("HYPE_LONG");
  return attestSelectedPeer(path,identity);
}

export async function attestV4NativeHypePeerIfSelected():Promise<V4PeerSource|null>{
  const identity=await observeCurrentV4PeerService("HYPE_LONG");
  const fields=(await readFile("/proc/"+identity.service.mainPid+"/environ","utf8")).split("\0");
  const modes=fields.filter(value=>value.startsWith("DISDEX_H48_MODE="));
  if(modes.length===0)return null;
  if(modes.length!==1||modes[0]!=="DISDEX_H48_MODE=LIVE")return fail("UNRECOGNIZED_H48_SERVICE_MODE");
  return attestSelectedPeer(LIVE+identity.sha+"/journal.json",identity);
}

async function attestSelectedPeer(path:string,identity:Awaited<ReturnType<typeof observeCurrentV4PeerService>>):Promise<V4PeerSource>{
  const {sha,service}=identity;
  if(path!==LIVE+sha+"/journal.json")return fail("JOURNAL_RELEASE_MISMATCH");
  const env=(await readFile("/proc/"+service.mainPid+"/environ","utf8")).split("\0");
  function setting(key:string){
    const prefix=key+"=",rows=env.filter(row=>row.startsWith(prefix));
    if(rows.length!==1)return fail("UNIT_CONFIGURATION_AMBIGUOUS");
    return rows[0].slice(prefix.length);
  }
  if(setting("DISDEX_H48_MODE")!=="LIVE"||setting("DISDEX_H48_RUNTIME_SHA")!==sha||
     setting("DISDEX_H48_SERVICE_UNIT")!==service.unit)return fail("UNIT_RUNTIME_NOT_PINNED");
  const planSha256=setting("DISDEX_H48_PLAN_SHA256");
  await attestV4HypeCertificateWithRetry(()=>checkH48Stop8ScopedCertificateEvidence(sha,planSha256));
  const journal=await new FileH48ExecutionJournalStore(path,sha).load();
  if(journal.mode!=="FLAT"&&journal.mode!=="OPEN")return fail("JOURNAL_RECONCILIATION_REQUIRED");
  const tick=await readTick();
  const now=Date.now();
  if(tick.schema!=="disdex-runner-tick/v1"||tick.runnerId!=="HYPE_TREND_LONG"||
     tick.runtimeSha!==sha||tick.expectedSha!==sha||tick.serviceUnit!==service.unit||
     tick.workingDirectory!=="/home/deploy/disdex-trading/releases/"+sha||
     !Number.isSafeInteger(tick.mainPid)||tick.mainPid<=0||
     !Number.isSafeInteger(tick.tickCompletedAt)||tick.tickCompletedAt<=0||tick.tickCompletedAt>now)
    return fail("COMPLETED_TICK_NOT_ATTESTED");
  const [mainGroup,tickGroup]=await Promise.all([service.mainPid,tick.mainPid].map(
    pid=>readFile("/proc/"+pid+"/cgroup","utf8")));
  if(mainGroup!==tickGroup||!mainGroup.includes("/"+service.unit))return fail("TICK_PROCESS_NOT_IN_SERVICE");
  if (now - tick.tickCompletedAt > 120_000 || tick.status === "HOLD_PROTECTED") {
    throw new V4NativeHypeTickUnavailable();
  }
  const contract=journal.position?.contract;
  const filename=contract===undefined?undefined:createHash("sha256")
    .update(encodeURIComponent(contract.positionId)).digest("hex").slice(0,40)+".json";
  const stop=filename===undefined?null:await new FileH48Stop8Store(
    "/var/lib/disdex/hype-h48/stop8/"+sha+"/"+filename,sha,planSha256).load();
  if(journal.position&&(!stop||stop.stage!=="CONFIRMED"||
     stop.positionId!==journal.position.contract.positionId||stop.entryClientOrderId!==journal.position.entryClientOrderId||
     stop.quantity!==journal.position.quantity||stop.entryPrice!==journal.position.entryPrice))
    return fail("RESIDENT_STOP_NOT_LINKED");
  const checked=await observeV4PeerService("HYPE_LONG",sha);
  if(checked.mainPid!==service.mainPid)return fail("PROCESS_CHANGED_DURING_ATTESTATION");
  return {kind:"HYPE_LONG",programSha:sha,programShaSource:"STATE",raw:journal,service:checked,
    nativeHype:{planSha256,tickCompletedAt:tick.tickCompletedAt,stop}};
}

/** Cross-check native H48's own journal against V4's authenticated inventory. */
export function verifyV4NativeHypePeerStop(peers:V4PeerSource[],signedOrders:readonly AsterOrderResponse[]){
  const native=peers.find(peer=>peer.kind==="HYPE_LONG")?.nativeHype;
  if(!native)return;
  const stop=native.stop;
  const owned=signedOrders.filter(order=>order.symbol==="HYPEUSDT"&&order.clientOrderId?.startsWith("h48s-"));
  if(!stop){
    if(owned.length)fail("ORPHANED_NATIVE_STOP");
    return;
  }
  const orders=signedOrders.filter(order=>order.symbol==="HYPEUSDT");
  const order=orders[0];
  if(orders.length!==1||order.clientOrderId!==stop.stopClientOrderId||order.type!=="STOP_MARKET"||
     order.side!=="SELL"||order.status!=="NEW"||order.reduceOnly!==true||
     Number(order.origQty)!==stop.quantity||Number(order.executedQty)!==0||
     !Number.isFinite(Number(order.stopPrice))||
     Math.abs(Number(order.stopPrice)-stop.stopPrice)>Math.max(1e-8,stop.tickSize*1e-4))
    fail("SIGNED_RESIDENT_STOP_MISMATCH");
}
