/** HP display-only decoder for the existing Native SHADOW JSON log.
 * Input must arrive over an independently trusted read-only transport.
 * A reported STOP8 readback is not a new venue verification, DD or order permit.
 * maxAgeMs is a caller-supplied display freshness policy, not certificate TTL.
 */
export type H48ShadowDisplay = Readonly<{
  status:"OBSERVE"|"HOLD";
  reason:string;
  asOf:number|null;
  protection:"REPORTED_VERIFIED"|"UNKNOWN";
  orderAuthority:false;
  formalSizingVerified:false;
  formalDdVerified:false;
}>;
export function decodeH48ShadowDisplay(
  raw:unknown, policy:Readonly<{expectedSha:string;now:number;maxAgeMs:number}>,
):H48ShadowDisplay {
  const hold=(reason:string,asOf:number|null=null):H48ShadowDisplay=>({
    status:"HOLD",reason,asOf,protection:"UNKNOWN",orderAuthority:false,
    formalSizingVerified:false,formalDdVerified:false,
  });
  if(!/^[0-9a-f]{40}$/.test(policy.expectedSha)||
     !Number.isSafeInteger(policy.now)||policy.now<=0||
     !Number.isSafeInteger(policy.maxAgeMs)||policy.maxAgeMs<=0)
    return hold("DISPLAY_POLICY_INVALID");
  if(!raw||typeof raw!=="object"||Array.isArray(raw))return hold("OBSERVATION_MISSING");
  const row=raw as Record<string,unknown>;
  if(row.event!=="h48-native-shadow-tick"||row.mode!=="SHADOW"||
     row.sourceSha!==policy.expectedSha)return hold("OBSERVATION_SOURCE_UNVERIFIED");
  const asOf=row.asOf;
  if(typeof asOf!=="number"||!Number.isSafeInteger(asOf)||asOf<=0||
     asOf>policy.now||policy.now-asOf>policy.maxAgeMs)
    return hold("OBSERVATION_STALE_OR_CLOCK_INVALID");
  if(row.orderAuthority!==false||row.ordersSent!==0||row.cancelsSent!==0||
     row.positionChangesSent!==0)return hold("OBSERVATION_AUTHORITY_CONFLICT",asOf);
  if(row.formalObservationStatus==="HOLD"||row.status==="HOLD")
    return hold("NATIVE_REPORTED_HOLD",asOf);
  if(row.formalObservationStatus!=="OBSERVE"||
     typeof row.stop8Verified!=="boolean"||
     typeof row.formalCycle!=="string"||!row.formalCycle)
    return hold("OBSERVATION_CONTRACT_INVALID",asOf);
  const research=row.status==="RESEARCH_RECORDED";
  const exit=row.status==="EXIT_NOT_DUE"||row.status==="EXIT_DUE_NOT_AUTHORIZED";
  if((!research&&!exit)||(research&&(row.candidate!==false||row.stop8Verified!==false))||
     (exit&&row.stop8Verified!==true))
    return hold("OBSERVATION_STATE_CONFLICT",asOf);
  return {status:"OBSERVE",reason:"NATIVE_READ_ONLY_OBSERVATION",asOf,
    protection:row.stop8Verified?"REPORTED_VERIFIED":"UNKNOWN",
    orderAuthority:false,formalSizingVerified:false,formalDdVerified:false};
}
/** All output paths, including lock contention and read errors, carry the
 * same zero-authority wire fields. These are observations, never permits. */
export function makeH48ShadowHoldTick(sourceSha:string,asOf:number,reason:string){
  return {event:"h48-native-shadow-tick",sourceSha,mode:"SHADOW",asOf,
    status:"HOLD",reason,formalCycle:reason,formalObservationStatus:"HOLD",
    stop8Verified:false,orderAuthority:false,ordersSent:0,cancelsSent:0,
    positionChangesSent:0} as const;
}
export function makeH48ShadowWireTick(input:Readonly<{
  sourceSha:string;asOf:number;formalCycle:string;
  outcome:import("./hype-h48-native-monitor").H48MonitorDecision;
  projection:ReturnType<typeof import("./hype-h48-shadow-projection").projectH48ShadowObservation>;
}>){
  const {sourceSha,asOf,formalCycle,outcome,projection}=input;
  if(projection.status==="HOLD"||outcome.status==="HOLD")
    return makeH48ShadowHoldTick(sourceSha,asOf,projection.reason);
  return {event:"h48-native-shadow-tick",sourceSha,mode:"SHADOW",asOf,
    formalCycle,...outcome,formalObservationStatus:projection.status,
    stop8Verified:projection.stop8Verified,orderAuthority:false,
    ordersSent:0,cancelsSent:0,positionChangesSent:0} as const;
}
/** Dedicated ordered observation stream from a separately authenticated
 * transport. Never search backwards for a successful tick after an error.
 * An invalid or non-monotonic stream is not evidence. No cached fallback. */
export function decodeH48ShadowOrderedLog(
  lines:readonly string[],policy:Readonly<{expectedSha:string;now:number;maxAgeMs:number}>,
):H48ShadowDisplay{
  const unavailable=()=>decodeH48ShadowDisplay(undefined,policy);
  if(!Array.isArray(lines)||lines.length===0||lines.length>256)return unavailable();
  let last:unknown;
  let previous=0;
  for(const line of lines){
    if(typeof line!=="string"||!line.length||line.length>16_384)return unavailable();
    let row:Record<string,unknown>;
    try{
      const parsed:unknown=JSON.parse(line);
      if(!parsed||typeof parsed!=="object"||Array.isArray(parsed))return unavailable();
      row=parsed as Record<string,unknown>;
    }catch{return unavailable();}
    if(row.event!=="h48-native-shadow-tick"||row.sourceSha!==policy.expectedSha||
       row.mode!=="SHADOW"||typeof row.asOf!=="number"||
       !Number.isSafeInteger(row.asOf)||row.asOf<=0||row.asOf<previous||row.asOf>policy.now)
      return unavailable();
    // A repeated timestamp cannot establish whether a success followed a HOLD.
    if(row.asOf===previous)return unavailable();
    previous=row.asOf;last=row;
  }
  return decodeH48ShadowDisplay(last,policy);
}
