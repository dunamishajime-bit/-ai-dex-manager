import {createHash} from "node:crypto";
import {RUNNER_DD_IDS,type RunnerDdId,type RunnerDdObservation} from "./disdex-runner-cumulative-dd";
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
type Window={runner:RunnerDdId;start:number;end?:number};
type Holdings=Partial<Record<RunnerDdId,number>>;
const sumHoldings=(h:Holdings)=>Object.values(h).reduce((sum,n)=>sum+(n??0),0);
export function reconcileStable4LiveMark(input:{baseline:LiveDdBaseline;atMs:number;walletBalance:number;orders:LiveOwnedOrder[];fills:Row[];income:Row[];positions:Row[]}){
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
 const current=new Map<string,Holdings>(),timeline=new Map<string,{at:number;holdings:Holdings}[]>(),windows=new Map<string,Window[]>(),tradeOwners=new Map<string,RunnerDdId>();
 const seenFills=new Map<string,string>();
 const fills=input.fills.filter(f=>value(f.time)>b.atMs&&value(f.time)<=t).sort((a,c)=>{
  const dt=value(a.time)-value(c.time);if(dt)return dt;
  const ai=BigInt(exactVenueId(a.id)),bi=BigInt(exactVenueId(c.id));return ai<bi?-1:ai>bi?1:0;
 });
 for(const f of fills){
  const symbol=String(f.symbol||""),id=exactVenueId(f.id),key=symbol+"|"+id,serialized=JSON.stringify(f);
  if(seenFills.has(key)){if(seenFills.get(key)!==serialized)fail("FILL_ID_CONFLICT");continue;}seenFills.set(key,serialized);
  const o=owned.get(symbol+"|"+exactVenueId(f.orderId));if(!o)fail("FILL_OWNER_UNRESOLVED");
  const amount=value(f.qty),side=String(f.side),at=value(f.time);
  if(amount<=0||!["BUY","SELL"].includes(side))fail("FILL_INVALID");
  const delta=side==="BUY"?amount:-amount,holdings=current.get(symbol)||{};
  const total=sumHoldings(holdings),own=holdings[o.runner]??0;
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
   for(const runner of RUNNER_DD_IDS)if(prior[runner])net[runner]+=amount*Math.abs(prior[runner]!/total);
   continue;
  }
  let owner:RunnerDdId|undefined;
  if(row.tradeId!==undefined&&row.tradeId!==""&&String(row.tradeId)!=="0")owner=tradeOwners.get(symbol+"|"+exactVenueId(row.tradeId));
  if(!owner&&symbol){
   const candidates=[...new Set((windows.get(symbol)||[]).filter(w=>w.start<=at&&(w.end===undefined||w.end>=at)).map(w=>w.runner))];
   if(candidates.length===1)owner=candidates[0];else if(candidates.length>1)fail("INCOME_OWNER_AMBIGUOUS");
  }
  if(owner){net[owner]+=amount;continue;}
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
  const ownedQuantity=sumHoldings(holding);
  if(Math.abs(ownedQuantity-qty)>Math.max(1e-8,Math.abs(qty)*1e-9))fail("POSITION_QUANTITY_MISMATCH");
  const pnl=value(p.unRealizedProfit??p.unrealizedProfit);
  for(const runner of RUNNER_DD_IDS)if(holding[runner])net[runner]+=pnl*Math.abs(holding[runner]!/ownedQuantity);
  unrealized+=pnl;openPositions++;
 }
 for(const [symbol,holding] of current){if(Math.abs(sumHoldings(holding))>1e-8&&!marked.has(symbol))fail("OWNED_POSITION_NOT_IN_SIGNED_MARK");}
 const equity=value(input.walletBalance)+unrealized;if(equity<=0)fail("EQUITY_NONPOSITIVE");
 const sum=Object.values(net).reduce((a,c)=>a+c,0),drift=equity-b.equityUsd-external-sum;
 if(Math.abs(drift)>Math.max(.00001,1e-8*Math.max(equity,b.equityUsd)))fail("ACCOUNT_RECONCILIATION_FAILED");
 const proofId="live:"+createHash("sha256").update(JSON.stringify({at:t,equity,net,external,income:[...seenIncome.keys()],fills:[...seenFills.keys()]})).digest("hex");
 const observation:RunnerDdObservation={atMs:t,exactReleaseSha:b.releaseSha,proofId,accountEquityUsd:equity,externalNetFlowUsd:external,netMtmPnlUsd:net,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
 return {observation,cumulativeExternalFlowUsd:external,openPositions,ownedFills:seenFills.size,incomeRows:seenIncome.size};
}
