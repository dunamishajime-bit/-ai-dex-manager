import {QAON7_POLICY, type QaonPrediction} from "./disdex-q102-qaon7-observation";

/**
 * Converts a QAON7 observation into an auditable Q102 candidate record.
 * It intentionally does not return Quality102CausalV1Signal: the existing
 * executor would treat that type as executable authority. A separate signed
 * release must prove the venue/owner contract before this boundary can be
 * connected to `planEntry`.
 */
export type Qaon7ObservationDecision = Readonly<{
  schema:"q102-qaon7-observation-decision/v1";
  route:typeof QAON7_POLICY.route;
  symbol:typeof QAON7_POLICY.symbol;
  side:"LONG"|"SHORT"|null;
  prediction:number|null;
  agreement:number|null;
  trainingCount:number;
  requestedGross:number;
  oneSlot:true;
  spacingHours:24;
  entryEligible:false;
  orderAuthority:false;
  reason:string;
}>;

export function toQaon7ObservationDecision(input:Readonly<{
  now:number;
  prediction:QaonPrediction|null;
  activePosition:boolean;
  unresolvedPendingEntry:boolean;
  lastEntryTs?:number;
}>):Qaon7ObservationDecision {
  if(!Number.isSafeInteger(input.now)||input.now<=0)throw Error("QAON7_ADAPTER_CLOCK_INVALID");
  if(input.activePosition||input.unresolvedPendingEntry)return {
    schema:"q102-qaon7-observation-decision/v1",route:QAON7_POLICY.route,symbol:QAON7_POLICY.symbol,
    side:null,prediction:null,agreement:null,trainingCount:input.prediction?.trainingCount??0,requestedGross:QAON7_POLICY.gross,
    oneSlot:true,spacingHours:24,entryEligible:false,orderAuthority:false,reason:"Q102_ONE_SLOT_OCCUPIED",
  };
  if(input.lastEntryTs!==undefined&&(!Number.isSafeInteger(input.lastEntryTs)||input.lastEntryTs>input.now))throw Error("QAON7_ADAPTER_ENTRY_CLOCK_INVALID");
  if(input.lastEntryTs!==undefined&&input.now-input.lastEntryTs<QAON7_POLICY.spacingHours*QAON7_HOUR_MS)return {
    schema:"q102-qaon7-observation-decision/v1",route:QAON7_POLICY.route,symbol:QAON7_POLICY.symbol,
    side:null,prediction:null,agreement:null,trainingCount:input.prediction?.trainingCount??0,requestedGross:QAON7_POLICY.gross,
    oneSlot:true,spacingHours:24,entryEligible:false,orderAuthority:false,reason:"Q102_24H_SPACING_HOLD",
  };
  const prediction=input.prediction;
  if(!prediction)return {
    schema:"q102-qaon7-observation-decision/v1",route:QAON7_POLICY.route,symbol:QAON7_POLICY.symbol,
    side:null,prediction:null,agreement:null,trainingCount:0,requestedGross:QAON7_POLICY.gross,
    oneSlot:true,spacingHours:24,entryEligible:false,orderAuthority:false,reason:"QAON7_MATURED_LABELS_UNAVAILABLE",
  };
  return {
    schema:"q102-qaon7-observation-decision/v1",route:QAON7_POLICY.route,symbol:QAON7_POLICY.symbol,
    side:prediction.side,prediction:prediction.pred,agreement:prediction.agree,trainingCount:prediction.trainingCount,
    requestedGross:QAON7_POLICY.gross,oneSlot:true,spacingHours:24,entryEligible:false,orderAuthority:false,
    reason:prediction.side?"QAON7_OBSERVATION_ONLY_CANDIDATE":"QAON7_THRESHOLD_NOT_MET",
  };
}

const QAON7_HOUR_MS=3_600_000;

