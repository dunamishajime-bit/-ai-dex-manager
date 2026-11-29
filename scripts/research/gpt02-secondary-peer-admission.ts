/** Integration-only modeled admission arithmetic; never an execution permission. */
import {normalizePendingExposureRegistry,aggregatePendingExposure,type PendingExposureRegistry} from "../../lib/disdex-pending-exposure-registry";
import {evaluateOwnerStable4HardGross} from "../../lib/stable4-dd30-owner-hard-gross-candidate";
import {idleRouteRequestedGross} from "../../lib/idle-priority-short-live";
import {FET_BRK48_RESIDUAL as F} from "../../config/fetBrk48Runtime";
import type {IdlePrioritySymbol} from "../../config/idlePriorityShortPolicy";
export const RUNNERS=["V4","Q102","PENGU","FET","IDLE","HYPE","V52"] as const;
type Runner=typeof RUNNERS[number];
const baseline=new Set<Runner>(["V4","Q102","PENGU","FET","V52"]);
const owners:Record<string,Runner>={V12_V4:"V4",QUALITY102_CAUSAL_V1:"Q102",PENGU_DUAL_LS_V2_FINAL:"PENGU",FET_BRK48_RESIDUAL:"FET",IDLE_PRIORITY_SHORT:"IDLE",HYPE_LONG:"HYPE",V52:"V52",V11_EQ:"V52",V50_POST_OPEN_BASIS:"V52"};
type Position={runner:Runner,symbol:string,notional:number};
export type PeerFrame={kind:"OFFLINE_MODELED_PEER_FRAME",atMs:number,sourceSha:string,equity:number,
 peers:Record<Runner,{decisionTs:number,complete:boolean,acceptedThisTimestamp:boolean,maximumDd:number}>,
 positions:Position[],pending:PendingExposureRegistry,sharedSafetyPass:boolean};
export type Candidate={runner:"FET"|"HYPE"|"IDLE",symbol:string,route:string,atMs:number,requestedGross:number,cooldownUntil:number};
const finite=(x:unknown):x is number=>typeof x==="number"&&Number.isFinite(x)&&x>=0;
export function evaluateSecondaryPeerAdmission(frame:PeerFrame,c:Candidate){
 const block=(reason:string)=>({accepted:false,reason,gross:0,orderAuthority:false as const});
 if(!frame||frame.kind!=="OFFLINE_MODELED_PEER_FRAME"||!Number.isSafeInteger(frame.atMs)||frame.atMs<=0||frame.atMs!==c.atMs||!/^[a-f0-9]{40}$/.test(frame.sourceSha)||!finite(frame.equity)||frame.equity<=0)return block("FRAME_INVALID");
 if(!frame.peers||Object.keys(frame.peers).length!==7||RUNNERS.some(r=>{const p=frame.peers[r];return !p||p.complete!==true||p.decisionTs!==frame.atMs||typeof p.acceptedThisTimestamp!=="boolean"||!finite(p.maximumDd)||p.maximumDd>1;}))return block("PEER_STATE_INCOMPLETE_OR_STALE");
 if(frame.sharedSafetyPass!==true)return block("SHARED_SAFETY_UNVERIFIED");
 if(!["FET","HYPE","IDLE"].includes(c.runner)||!finite(c.requestedGross)||c.requestedGross<=0||!finite(c.cooldownUntil))return block("CANDIDATE_INVALID");
 if(frame.peers[c.runner].maximumDd>.30+1e-12)return block("RUNNER_CUMULATIVE_DD30");
 if(c.atMs<c.cooldownUntil)return block("COOLDOWN");
 if(!Array.isArray(frame.positions)||frame.positions.some(p=>!RUNNERS.includes(p.runner)||!p.symbol||!finite(p.notional)||p.notional<=0)||new Set(frame.positions.map(p=>p.symbol)).size!==frame.positions.length)return block("POSITION_OWNERSHIP_INVALID");
 let pending:PendingExposureRegistry;
 try{pending=normalizePendingExposureRegistry(frame.pending);}catch{return block("PENDING_INVALID");}
 if(pending.accountScope!=="ASTER_FUTURES"||pending.updatedAt>frame.atMs||frame.atMs-pending.updatedAt>90000)return block("PENDING_STALE");
 const active=pending.entries.filter(p=>p.status!=="RELEASED");
 if(active.some(p=>!owners[p.strategyId]||p.updatedAt>frame.atMs||p.createdAt>p.updatedAt||p.runtimeSha!==frame.sourceSha||p.gross<=0||p.notionalUsd<=0))return block("PENDING_OWNER_OR_SOURCE_UNVERIFIED");
 if(active.some(p=>p.status==="UNKNOWN"))return block("PENDING_UNKNOWN_RECONCILIATION");
 if(frame.positions.some(p=>p.symbol===c.symbol)||active.some(p=>p.symbol===c.symbol))return block("SYMBOL_OPEN_OR_PENDING");
 if(c.runner!=="IDLE"&&(frame.positions.some(p=>p.runner===c.runner)||active.some(p=>owners[p.strategyId]===c.runner)))return block("RUNNER_SLOT_OPEN_OR_PENDING");
 const actual={crypto:0,stock:0,hype:0};
 for(const p of frame.positions){const g=p.notional/frame.equity;if(p.runner==="V52")actual.stock+=g;else actual.crypto+=g;if(p.runner==="HYPE")actual.hype+=g;}
 // Re-mark reservations to current common equity; preserve greater recorded gross if drift.
 const conserv={...pending,entries:pending.entries.map(p=>({...p,gross:Math.max(p.gross,p.notionalUsd/frame.equity)}))};
 const a=aggregatePendingExposure(conserv),ph=a.byStrategyGross.HYPE_LONG??0;
 const available=Math.max(0,Math.min(3-actual.crypto-a.cryptoGross,4.25-actual.crypto-actual.stock-a.cryptoGross-a.stockGross));
 let g=c.requestedGross;
 if(c.runner==="IDLE"){
  if([...baseline].some(r=>frame.peers[r].acceptedThisTimestamp))return block("BASELINE_ACCEPTED_SAME_TIMESTAMP");
  if(frame.positions.some(p=>baseline.has(p.runner))||active.some(p=>baseline.has(owners[p.strategyId])))return block("BASELINE_OPEN_OR_PENDING");
  if(frame.positions.some(p=>p.runner==="HYPE")||active.some(p=>owners[p.strategyId]==="HYPE"))return block("NON_BASELINE_SIDECAR_EXPOSURE");
  if(!["TAOUSDT","TIAUSDT","DOTUSDT","JUPUSDT"].includes(c.symbol))return block("R26_SYMBOL_FILTER");
  if(g!==idleRouteRequestedGross(c.symbol as IdlePrioritySymbol,c.route))return block("IDLE_GROSS_MISMATCH");
 }else if(c.runner==="FET"){
  if(c.symbol!=="FETUSDT"||g>F.maximumGross)return block("FET_REQUEST_INVALID");
  g=Math.min(g,available);if(g+1e-10<F.minimumResidualGross)return block("FET_RESIDUAL_BELOW_MINIMUM");
 }else{
  if(c.symbol!=="HYPEUSDT"||g>1.5)return block("HYPE_REQUEST_INVALID");
 }
 const gross=evaluateOwnerStable4HardGross({currentCrypto:actual.crypto,currentStock:actual.stock,currentHype:actual.hype,pendingCrypto:a.cryptoGross,pendingStock:a.stockGross,pendingHype:ph,requestedCrypto:g,requestedStock:0,requestedHype:c.runner==="HYPE"?g:0});
 if(gross.status!=="WITHIN_ABSOLUTE_CAPS_NOT_AUTHORIZED")return block(gross.reasons.join("|"));
 return {accepted:true,reason:"MODELED_GROSS_AND_PEER_CHECK_ONLY",gross:g,orderAuthority:false as const};
}
