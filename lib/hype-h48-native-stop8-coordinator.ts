/**
 * Native H48 STOP8 source candidate. Not an installed runtime entrypoint.
 *
 * This module is NOT an installed VPS service, order permit or approval. The
 * only path to an order is through H48NativeOrderExecutor which independently
 * verifies the current exact Root/Owner cert, scoped permit, single writer,
 * Global HOLD release, Shared Risk, DD, Margin Guard and STOP8. Calls from
 * this coordinator do not replace any of these checks.
 *
 * UNKNOWN/pending, stale STOP or unmatched live position never cause a
 * duplicate order. Research grid progress remains durable in both FLAT and
 * OPEN modes so BASE-before-WSIG six-hour replay does not skip clocks.
 */
import type {AccountLockHandle} from "./disdex-account-order-lock";
import {classifyAsterRateBudgetFailure} from "./disdex-aster-rate-budget-policy";
import type {H48ExecutionJournal,H48SignedVenueSnapshot} from "./hype-h48-execution-journal";
import {advanceH48ResearchSequence} from "./hype-h48-research-sequence";
import {checkpointH48ResearchGrid} from "./hype-h48-execution-journal";
import type {H48ClosedHour,H48EntryBoundary} from "./hype-h48-research-entry";
import {
  prepareH48Stop8Entry,prepareH48Stop8TimeExit,type H48Stop8RootPositionEvidence,
} from "./hype-h48-stop8-policy-intent";
import {assessH48ProtectedRestart} from "./hype-h48-protected-restart";
import type {H48Stop8Intent} from "./hype-h48-resident-stop8";
import type {H48Stop8Retirement} from "./hype-h48-stop8-retirement";
import type {H48OrderExecutionOutcome} from "./hype-h48-native-order-executor";
import {evaluateH48SizingDdCandidate,type H48SizingContext,type H48SizingDdReceipt,type H48SizingDdVerifier} from "./hype-h48-entry-sizing-dd-candidate";
import {evaluateHypeH48TimeOnlyExit,createHypeH48TimeOnlyContract} from "./hype-stable4-time-only-contract";

export type H48NativeCoordinatorDecision=Readonly<{
  status:"HOLD_PROTECTED"|"RESEARCH_RECORDED"|"POSITION_PROTECTED"|"ORDER_HANDOFF";
  reason:string;
  tradingAuthorization:false;
  orderAuthority?:false;
  orderOutcome?:H48OrderExecutionOutcome;
}>;
export interface H48NativeOrderJournal {
  load():Promise<H48ExecutionJournal>;
  save(before:H48ExecutionJournal,after:H48ExecutionJournal,lease:AccountLockHandle):Promise<H48ExecutionJournal>;
}
export interface H48NativePositionPolicyAuthority {
  attestPosition(input:{
    contract:NonNullable<H48ExecutionJournal["position"]>["contract"];
    quantity:number;lease:AccountLockHandle;now:number;
  }):Promise<H48Stop8RootPositionEvidence>;
}
const held=(reason:string):H48NativeCoordinatorDecision=>({
  status:"HOLD_PROTECTED",reason,tradingAuthorization:false,orderAuthority:false,
});
type NativeDeps={
    sourceSha:string;planSha256:string;lease:AccountLockHandle;
    store:H48NativeOrderJournal;
    signedVenue:()=>Promise<H48SignedVenueSnapshot>;
    stop8:()=>Promise<H48Stop8Intent|null>;
    stopRetirement:()=>Promise<H48Stop8Retirement|null>;
    reconcileResidentStopFill?:(state:H48ExecutionJournal,stop:H48Stop8Intent)=>Promise<void>;
    root:H48NativePositionPolicyAuthority;
    readEntryEvidence:(context:H48SizingContext)=>Promise<H48SizingDdReceipt|undefined>;
    sizingVerifier?:H48SizingDdVerifier;
    order:{submitPrepared():Promise<H48OrderExecutionOutcome>};
    now?:()=>number;
};
type LegacyDeps={sourceSha:string;planSha256:string;now?:()=>number};
export class H48NativeStop8Coordinator {
  private readonly now:()=>number;
  private readonly legacy:boolean;
  constructor(private readonly dep:NativeDeps|LegacyDeps){
    if(!/^[a-f0-9]{40}$/.test(dep.sourceSha)
       ||!/^[a-f0-9]{64}$/.test(dep.planSha256))
      throw Error("H48_NATIVE_COORDINATOR_INVALID_PIN");
    this.legacy=!('lease' in dep);
    this.now=dep.now??Date.now;
  }
  async tick(input:{
    entry?:H48EntryBoundary;hypeClosed?:readonly H48ClosedHour[];
    btcClosed?:readonly H48ClosedHour[];
    exitBoundary?:{openTs:number;open:number;observedAt:number};
    /** Deprecated: quantity must originate exclusively from verified sizing evidence. */
    requestedQuantity?:number;
    /** Compatibility-only offline replay input; never grants authority. */
    sizing?:{receipt:H48SizingDdReceipt;verifier?:H48SizingDdVerifier;mode?:"OFFLINE_REPLAY"|"LIVE"};
    position?:{entryTs:number;entryPrice:number;quantity:number};
    stop8?:{active:boolean;owner?:string};
  }):Promise<H48NativeCoordinatorDecision>{
    const startedAt=this.now();
    if(!Number.isSafeInteger(startedAt)||startedAt<=0)return held("CLOCK_NOT_ATTESTED");
    if(this.legacy){
      const now=startedAt;
      if(input.position){
        if(!input.stop8?.active||input.stop8.owner!=="HYPE_H48_STOP8")return held("H48_STOP8_NOT_ACTIVE_OR_OWNER_UNVERIFIED");
        return {status:"POSITION_PROTECTED",reason:"H48_STOP8_POSITION_MONITORED",tradingAuthorization:false,orderAuthority:false};
      }
      if(!input.entry)return {status:"RESEARCH_RECORDED",reason:"NO_H48_ENTRY_BOUNDARY",tradingAuthorization:false,orderAuthority:false};
      if(!Number.isSafeInteger(input.entry.openTs)||input.entry.open<=0||input.entry.observedAt>now||now-input.entry.observedAt>30_000)return held("H48_ENTRY_CLOCK_OR_PRICE_UNVERIFIED");
      if(!input.sizing)return held("VERIFIED_SIZING_DD_RECEIPT_REQUIRED");
      const sizing=await evaluateH48SizingDdCandidate({sourceSha:this.dep.sourceSha,planSha256:this.dep.planSha256,now,entry:input.entry},input.sizing.receipt,input.sizing.verifier,input.sizing.mode??"OFFLINE_REPLAY");
      if(sizing.status==="BLOCKED")return held(sizing.reason);
      return {status:"RESEARCH_RECORDED",reason:"H48_ENTRY_CANDIDATE_RECORDED_NON_AUTHORIZING",tradingAuthorization:false,orderAuthority:false};
    }
    const d=this.dep as NativeDeps;
    let state=await d.store.load();
    let venue:H48SignedVenueSnapshot;
    try {
      venue=await d.signedVenue();
    } catch (error) {
      // This read precedes every journal mutation and order handoff. Return a
      // held cycle so the daemon can release the lease and publish the reason.
      const deferred=classifyAsterRateBudgetFailure(error);
      if(deferred)return held("H48_INITIAL_INVENTORY_DEFERRED:"+deferred.reason);
      throw Error("H48_INITIAL_INVENTORY_READ_FAILED",{cause:error});
    }
    const stop=await d.stop8(),receipt=await d.stopRetirement();
    // Signed inventory is timestamped when the GETs complete.
    const now=this.now();
    if(!Number.isSafeInteger(now)||now<startedAt)return held("CLOCK_NOT_ATTESTED");
    if(state.mode==="OPEN"&&stop?.stage==="CONFIRMED"&&d.reconcileResidentStopFill&&
       !venue.positions.some(p=>p.symbol==="HYPEUSDT"&&p.quantity!==0)&&
       !venue.openOrders.some(o=>o.symbol==="HYPEUSDT")){
      await d.reconcileResidentStopFill(state,stop);
      return {status:"POSITION_PROTECTED",reason:"H48_STOP8_FILL_AND_VENUE_FLAT_VERIFIED",
        tradingAuthorization:false,orderAuthority:false};
    }
    const safe=assessH48ProtectedRestart({
      journal:state,stop8:stop,stopRetirement:receipt,venue,
      runtimeSha:d.sourceSha,planSha256:d.planSha256,now,
    });
    if(safe.decision==="HOLD_PROTECTED_RECONCILIATION")
      return held(safe.reason);
    if(state.mode!=="FLAT"&&state.mode!=="OPEN")
      return held("PENDING_DO_NOT_RETRY");
    // Do not skip a 6h grid merely because an already-owned position is
    // protected. Persist the research clock before any attempt at an entry.
    if(input.entry&&(!input.hypeClosed||!input.btcClosed)&&state.mode==="FLAT")
      return held("H48_CLOSED_H1_MISSING");
    // Entry observations can be incomplete while a signed, protected exit is due.
    if(input.entry&&input.hypeClosed&&input.btcClosed){
      const sequence=advanceH48ResearchSequence({
        state:state.research,runtimeSha:d.sourceSha,now,entry:input.entry,
        hypeClosed:input.hypeClosed,btcClosed:input.btcClosed,
        existingHypePosition:state.mode!=="FLAT",
      });
      const checkpoint=checkpointH48ResearchGrid(state,sequence);
      state=await d.store.save(state,checkpoint,d.lease);
      if(state.mode==="FLAT"&&sequence.decision.status==="RESEARCH_CANDIDATE"){
        if(input.requestedQuantity!==undefined)return held("LEGACY_ENTRY_QUANTITY_FORBIDDEN");
        const context:H48SizingContext=structuredClone({sourceSha:d.sourceSha,planSha256:d.planSha256,now,entry:input.entry,venue});
        let evidence:H48SizingDdReceipt|undefined;
        try{evidence=await d.readEntryEvidence(structuredClone(context));}
        catch{return held("ENTRY_SIZING_DD_READ_FAILED");}
        const admittedAt=this.now();
        const sizing=await evaluateH48SizingDdCandidate({...context,now:admittedAt},evidence,d.sizingVerifier);
        if(sizing.status==="BLOCKED")return held(sizing.reason);
        const qty=sizing.quantity;
        const c=createHypeH48TimeOnlyContract({
          sourceSha:d.sourceSha,
          positionId:"H48|HYPEUSDT|"+context.entry.openTs,
          logicalEntryTs:context.entry.openTs,
        });
        const proof=await d.root.attestPosition({
          contract:c,quantity:qty,lease:d.lease,now:admittedAt,
        });
        const pending=prepareH48Stop8Entry({
          state,contract:c,evidence:proof,planSha256:d.planSha256,
          quantity:qty,referencePrice:context.entry.open,now:admittedAt,
        });
        await d.store.save(state,pending,d.lease);
        const outcome=await d.order.submitPrepared();
        return {status:"ORDER_HANDOFF",reason:"H48_STOP8_ENTRY_ROOT_ORDER_HANDOFF",
          orderOutcome:outcome,tradingAuthorization:false};
      }
    }
    if(state.mode==="FLAT")
      return {status:"RESEARCH_RECORDED",reason:"NO_H48_ENTRY_CANDIDATE",
        tradingAuthorization:false};
    if(!state.position)return held("OPEN_POSITION_STATE_MISSING");
    if(!input.exitBoundary)
      return {status:"POSITION_PROTECTED",reason:"H48_STOP8_POSITION_MONITORED",
        tradingAuthorization:false};
    const due=evaluateHypeH48TimeOnlyExit(state.position.contract,now,input.exitBoundary);
    if(!due.due)
      return {status:"POSITION_PROTECTED",reason:"H48_TIME48_NOT_DUE",
        tradingAuthorization:false};
    // CLOSE is allowed during canonical HOLD only under the distinct Root
    // protected reduce-only authorization inside H48NativeOrderExecutor.
    const proof=await d.root.attestPosition({
      contract:state.position.contract,quantity:state.position.quantity,
      lease:d.lease,now,
    });
    const pending=prepareH48Stop8TimeExit({
      state,contract:state.position.contract,
      evidence:proof,planSha256:d.planSha256,
      signedProtectedRestart:safe,exitBoundary:input.exitBoundary,now,
    });
    await d.store.save(state,pending,d.lease);
    const outcome=await d.order.submitPrepared();
    return {status:"ORDER_HANDOFF",reason:"H48_TIME48_REDUCE_ONLY_ROOT_ORDER_HANDOFF",
      orderOutcome:outcome,tradingAuthorization:false};
  }
}
