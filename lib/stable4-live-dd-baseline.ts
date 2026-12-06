import {createHash} from "node:crypto";
import type {LiveDdBaseline} from "./stable4-live-accounting";
type Row=Record<string,unknown>;
export type FlatBaselineObservation={observedAt:number;balances:unknown;positions:unknown;openOrders:unknown;signedGet:true;mutationCount:0};
function value(x:unknown):number{
 if((typeof x!=="number"&&typeof x!=="string")||(typeof x==="string"&&!x.trim())||!Number.isFinite(Number(x)))throw Error("STABLE4_DD_BASELINE_VALUE_INVALID");
 return Number(x);
}
function rows(x:unknown):Row[]{if(!Array.isArray(x)||x.some(r=>!r||typeof r!=="object"||Array.isArray(r)))throw Error("STABLE4_DD_BASELINE_ROWS_INVALID");return x;}

const MAX_RETAINED_USDF = 2_000_000_000_000_000n; // 0.002 USDF at 18 decimal places.
function nonUsdtBalance(row:Row):{units:bigint;amount:string}{
 const raw=row.balance??row.crossWalletBalance;
 if(raw===0)return {units:0n,amount:"0"};
 const match=typeof raw==="string"?/^(-?)([0-9]{1,24})(?:\.([0-9]{1,18}))?$/.exec(raw):null;
 if(!match)throw Error("STABLE4_DD_BASELINE_ASSETS_UNVERIFIED");
 const whole=BigInt(match[2]).toString(),fraction=(match[3]??"").replace(/0+$/,"");
 const unsigned=BigInt(whole+fraction.padEnd(18,"0"));
 return {units:match[1]==="-"?-unsigned:unsigned,amount:fraction?whole+"."+fraction:whole};
}

/** The DD and order sizing denominator stays USDT. A signed, bounded,
 * positive USDF residual can remain at its exact baseline amount. */
export function readStable4DdWallet(raw:unknown):{usdtWalletBalance:number;retainedUsdfDust?:string}{
 const balances=rows(raw),usdt=balances.filter(row=>row.asset==="USDT");
 if(usdt.length!==1)throw Error("STABLE4_DD_BASELINE_ASSETS_UNVERIFIED");
 let usdfSeen=false,retainedUsdfDust:string|undefined;
 for(const row of balances){
  if(row.asset==="USDT")continue;
  const {units,amount}=nonUsdtBalance(row);
  if(row.asset==="USDF"){
   if(usdfSeen||units<0n||units>MAX_RETAINED_USDF)throw Error("STABLE4_DD_BASELINE_ASSETS_UNVERIFIED");
   usdfSeen=true;
   if(units>0n)retainedUsdfDust=amount;
  }else if(units!==0n)throw Error("STABLE4_DD_BASELINE_ASSETS_UNVERIFIED");
 }
 return {usdtWalletBalance:value(usdt[0].balance??usdt[0].crossWalletBalance),retainedUsdfDust};
}
/** First accounting activation only. This is never a reset/migration routine. */
export function buildFlatLiveDdBaseline(observations:FlatBaselineObservation[],releaseSha:string,ownerGoalId:string,now=Date.now()):LiveDdBaseline&{
 basis:"FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT";historicalRunnerPnlCertified:false;venueEvidenceSha256:string
}{
 if(!/^[a-f0-9]{40}$/.test(releaseSha)||!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(ownerGoalId)
  ||!Number.isSafeInteger(now)||observations.length!==3)throw Error("STABLE4_DD_BASELINE_IDENTITY_INVALID");
 let prior=0,equity:number|undefined,retainedUsdfDust:string|undefined;
 for(const sample of observations){
  if(sample.signedGet!==true||sample.mutationCount!==0||!Number.isSafeInteger(sample.observedAt)||sample.observedAt<=prior
   ||sample.observedAt>now||now-sample.observedAt>120000)throw Error("STABLE4_DD_BASELINE_SIGNED_OBSERVATIONS_INVALID");
  prior=sample.observedAt;
  if(rows(sample.positions).some(p=>value(p.positionAmt)!==0)||rows(sample.openOrders).length!==0)throw Error("STABLE4_DD_BASELINE_NOT_FLAT");
  const {usdtWalletBalance:current,retainedUsdfDust:observedUsdfDust}=readStable4DdWallet(sample.balances);
  if(equity!==undefined&&observedUsdfDust!==retainedUsdfDust)throw Error("STABLE4_DD_BASELINE_ASSETS_UNVERIFIED");
  retainedUsdfDust=observedUsdfDust;
  if(current<=0||(equity!==undefined&&Math.abs(current-equity)>0.000001))throw Error("STABLE4_DD_BASELINE_EQUITY_CHANGED");
  equity=current;
 }
 if(equity===undefined)throw Error("STABLE4_DD_BASELINE_EQUITY_UNVERIFIED");
 return {schema:"stable4-live-baseline/v1",atMs:prior,releaseSha,equityUsd:equity,ownerGoalId,
  ...(retainedUsdfDust===undefined?{}:{retainedUsdfDust}),
  basis:"FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT",historicalRunnerPnlCertified:false,
  venueEvidenceSha256:createHash("sha256").update(JSON.stringify(observations)).digest("hex")};
}
