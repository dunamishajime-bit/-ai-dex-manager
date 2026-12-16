import {createHash} from "node:crypto";
import {RUNNER_DD_IDS,type RunnerDdId,type RunnerDdObservation} from "./disdex-runner-cumulative-dd";
import type { Stable4OperatorRoundTrip } from "./stable4-live-manual-roundtrip";
import type { Stable4ExternalOrder } from "./stable4-live-external-order";
export type LiveDdBaseline={schema:"stable4-live-baseline/v1";atMs:number;releaseSha:string;equityUsd:number;ownerGoalId:string;retainedUsdfDust?:string};
export type LiveOwnedOrder={runner:RunnerDdId;symbol:string;clientOrderId:string;orderId:string;reduceOnly:boolean};
type Row=Record<string,unknown>;
function fail(reason:string):never {throw Error("STABLE4_LIVE_ACCOUNTING_"+reason);}
function value(raw:unknown):number{
 if((typeof raw!=="string"&&typeof raw!=="number")||(typeof raw==="string"&&!raw.trim()))return fail("VALUE_MISSING");
 const n=Number(raw);if(!Number.isFinite(n))return fail("VALUE_INVALID");return n;
}
export function exactVenueId(raw:unknown):string{
 if(typeof raw==="number"){if(!Number.isSafeInteger(raw)||raw<0)return fail("ID_PRECISION_LOST");return String(raw);}
 if(typeof raw!=="string"||!/^\d+$/.test(raw))return fail("ID_MISSING");return raw;
}
const OPERATOR = "OWNER_MANUAL" as const;
type AccountingOwner = RunnerDdId | typeof OPERATOR;
type Window={runner:AccountingOwner;start:number;end?:number};
type Holdings=Partial<Record<AccountingOwner,number>>;
const accountingOwners = [...RUNNER_DD_IDS, OPERATOR];
const venueIdHash = (id: unknown): string => createHash("sha256").update(exactVenueId(id)).digest("hex");

export function verifiedOperatorOrders(trips: readonly Stable4OperatorRoundTrip[], fills: Row[]) {
  const result = new Map<string, { runner: typeof OPERATOR; reduceOnly: boolean }>();
  for (const { symbol, opening, closing } of trips) {
    if (opening.side === closing.side || opening.quantity !== closing.quantity || opening.atMs >= closing.atMs)
      fail("OPERATOR_ROUND_TRIP_NOT_FLAT");
    for (const proof of [opening, closing]) {
      const signed = fills.filter(fill => fill.symbol === symbol && venueIdHash(fill.orderId) === proof.orderSha256);
      if (signed.length !== 1) fail("OPERATOR_ORDER_FILL_NOT_UNIQUE");
      const fill = signed[0];
      if (venueIdHash(fill.id) !== proof.fillSha256 || fill.positionSide !== "BOTH"
        || fill.side !== proof.side || value(fill.time) !== proof.atMs
        || value(fill.qty) !== proof.quantity || value(fill.price) !== proof.price)
        fail("OPERATOR_ORDER_FILL_MISMATCH");
      const key = symbol + "|" + exactVenueId(fill.orderId);
      if (result.has(key)) fail("OPERATOR_ORDER_CONFLICT");
      result.set(key, {runner: OPERATOR, reduceOnly: proof === closing});
    }
  }
  return result;
}
const sumHoldings=(h:Holdings)=>Object.values(h).reduce((sum,n)=>sum+(n??0),0);
export function reconcileStable4LiveMark(input:{baseline:LiveDdBaseline;atMs:number;walletBalance:number;orders:LiveOwnedOrder[];fills:Row[];income:Row[];positions:Row[];operatorRoundTrips?:readonly Stable4OperatorRoundTrip[];externalOrders?:ReadonlyMap<string,Stable4ExternalOrder>}){
 const b=input.baseline,t=input.atMs;
 if(b?.schema!=="stable4-live-baseline/v1"||!Number.isSafeInteger(b.atMs)||b.atMs<=0||!Number.isSafeInteger(t)||t<=b.atMs
  ||!/^[a-f0-9]{40}$/.test(b.releaseSha)||!Number.isFinite(b.equityUsd)||b.equityUsd<=0)fail("BASELINE_INVALID");
 const net=Object.fromEntries(RUNNER_DD_IDS.map(r=>[r,0])) as Record<RunnerDdId,number>;
 const owned=new Map<string,LiveOwnedOrder>();
 for(const o of input.orders){
  if(!RUNNER_DD_IDS.includes(o.runner)||!o.symbol||!o.clientOrderId)fail("ORDER_OWNER_INVALID");
  const key=o.symbol+"|"+exactVenueId(o.orderId),prior=owned.get(key);
  if(prior&&(prior.runner!==o.runner||prior.clientOrderId!==o.clientOrderId))fail("ORDER_OWNER_CONFLICT");
  owned.set(key,o);
 }
 const current=new Map<string,Holdings>(),timeline=new Map<string,{at:number;holdings:Holdings}[]>(),windows=new Map<string,Window[]>(),tradeOwners=new Map<string,AccountingOwner>();
 const seenFills=new Map<string,string>();
 const fills=input.fills.filter(f=>value(f.time)>b.atMs&&value(f.time)<=t).sort((a,c)=>{
  const dt=value(a.time)-value(c.time);if(dt)return dt;
  const ai=BigInt(exactVenueId(a.id)),bi=BigInt(exactVenueId(c.id));return ai<bi?-1:ai>bi?1:0;
 });
 const operatorOrders=verifiedOperatorOrders(input.operatorRoundTrips??[],fills);
 for(const key of operatorOrders.keys())if(owned.has(key))fail("OPERATOR_ORDER_CONFLICTS_WITH_RUNNER");
 const externalOrders=input.externalOrders;
 for(const key of externalOrders?.keys()??[])if(owned.has(key)||operatorOrders.has(key))fail("EXTERNAL_ORDER_CONFLICT");
 let operatorPnlUsd=0,externalFills=0;
 const addPnl=(owner:AccountingOwner,amount:number)=>{
  if(owner===OPERATOR)operatorPnlUsd+=amount;
  else net[owner]+=amount;
 };
 for(const f of fills){
  const symbol=String(f.symbol||""),id=exactVenueId(f.id),key=symbol+"|"+id,serialized=JSON.stringify(f);
  if(seenFills.has(key)){if(seenFills.get(key)!==serialized)fail("FILL_ID_CONFLICT");continue;}seenFills.set(key,serialized);
  const orderKey=symbol+"|"+exactVenueId(f.orderId);
  const externalOrder=externalOrders?.get(orderKey);
  const o=owned.get(orderKey)??operatorOrders.get(orderKey)
   ??(externalOrder?{runner:OPERATOR,reduceOnly:externalOrder.reduceOnly}:undefined);
  if(!o)fail("FILL_OWNER_UNRESOLVED");
  const amount=value(f.qty),side=String(f.side),at=value(f.time);
  if(amount<=0||!["BUY","SELL"].includes(side))fail("FILL_INVALID");
  const delta=side==="BUY"?amount:-amount,holdings=current.get(symbol)||{};
  const total=sumHoldings(holdings),own=holdings[o.runner]??0;
  if(externalOrder){
   // Only standalone account activity is owned by this accounting bucket.
   // Out-of-band reductions of a Runner require its native ownership/STOP settlement.
   if(Math.abs(total-own)>1e-8)fail("EXTERNAL_TRADE_RUNNER_SETTLEMENT_REQUIRED");
   if(!o.reduceOnly&&own!==0&&Math.sign(own)!==Math.sign(delta))fail("EXTERNAL_REVERSAL_UNVERIFIED");
   externalFills++;
  }
  if(o.runner===OPERATOR?Math.abs(total-own)>1e-8:Math.abs(holdings[OPERATOR]??0)>1e-8)
   fail("OPERATOR_AND_RUNNER_INVENTORY_OVERLAP");
  const reducing=total!==0&&Math.sign(total)!==Math.sign(delta);
  if(o.reduceOnly&&(!reducing||Math.abs(delta)>Math.abs(own)+1e-8))fail("REDUCE_OWNERSHIP_INVALID");
  if(reducing&&(own===0||Math.abs(delta)>Math.abs(own)+1e-8)&&Math.abs(total-own)>1e-8)fail("CROSS_OWNER_REDUCE");
  tradeOwners.set(key,o.runner);
  const next=own+delta,list=windows.get(symbol)||[];
  if(own!==0&&(Math.abs(next)<1e-8||Math.sign(next)!==Math.sign(own))){
   const active=list.find(w=>w.runner===o.runner&&w.end===undefined);
   if(!active)fail("OWNERSHIP_WINDOW_MISSING");active.end=at;
  }
  if(Math.abs(next)<1e-8)delete holdings[o.runner];
  else{
   holdings[o.runner]=next;
   if(own===0||Math.sign(next)!==Math.sign(own))list.push({runner:o.runner,start:at});
  }
  windows.set(symbol,list);current.set(symbol,holdings);
  const marks=timeline.get(symbol)||[];marks.push({at,holdings:{...holdings}});timeline.set(symbol,marks);
 }
 let external=0;const seenIncome=new Map<string,string>();
 for(const row of input.income){
  const at=value(row.time);if(at<=b.atMs||at>t)continue;
  const amount=value(row.income);if(String(row.asset)!=="USDT")fail("UNSUPPORTED_INCOME_ASSET");
  const type=String(row.incomeType),symbol=String(row.symbol||""),id=exactVenueId(row.tranId),key=id+"|"+type+"|"+symbol,serialized=JSON.stringify(row);
  if(seenIncome.has(key)){if(seenIncome.get(key)!==serialized)fail("INCOME_ID_CONFLICT");continue;}seenIncome.set(key,serialized);
  if(["TRANSFER","INTERNAL_TRANSFER","DEPOSIT","WITHDRAW"].includes(type)){external+=amount;continue;}
  if(type==="APOLLOX_DEX_REBATE_RECOMMENDED"){
   if(symbol||amount<=0||![undefined,null,"","0",0].includes(row.tradeId as string|number|null|undefined))fail("INCOME_OWNER_UNRESOLVED");
   external+=amount;continue;
  }
  if(type==="FUNDING_FEE"&&symbol){
   const marks=timeline.get(symbol)||[];
   if(marks.some(m=>m.at===at))fail("FUNDING_FILL_TIME_ORDER_UNVERIFIED");
   const prior=marks.filter(m=>m.at<at).at(-1)?.holdings;
   const total=prior?sumHoldings(prior):0;
   if(!prior||Math.abs(total)<1e-8)fail("FUNDING_OWNER_UNRESOLVED");
   for(const owner of accountingOwners)if(prior[owner])addPnl(owner,amount*Math.abs(prior[owner]!/total));
   continue;
  }
  let owner:AccountingOwner|undefined;
  if(row.tradeId!==undefined&&row.tradeId!==""&&String(row.tradeId)!=="0")owner=tradeOwners.get(symbol+"|"+exactVenueId(row.tradeId));
  if(!owner&&symbol){
   const candidates=[...new Set((windows.get(symbol)||[]).filter(w=>w.start<=at&&(w.end===undefined||w.end>=at)).map(w=>w.runner))];
   if(candidates.length===1)owner=candidates[0];else if(candidates.length>1)fail("INCOME_OWNER_AMBIGUOUS");
  }
  if(owner){addPnl(owner,amount);continue;}
  if(amount===0)continue;
  // A positive account-level rebate is recorded as neutral unallocated cash,
  // never fabricated as a Runner profit. Unowned debits/trading PnL fail.
  if(amount>0&&["COMMISSION_REBATE","REFERRAL_KICKBACK","WELCOME_BONUS","BONUS"].includes(type)){external+=amount;continue;}
  fail("INCOME_OWNER_UNRESOLVED");
 }
 let unrealized=0,openPositions=0;
 const marked=new Set<string>();
 for(const p of input.positions){
  const qty=value(p.positionAmt);if(qty===0)continue;
  if(p.positionSide!==undefined&&p.positionSide!=="BOTH")fail("HEDGE_MODE_UNSUPPORTED");
  const symbol=String(p.symbol||"");if(marked.has(symbol))fail("DUPLICATE_POSITION");marked.add(symbol);
  const holding=current.get(symbol);if(!holding)fail("POSITION_OWNER_UNRESOLVED");
  if(Math.abs(holding[OPERATOR]??0)>1e-8)fail("OPERATOR_INVENTORY_UNSETTLED");
  const ownedQuantity=sumHoldings(holding);
  if(Math.abs(ownedQuantity-qty)>Math.max(1e-8,Math.abs(qty)*1e-9))fail("POSITION_QUANTITY_MISMATCH");
  const pnl=value(p.unRealizedProfit??p.unrealizedProfit);
  for(const runner of RUNNER_DD_IDS)if(holding[runner])net[runner]+=pnl*Math.abs(holding[runner]!/ownedQuantity);
  unrealized+=pnl;openPositions++;
 }
 for(const [symbol,holding] of current){if(Math.abs(sumHoldings(holding))>1e-8&&!marked.has(symbol))fail("OWNED_POSITION_NOT_IN_SIGNED_MARK");}
 const equity=value(input.walletBalance)+unrealized;if(equity<=0)fail("EQUITY_NONPOSITIVE");
 const sum=Object.values(net).reduce((a,c)=>a+c,0),drift=equity-b.equityUsd-external-sum-operatorPnlUsd;
 if(Math.abs(drift)>Math.max(.00001,1e-8*Math.max(equity,b.equityUsd)))fail("ACCOUNT_RECONCILIATION_FAILED");
 const proofId="live:"+createHash("sha256").update(JSON.stringify({at:t,equity,net,external,operatorPnlUsd,income:[...seenIncome.keys()],fills:[...seenFills.keys()]})).digest("hex");
 const observation:RunnerDdObservation={atMs:t,exactReleaseSha:b.releaseSha,proofId,accountEquityUsd:equity,externalNetFlowUsd:external,netMtmPnlUsd:net,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
 return {observation,cumulativeExternalFlowUsd:external,cumulativeOperatorPnlUsd:operatorPnlUsd,
  openPositions,ownedFills:seenFills.size-operatorOrders.size-externalFills,
  operatorFills:operatorOrders.size+externalFills,externalFills,incomeRows:seenIncome.size};
}
