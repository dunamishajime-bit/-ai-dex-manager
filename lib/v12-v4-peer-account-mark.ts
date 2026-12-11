import type {V4FreshQ102HeldProof} from "./v12-v4-q102-held-peer-proof";
import {v4PeerOwners,type V4PeerSource,type V4PeerLineageMode} from "./v12-v4-peer-state-owners";
import {addV4PeerPending} from "./v12-v4-peer-pending";
import type {Event,State} from "./v12-v4-production-lifecycle";
import type {PendingExposureRegistry} from "./disdex-pending-exposure-registry";
export type V4SignedMark={capturedAt:number;equityUsd:number;positions:Array<{symbol:string;quantity:number;markPrice:number}>};
export function buildV4AccountMark(x:{sources:V4PeerSource[];venue:V4SignedMark;registry:PendingExposureRegistry;state:State;expectedPeerSha:string;now:number;eventId:string;peerLineageMode?:V4PeerLineageMode;q102HeldProof?:V4FreshQ102HeldProof}){
 if(x.venue.capturedAt>x.now||x.now-x.venue.capturedAt>30000||!(x.venue.equityUsd>0))throw Error("SIGNED_ACCOUNT_MARK_STALE");
 const owned=v4PeerOwners(x.sources,x.expectedPeerSha,x.now,x.peerLineageMode,x.q102HeldProof,x.venue.capturedAt);
 const v4BySymbol=new Map<string,{side:string;qty:number}>();
 for(const leg of Object.values(x.state.legs).filter(l=>l.qty>0&&l.status!=="CLOSED"&&l.status!=="CANCELLED")){
  const symbol=leg.candidate.symbol,side=leg.candidate.effectiveSide;
  const current=v4BySymbol.get(symbol);
  if(current&&current.side!==side)throw Error("V4_OPPOSING_VIRTUAL_LEGS");
  if(owned.some(r=>r.symbol===symbol))throw Error("V4_AND_PEER_SAME_SYMBOL_OWNER");
  v4BySymbol.set(symbol,{side,qty:(current?.qty??0)+leg.qty});
 }
 const live=x.venue.positions.filter(p=>Math.abs(p.quantity)>1e-12);
 if(live.length!==owned.length+v4BySymbol.size)throw Error("VENUE_POSITION_OWNER_COUNT_MISMATCH");
 const prices:Record<string,number>={};
 for(const p of live){
  const owner=owned.find(r=>r.symbol===p.symbol)??v4BySymbol.get(p.symbol);
  if(!owner||owner.side!==(p.quantity>0?"LONG":"SHORT")||
    Math.abs(owner.qty-Math.abs(p.quantity))>Math.max(1e-8,owner.qty*1e-7))
    throw Error("VENUE_OWNED_QUANTITY_MISMATCH");
  if(!(p.markPrice>0))throw Error("INVALID_MARK_PRICE");
  prices[p.symbol]=p.markPrice;
 }
 const foreign=addV4PeerPending(owned,x.registry,x.venue.equityUsd);
 const event:Event={type:"ACCOUNT_MARK",ts:x.now,eventId:x.eventId,equityUsd:x.venue.equityUsd,prices,foreign};
 return {event,peerSystems:8,orderEnabled:false as const};
}

/**
 * A signed STOP fill can explain one temporary peer/venue mismatch. This is
 * deliberately not a synthetic flat peer or permission to write an account mark.
 */
export async function readV4SettledQ102Stop(x:{now:number;soleOwner:{owner:string;symbol:string;side:string;qty:number};
 peer:V4PeerSource;readOrder:(symbol:string,cid:string)=>Promise<unknown>}):Promise<boolean>{
 const p=x.peer.raw.position,stop=p?.residentStop,s=x.peer.service,o=x.soleOwner;
 const side=o.side==="LONG"?"SELL":o.side==="SHORT"?"BUY":undefined;
 if(o.owner!=="Q102"||!side||x.peer.kind!=="Q102"||x.peer.raw.mode!=="LIVE"||
    x.peer.raw.version!==1||x.peer.raw.strategyId!=="QUALITY102_CAUSAL_V1"||
    x.peer.programShaSource!=="STATE"||x.peer.raw.runtimeCommitSha!==x.peer.programSha||
    !/^[a-f0-9]{40}$/.test(x.peer.programSha)||!s?.active||!Number.isSafeInteger(s.mainPid)||!(s.mainPid>0)||
    s.unit!=="disdex-quality102-causal-v1@"+x.peer.programSha+".service"||
    !Number.isSafeInteger(s.observedAt)||s.observedAt>x.now||x.now-s.observedAt>15000||
    x.peer.raw.pending!=null||x.peer.raw.pendingOrder!=null||!p||
    p.symbol!==o.symbol||p.side!==(o.side==="SHORT"?-1:1)||
    !Number.isSafeInteger(p.entryTs)||p.entryTs>x.now||
    !Number.isFinite(o.qty)||!(o.qty>0)||p.quantity!==o.qty||
    stop?.protected!==true||stop.readBackStatus!=="VERIFIED"||stop.symbol!==o.symbol||
    stop.side!==side||stop.quantity!==o.qty||stop.originalQuantity!==o.qty||
    !Number.isSafeInteger(stop.lastReconciledAt)||stop.lastReconciledAt<p.entryTs||stop.lastReconciledAt>x.now||
    !Number.isFinite(stop.stopPrice)||!(stop.stopPrice>0)||
    typeof stop.clientOrderId!=="string"||!/^q102-stop-[a-f0-9]{22}$/.test(stop.clientOrderId)||
    !/^[1-9][0-9]*$/.test(String(stop.orderId)))return false;
 try{
  const f=await x.readOrder(o.symbol,stop.clientOrderId) as Record<string,unknown>|null;
  const filledAt=f?.updateTime;
  return !!f&&f.symbol===o.symbol&&f.clientOrderId===stop.clientOrderId&&
   String(f.orderId)===String(stop.orderId)&&f.status==="FILLED"&&
   ((f.type==="STOP_MARKET"&&(f.origType===undefined||f.origType==="STOP_MARKET"))||
    (f.type==="MARKET"&&f.origType==="STOP_MARKET"))&&f.workingType==="MARK_PRICE"&&
   f.side===side&&f.positionSide==="BOTH"&&f.reduceOnly===true&&
   typeof f.origQty==="string"&&typeof f.executedQty==="string"&&
   Number(f.origQty)===o.qty&&Number(f.executedQty)===o.qty&&
   Number(f.stopPrice)===stop.stopPrice&&typeof filledAt==="number"&&Number.isSafeInteger(filledAt)&&
   filledAt>=stop.lastReconciledAt&&filledAt<=x.now&&x.now-filledAt<=65*60000;
 }catch{return false;}
}
