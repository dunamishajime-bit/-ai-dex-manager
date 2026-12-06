import {createHash} from "node:crypto";
import type {LiveDdBaseline} from "./stable4-live-accounting";
type Row=Record<string,unknown>;
export type FlatBaselineObservation={observedAt:number;balances:unknown;positions:unknown;openOrders:unknown;signedGet:true;mutationCount:0};
function value(x:unknown):number{
 if((typeof x!=="number"&&typeof x!=="string")||(typeof x==="string"&&!x.trim())||!Number.isFinite(Number(x)))throw Error("STABLE4_DD_BASELINE_VALUE_INVALID");
 return Number(x);
}
function rows(x:unknown):Row[]{if(!Array.isArray(x)||x.some(r=>!r||typeof r!=="object"||Array.isArray(r)))throw Error("STABLE4_DD_BASELINE_ROWS_INVALID");return x;}
/** First accounting activation only. This is never a reset/migration routine. */
export function buildFlatLiveDdBaseline(observations:FlatBaselineObservation[],releaseSha:string,ownerGoalId:string,now=Date.now()):LiveDdBaseline&{
 basis:"FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT";historicalRunnerPnlCertified:false;venueEvidenceSha256:string
}{
 if(!/^[a-f0-9]{40}$/.test(releaseSha)||!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(ownerGoalId)
  ||!Number.isSafeInteger(now)||observations.length!==3)throw Error("STABLE4_DD_BASELINE_IDENTITY_INVALID");
 let prior=0,equity:number|undefined;
 for(const sample of observations){
  if(sample.signedGet!==true||sample.mutationCount!==0||!Number.isSafeInteger(sample.observedAt)||sample.observedAt<=prior
   ||sample.observedAt>now||now-sample.observedAt>120000)throw Error("STABLE4_DD_BASELINE_SIGNED_OBSERVATIONS_INVALID");
  prior=sample.observedAt;
  if(rows(sample.positions).some(p=>value(p.positionAmt)!==0)||rows(sample.openOrders).length!==0)throw Error("STABLE4_DD_BASELINE_NOT_FLAT");
  const balances=rows(sample.balances),usdt=balances.filter(b=>b.asset==="USDT");
  if(usdt.length!==1||balances.some(b=>b.asset!=="USDT"&&value(b.balance??b.crossWalletBalance)!==0))throw Error("STABLE4_DD_BASELINE_ASSETS_UNVERIFIED");
  const current=value(usdt[0].balance??usdt[0].crossWalletBalance);
  if(current<=0||(equity!==undefined&&Math.abs(current-equity)>0.000001))throw Error("STABLE4_DD_BASELINE_EQUITY_CHANGED");
  equity=current;
 }
 if(equity===undefined)throw Error("STABLE4_DD_BASELINE_EQUITY_UNVERIFIED");
 return {schema:"stable4-live-baseline/v1",atMs:prior,releaseSha,equityUsd:equity,ownerGoalId,
  basis:"FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT",historicalRunnerPnlCertified:false,
  venueEvidenceSha256:createHash("sha256").update(JSON.stringify(observations)).digest("hex")};
}
