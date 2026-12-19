/**
 * Concrete V4 binding to the existing cross-strategy pending exposure registry.
 * All writes require the existing account lease. Reservation identity is the
 * persisted client ID, independent of lease/restart; no venue calls occur here.
 */
import {open,lstat} from "node:fs/promises";
import {dirname} from "node:path";
import type {AccountLockHandle} from "./disdex-account-order-lock";
import type {AsterOrderResponse} from "./aster-v3-client";
import {readPendingExposureRegistry,upsertPendingExposure,releasePendingExposure,type PendingExposureEntry,type PendingExposureRegistry} from "./disdex-pending-exposure-registry";
import {V4ExecutionStore,type V4ExecutionDocument} from "./v12-v4-execution-store";
import type {V4DurableOrderCommand,V4DispatchGuards} from "./v12-v4-durable-orders";
import {productionGross} from "./v12-v4-production-lifecycle";
import {V12_V4_MAXIMUM_DRAWDOWN} from "../config/v12V4AdoptionRiskPolicy";
import {V4_SIGNED_ACCOUNT_MAX_AGE_MS} from "./v12-v4-account-freshness";
import {isV4LocalEntryRejection} from "./v12-v4-local-entry-rejection";
export const V4_SHARED_OWNER="V12_V4";
/** The journal append time cannot make an older signed response fresh. */
export function hasFreshV4SharedAccountLedger(doc:V4ExecutionDocument,now:number):boolean{
 const mark=[...doc.state.journal].reverse().find(x=>x.type==="ACCOUNT_MARK");
 if(!mark||!Number.isFinite(now)||mark.ts>now)return false;
 const signed=(mark as typeof mark&{signedCapturedAt?:unknown});
 const capturedAt="signedCapturedAt" in signed?signed.signedCapturedAt:mark.ts;
 return typeof capturedAt==="number"&&Number.isFinite(capturedAt)&&capturedAt>0&&
  capturedAt<=mark.ts&&capturedAt<=now&&now-capturedAt<=V4_SIGNED_ACCOUNT_MAX_AGE_MS;
}
export function v4SharedReservationHeld(state:V4ExecutionDocument["state"]):boolean{
 return Boolean(state.initial.holdProtected||state.executionReview||
  state.maxDrawdown>V12_V4_MAXIMUM_DRAWDOWN+1e-12);
}
const active=(x:PendingExposureEntry)=>x.status!=="RELEASED";
function reservationIdentity(doc:V4ExecutionDocument,cid:string){
 const intent=doc.intents[cid],leg=intent&&doc.state.legs[intent.legId];
 if(!intent||intent.action!=="ENTRY"||!leg)throw Error("V4_RESERVATION_LEG_IDENTITY");
 return {intent,leg};
}
function verifyReservationRow(row:PendingExposureEntry,doc:V4ExecutionDocument,cid:string){
 const identity=reservationIdentity(doc,cid),{leg}=identity;
 if(row.reservationId!==cid||row.idempotencyKey!==cid||row.strategyId!==V4_SHARED_OWNER||row.sleeve!=="CRYPTO"||
   row.symbol!==leg.candidate.symbol||row.side!==leg.candidate.effectiveSide||row.runtimeSha!==doc.releaseSha)throw Error("V4_SHARED_RESERVATION_IDENTITY_CONFLICT");
 return identity;
}
/** Return the peer-accounting view only. Preserve the actual shared row, since
 * V4's lifecycle already charges the remaining reservation to its own Gross. */
export function v4PeerPendingRegistry(registry:PendingExposureRegistry,doc:V4ExecutionDocument,orders:readonly AsterOrderResponse[]):PendingExposureRegistry{
 const entries=registry.entries.filter(row=>{
  if(row.strategyId!==V4_SHARED_OWNER||!active(row))return true;
  const {intent,leg}=verifyReservationRow(row,doc,row.reservationId);
  const matches=orders.filter(order=>order.clientOrderId===row.reservationId);
  const [order]=matches, protection=doc.protections[leg.id];
  const quantityTolerance=Math.max(1e-8,leg.requestedQty*1e-10);
  if(intent.stage!=="ACKNOWLEDGED"||row.status!=="SUBMITTED"||leg.status!=="PENDING_ENTRY"||
     !(leg.qty>0&&leg.qty<leg.requestedQty&&leg.reservationUsd>0)||
     Math.abs(row.notionalUsd-leg.reservationUsd)>1e-8||
     protection?.phase!=="STOP_CONFIRMED"||Math.abs(protection.protectedQty-leg.qty)>quantityTolerance||
     matches.length!==1||intent.venueOrderId===undefined||String(order.orderId)!==String(intent.venueOrderId)||
     order.status!=="PARTIALLY_FILLED"||order.symbol!==row.symbol||order.type!=="MARKET"||
     order.side!==(row.side==="LONG"?"BUY":"SELL")||order.positionSide!=="BOTH"||order.reduceOnly!==false||
     !(Math.abs(Number(order.executedQty)-leg.qty)<=quantityTolerance)||
     !(Math.abs(Number(order.origQty)-leg.requestedQty)<=quantityTolerance))
   throw Error("V4_PARTIAL_ENTRY_RESERVATION_UNVERIFIED");
  return false;
 });
 return {...registry,entries};
}
function bucket(symbol:string,side:string,crypto:boolean){return [symbol,side,crypto?"CRYPTO":"STOCK"].join("|");}
// One complete registry read/write transaction at a time for a held account lease.
// Different processes cannot hold that lease concurrently; different managers
// in this process share this queue rather than racing read-modify-write.
const leaseTails=new WeakMap<AccountLockHandle,Promise<void>>();
function underLease<T>(lease:AccountLockHandle,task:()=>Promise<T>):Promise<T>{
 const previous=leaseTails.get(lease)??Promise.resolve();
 const run=previous.then(task,task),tail=run.then(()=>undefined,()=>undefined);
 leaseTails.set(lease,tail);
 void tail.then(()=>{if(leaseTails.get(lease)===tail)leaseTails.delete(lease);});
 return run;
}
export class V4SharedReservations{
 constructor(readonly store:V4ExecutionStore,readonly lease:AccountLockHandle,readonly path:string,readonly now:()=>number=Date.now){}
 async assertAccountLease(){
   // A long-running V4 reconciliation may span multiple account reads. Renew
   // only after the lock implementation has re-validated ownership; this does
   // not weaken the owner/lease identity or expiry checks below.
   const doc=await this.lease.renew();
  if(doc.accountScope!=="ASTER_FUTURES"||doc.ownerId!==this.lease.ownerId||doc.leaseId!==this.lease.leaseId||doc.expiresAt<=Date.now())throw Error("V4_ACCOUNT_LEASE_INVALID");
 }
 private async flush(){
  const stat=await lstat(this.path);if(stat.isSymbolicLink()||!stat.isFile())throw Error("V4_SHARED_PATH_UNSAFE");
  const file=await open(this.path,"r+");try{await file.sync();}finally{await file.close();}
  if(process.platform!=="win32"){
   const directory=await open(dirname(this.path),"r");try{await directory.sync();}finally{await directory.close();}
  }
  await this.assertAccountLease();
 }
 async reserve(cid:string,command:V4DurableOrderCommand){return underLease(this.lease,()=>this.reserveUnderLease(cid,command));}
 private async reserveUnderLease(cid:string,command:V4DurableOrderCommand){
  await this.assertAccountLease();
  const doc=this.store.read(),{intent,leg}=reservationIdentity(doc,cid),now=this.now();
  if(intent.stage!=="PREPARED"||JSON.stringify(intent.command)!==JSON.stringify(command)||
    leg.status!=="PENDING_ENTRY"||leg.qty!==0||command.symbol!==leg.candidate.symbol||command.positionSide!==leg.candidate.effectiveSide||
    Math.abs(command.quantity-leg.requestedQty)>1e-12||command.signalTs!==leg.entryTs)throw Error("V4_SHARED_RESERVATION_COMMAND_CONFLICT");
  if(!hasFreshV4SharedAccountLedger(doc,now))throw Error("FRESH_SHARED_ACCOUNT_LEDGER_REQUIRED");
  if(v4SharedReservationHeld(doc.state))throw Error("V4_SHARED_RESERVATION_HOLD");
  const registry=await readPendingExposureRegistry(this.path);
  if(registry.accountScope!=="ASTER_FUTURES")throw Error("V4_SHARED_ACCOUNT_SCOPE_CONFLICT");
  const peers=new Map<string,number>(),covered=new Map<string,number>();
  for(const row of registry.entries.filter(active)){
   if(row.strategyId===V4_SHARED_OWNER){
    verifyReservationRow(row,doc,row.reservationId);
    if(row.reservationId!==cid&&row.notionalUsd>doc.state.legs[doc.intents[row.reservationId].legId].reservationUsd+1e-8)
     throw Error("OWN_RESERVATION_NOT_IN_ACCOUNT_LEDGER");
   }else{
    const k=bucket(row.symbol,row.side,row.sleeve==="CRYPTO");peers.set(k,(peers.get(k)??0)+row.notionalUsd);
   }
  }
  for(const row of doc.state.foreign){
   const k=bucket(row.symbol,row.side,row.crypto);
   covered.set(k,(covered.get(k)??0)+row.pendingGross*doc.state.foreignBasisEquityUsd);
  }
  for(const [k,notional]of peers)if((covered.get(k)??0)+1e-8<notional)throw Error("PEER_RESERVATION_NOT_IN_ACCOUNT_LEDGER:"+k);
  const gross=productionGross(doc.state);
  if(gross.recovery>2.5+1e-12||gross.v12>3+1e-12||gross.crypto>3.5+1e-12||gross.total>4.75+1e-12)throw Error("V4_SHARED_GROSS_CAP");
  const prior=registry.entries.find(x=>x.reservationId===cid);
  if(prior){
   verifyReservationRow(prior,doc,cid);
   if(prior.status==="RELEASED"||Math.abs(prior.notionalUsd-leg.reservationUsd)>1e-8)throw Error("V4_SHARED_RESERVATION_ALREADY_RETIRED_OR_CHANGED");
   await this.assertAccountLease();return prior;
  }
  const row=await upsertPendingExposure({reservationId:cid,idempotencyKey:cid,strategyId:V4_SHARED_OWNER,
   sleeve:"CRYPTO",symbol:command.symbol,side:command.positionSide,notionalUsd:leg.reservationUsd,
   gross:leg.reservationUsd/doc.state.equityUsd,createdAt:now,runtimeSha:doc.releaseSha},this.path);
  await this.flush();return row;
 }
 async synchronize(cid:string){return underLease(this.lease,()=>this.synchronizeUnderLease(cid));}
 private async synchronizeUnderLease(cid:string){
  await this.assertAccountLease();
  const doc=this.store.read(),{intent,leg}=reservationIdentity(doc,cid);
  const registry=await readPendingExposureRegistry(this.path);
  if(registry.accountScope!=="ASTER_FUTURES")throw Error("V4_SHARED_ACCOUNT_SCOPE_CONFLICT");
  const row=registry.entries.find(x=>x.reservationId===cid);
  if(!row)throw Error("V4_SHARED_RESERVATION_MISSING");verifyReservationRow(row,doc,cid);
  if(intent.stage==="TERMINAL"){
   const terminal=doc.state.journal.find(x=>x.type==="ENTRY_TERMINAL"&&x.id===leg.id&&
    x.eventId==="venue-terminal:"+leg.candidate.symbol+":"+intent.venueOrderId);
   if(!isV4LocalEntryRejection(doc,cid)&&(!intent.venueOrderId||!terminal||leg.status==="PENDING_ENTRY"||leg.reservationUsd!==0))throw Error("VERIFIED_TERMINAL_FILL_JOURNAL_REQUIRED");
   if(row.status!=="RELEASED"){await releasePendingExposure(cid,this.path);await this.flush();}
   return;
  }
  if(row.status==="RELEASED")throw Error("V4_SHARED_RESERVATION_RELEASED_BEFORE_TERMINAL");
  // Ambiguous submissions retain the larger outstanding amount until order/trade reconciliation.
  const unknown=intent.stage==="UNKNOWN"||intent.stage==="SUBMITTING";
  const notional=unknown?Math.max(row.notionalUsd,leg.reservationUsd):leg.reservationUsd;
  await upsertPendingExposure({...row,notionalUsd:notional,gross:notional/doc.state.equityUsd,
   status:unknown?"UNKNOWN":intent.stage==="PREPARED"?"PENDING":"SUBMITTED",updatedAt:this.now()},this.path);
  await this.flush();
 }
}

/** Production wiring reuses the existing account lease; this does not grant authority. */
export function bindV4SharedDispatchGuards(reservations:V4SharedReservations,assertAuthority:V4DispatchGuards["assertAuthority"]):V4DispatchGuards{
 return {assertAuthority,assertAccountLease:()=>reservations.assertAccountLease(),reserveShared:async(cid,command)=>{await reservations.reserve(cid,command);}};
}
