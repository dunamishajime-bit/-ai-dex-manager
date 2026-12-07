import {createHash} from "node:crypto";
import {constants} from "node:fs";
import {open,readFile} from "node:fs/promises";
import {observeCurrentV4PeerService,observeV4PeerService} from "./v12-v4-peer-service-attestation";
import type {V4PeerSource} from "./v12-v4-peer-state-owners";

export const LEGACY_HYPE_LIVE_STATE="/var/lib/disdex/hype-zec-long/runner.json";
// Exact production bytes retained at the signed account and userTrades audit.
// The retired program's review and history remain in its original file.
const LEGACY_HYPE_STATE_SHA256="225b2153b74f8b8008b75ed74c9826a25e613daf69dc5596539f33d8b04871d2";
const LEGACY_HYPE_RELEASE="e0e4f1d8f22b62e9410188ef6e590a20e31f760f";
export const LEGACY_HYPE_HTTP_502_REVIEW="HYPE_ZEC_RUNNER_FAIL_CLOSED:Aster HTTP 502";
const ROOT_RUNNER_PINS="/etc/disdex/runner-pins.json";

async function readState(path:string,rootOnly=false){
  const handle=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try{
    const info=await handle.stat();
    if(!info.isFile()||info.size<=0||info.size>2_000_000||(info.mode&0o022)!==0
       ||(rootOnly&&(info.uid!==0||info.gid!==0))) throw Error("V4_HYPE_STATE_UNTRUSTED");
    const buffer=await handle.readFile();
    if(buffer.length!==info.size) throw Error("V4_HYPE_STATE_SIZE_CHANGED");
    return buffer;
  }finally {await handle.close();}
}

export function validateV4HypeShadowEnvironment(raw:Buffer,sha:string,statePath:string){
  const expected={
    DISDEX_HYPE_ZEC_MODE:"SHADOW",DISDEX_HYPE_ZEC_LIVE_EXECUTION_ENABLED:"false",
    DISDEX_HYPE_ZEC_PRODUCTION_CONFIG_LIVE_ENABLED:"false",DISDEX_HYPE_ZEC_OPERATOR_ARMED:"false",
    DISDEX_HYPE_ZEC_RUNTIME_SHA:sha,DISDEX_HYPE_ZEC_STATE_PATH:statePath,
  };
  const entries=raw.toString("utf8").split("\0");
  for(const [key,value] of Object.entries(expected)){
    const matches=entries.filter(line=>line.startsWith(key+"="));
    if(matches.length!==1||matches[0]!==key+"="+value) throw Error("V4_HYPE_SHADOW_ENVIRONMENT_INVALID");
  }
}

export function validateV4HypeShadowPin(value:unknown,sha:string):void{
  const pins=value as {runners?:{HYPE_TREND_LONG?:Record<string,unknown>}}|null;
  const pin=pins?.runners?.HYPE_TREND_LONG;
  if(!/^[a-f0-9]{40}$/.test(sha)||pin?.sha!==sha||pin.monitorOnly!==true
     ||pin.serviceUnit!==`disdex-hype-long@${sha}.service`
     ||pin.releaseRoot!==`/home/deploy/disdex-trading/releases/${sha}`)
    throw Error("V4_HYPE_SHADOW_RELEASE_NOT_PINNED");
}

export async function attestV4HypeShadowHandoff(releaseSha:string):Promise<V4PeerSource>{
  if(!/^[a-f0-9]{40}$/.test(releaseSha)||releaseSha===LEGACY_HYPE_RELEASE) throw Error("V4_HYPE_HANDOFF_RELEASE_INVALID");
  const priorBytes=await readState(LEGACY_HYPE_LIVE_STATE);
  const prior=JSON.parse(priorBytes.toString("utf8"));
  if(createHash("sha256").update(priorBytes).digest("hex")!==LEGACY_HYPE_STATE_SHA256||
     prior.schema!=="disdex-hype-zec-long/v1"||prior.runtimeCommitSha!==LEGACY_HYPE_RELEASE||prior.mode!=="LIVE"||
     prior.manualReview!==LEGACY_HYPE_HTTP_502_REVIEW||prior.pending!=null||prior.position!=null||
     (prior.positions!==undefined&&(!Array.isArray(prior.positions)||prior.positions.length!==0)))
    throw Error("V4_HYPE_LEGACY_REVIEW_OR_LINEAGE_CHANGED");
  const current=await observeCurrentV4PeerService("HYPE_LONG");
  const sha=current.sha;
  // V4 can advance independently of HYPE during the staged STOP8 transition.
  // The exact monitored predecessor must still match the Root pin and the
  // live read-only systemd actor; a caller cannot supply a different peer.
  const pins=sha!==releaseSha?await readState(ROOT_RUNNER_PINS,true):undefined;
  if(pins)validateV4HypeShadowPin(JSON.parse(pins.toString("utf8")),sha);
  const path=`/var/lib/disdex/stable4-dd30-monitor/${sha}/hype/runner.json`;
  const state=JSON.parse((await readState(path)).toString("utf8"));
  validateV4HypeShadowEnvironment(await readFile(`/proc/${current.service.mainPid}/environ`),sha,path);
  const reread=await observeV4PeerService("HYPE_LONG",sha);
  if(reread.mainPid!==current.service.mainPid||
     (pins&&!(await readState(ROOT_RUNNER_PINS,true)).equals(pins))||
     !(await readState(LEGACY_HYPE_LIVE_STATE)).equals(priorBytes))
    throw Error("V4_HYPE_SHADOW_CHANGED_DURING_ATTESTATION");
  return {kind:"HYPE_LONG",programSha:sha,programShaSource:"STATE",raw:state,
    service:{...reread,hypeShadow:true}};
}
