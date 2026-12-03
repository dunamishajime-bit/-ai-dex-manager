import {decodeH48ShadowOrderedLog,type H48ShadowDisplay} from "../hype-h48-shadow-display";

/** Server-only dependency. A separately reviewed transport must supply the
 * independently pinned Native SHA and a complete ordered tail of that source.
 * Do not derive these from the legacy HYPE pin, a request body, or log claims.
 * No default transport, credential access, command execution, or cache.
 */
export type H48NativeShadowSource=Readonly<{
  expectedSha:string;
  maxAgeMs:number;
  readCompleteOrderedLog:()=>Promise<readonly string[]>;
}>;
export type H48NativeShadowOverview=H48ShadowDisplay & Readonly<{
  source:"NATIVE_SHADOW";
  readOnly:true;
  tradingMutation:0;
  transport:"NOT_CONFIGURED"|"READ_FAILED"|"READ_ONLY_SOURCE";
}>;
export async function loadH48NativeShadowObservability(
  source?:H48NativeShadowSource,clock:()=>number=Date.now,
):Promise<H48NativeShadowOverview>{
  const hold=(reason:string,transport:"NOT_CONFIGURED"|"READ_FAILED"):H48NativeShadowOverview=>({
    source:"NATIVE_SHADOW",readOnly:true,tradingMutation:0,transport,
    status:"HOLD",reason,asOf:null,protection:"UNKNOWN",
    orderAuthority:false,formalSizingVerified:false,formalDdVerified:false,
  });
  if(!source)return hold("NATIVE_SHADOW_TRANSPORT_NOT_CONFIGURED","NOT_CONFIGURED");
  const {expectedSha,maxAgeMs,readCompleteOrderedLog}=source;
  if(!/^[a-f0-9]{40}$/.test(expectedSha)||!Number.isSafeInteger(maxAgeMs)||maxAgeMs<=0)
    return hold("NATIVE_SHADOW_PIN_OR_FRESHNESS_INVALID","NOT_CONFIGURED");
  try{
    const lines=await readCompleteOrderedLog();
    // Evaluate freshness after the read, not at the start of a slow request.
    const display=decodeH48ShadowOrderedLog(lines,{expectedSha,now:clock(),maxAgeMs});
    return {...display,source:"NATIVE_SHADOW",readOnly:true,tradingMutation:0,transport:"READ_ONLY_SOURCE"};
  }catch{
    // Never expose transport errors (which may include private connection details).
    return hold("NATIVE_SHADOW_TRANSPORT_READ_FAILED","READ_FAILED");
  }
}
export async function attachH48NativeShadowObservation<T extends object>(
  legacy:T,source?:H48NativeShadowSource,clock:()=>number=Date.now,
):Promise<T & {nativeShadow:H48NativeShadowOverview}>{
  return {...legacy,nativeShadow:await loadH48NativeShadowObservability(source,clock)};
}