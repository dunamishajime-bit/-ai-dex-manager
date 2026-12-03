/** Project only the current read-only monitor's evidence into the formal bridge.
 * No order, permit, sizing fallback, or HP protection inference. */
import type {H48ExecutionJournal} from "./hype-h48-execution-journal";
import type {H48MonitorDecision} from "./hype-h48-native-monitor";
import type {Stable4FormalBridgeTick} from "./stable4-formal-runner-bridge";
export function projectH48ShadowObservation(record:H48ExecutionJournal,outcome:H48MonitorDecision){
  const stop8Verified=outcome.status!=="HOLD"&&outcome.stop8Verified===true&&record.mode==="OPEN"&&!!record.position;
  const held=(reason:string)=>({status:"HOLD" as const,reason,stop8Verified:false,position:undefined,exit:undefined});
  if(outcome.status==="HOLD")return held(outcome.reason);
  if(record.mode==="OPEN"){
    if(!stop8Verified||!record.position)return held("H48_POSITION_PROTECTION_UNVERIFIED");
    const position:NonNullable<Stable4FormalBridgeTick["position"]>={
      symbol:"HYPEUSDT",side:"LONG",entryTs:record.position.contract.logicalEntryTs,
      entryPrice:record.position.entryPrice,route:"H48",stop8Verified,
    };
    const exit:Stable4FormalBridgeTick["exit"]=outcome.status==="EXIT_DUE_NOT_AUTHORIZED"
      ?{requested:true,reason:"H48_TIME_BOUNDARY",stop8Verified}:undefined;
    return {status:"OBSERVE" as const,reason:"H48_SIGNED_STOP8_READBACK",stop8Verified,position,exit};
  }
  if(record.mode!=="FLAT")return held("H48_POSITION_STATE_UNVERIFIED");
  if(outcome.status!=="RESEARCH_RECORDED")return held("H48_MONITOR_STATE_MISMATCH");
  if(outcome.candidate)return held("H48_FORMAL_SIZING_DD_REQUIRED");
  return {status:"OBSERVE" as const,reason:outcome.reason,stop8Verified:false,position:undefined,exit:undefined};
}
