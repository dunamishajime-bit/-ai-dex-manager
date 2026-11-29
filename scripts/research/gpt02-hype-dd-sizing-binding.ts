/** Research-only consistency check. Does not allocate quantity, read venue data,
 * certify signatures, modify risk state, or authorize any order. */
import {evaluateRunnerDdEntry,type RunnerDdState} from "../../lib/disdex-runner-cumulative-dd";
export type HypeBindingInput={
 kind:"OFFLINE_HYPE_BINDING_DIAGNOSTIC";releaseSha:string;atMs:number;
 equity:number;walletBalance:number;ddState?:RunnerDdState;
 quantity:number;referencePrice:number;riskNotional:number;
 normalizedQuantity:number;normalizedNotional:number;
};
export function auditHypeBinding(x:HypeBindingInput){
 const blockers:string[]=[];
 const positive=(v:number)=>Number.isFinite(v)&&v>0;
 const equal=(a:number,b:number)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=Math.max(1e-8,1e-10*Math.max(Math.abs(a),Math.abs(b)));
 if(!x||x.kind!=="OFFLINE_HYPE_BINDING_DIAGNOSTIC"||!Number.isSafeInteger(x.atMs)||x.atMs<=0||!/^[a-f0-9]{40}$/.test(x.releaseSha)||![x.equity,x.walletBalance,x.quantity,x.referencePrice,x.riskNotional,x.normalizedQuantity,x.normalizedNotional].every(positive))
  return {status:"INCONSISTENT_OFFLINE",blockers:["INPUT_INVALID"],orderAuthority:false as const,equityGross:null,walletGross:null,denominatorDifference:null};
 const implied=x.quantity*x.referencePrice;
 if(!positive(implied)||!equal(implied,x.riskNotional)||!equal(implied,x.normalizedNotional))blockers.push("QUANTITY_PRICE_NOTIONAL_MISMATCH");
 if(x.quantity!==x.normalizedQuantity)blockers.push("NORMALIZED_QUANTITY_MISMATCH");
 const dd=evaluateRunnerDdEntry(x.ddState,"HYPE",x.atMs,x.releaseSha);
 if(dd.status!=="ENTRY_ALLOWED_BY_THIS_DD_ONLY")blockers.push(dd.reason);
 if(x.ddState&&!equal(x.ddState.accountEquityUsd,x.equity))blockers.push("DD_EQUITY_MISMATCH");
 const equityGross=implied/x.equity,walletGross=implied/x.walletBalance;
 if(!Number.isFinite(equityGross)||!Number.isFinite(walletGross))blockers.push("GROSS_INVALID");
 if(equityGross>1.5+1e-12)blockers.push("EQUITY_HYPE_CAP");
 if(walletGross>1.5+1e-12)blockers.push("WALLET_HYPE_CAP");
 const denominatorDifference=!equal(x.equity,x.walletBalance);
 // Difference is expected with unrealized PnL, not proof of a corrupt account.
 // Both checks are displayed, never silently switched or relaxed.
 return {status:blockers.length?"INCONSISTENT_OFFLINE":"CONSISTENT_OFFLINE_ONLY",blockers,orderAuthority:false as const,equityGross,walletGross,denominatorDifference};
}
