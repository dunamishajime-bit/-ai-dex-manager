import {createHash} from "node:crypto";
import {advanceRunnerCumulativeDd,initializeRunnerCumulativeDd,RUNNER_DD_IDS,type RunnerDdAmounts} from "../lib/disdex-runner-cumulative-dd";
import test from "node:test";import assert from "node:assert/strict";
import {reconcileStable4LiveMark} from "../lib/stable4-live-accounting";
const base={schema:"stable4-live-baseline/v1",atMs:1000,releaseSha:"a".repeat(40),equityUsd:100,ownerGoalId:"8f987580-4c83-4838-b18f-92c4c2f256bf"} as const;
const orders=[{runner:"FET",symbol:"FETUSDT",clientOrderId:"entry",orderId:"90071992547409930",reduceOnly:false},
{runner:"FET",symbol:"FETUSDT",clientOrderId:"exit",orderId:"90071992547409931",reduceOnly:true}] as any;
const fills=[{symbol:"FETUSDT",id:"90071992547409940",orderId:"90071992547409930",side:"BUY",qty:"10",time:2000},
{symbol:"FETUSDT",id:"90071992547409941",orderId:"90071992547409931",side:"SELL",qty:"5",time:4000}] as any;
const income=[{symbol:"FETUSDT",incomeType:"COMMISSION",income:"-0.05",asset:"USDT",time:2000,tradeId:"90071992547409940",tranId:"1"},
{symbol:"FETUSDT",incomeType:"REALIZED_PNL",income:"5",asset:"USDT",time:4000,tradeId:"90071992547409941",tranId:"2"},
{symbol:"FETUSDT",incomeType:"COMMISSION",income:"-0.02",asset:"USDT",time:4000,tradeId:"90071992547409941",tranId:"3"},
{symbol:"FETUSDT",incomeType:"FUNDING_FEE",income:"-0.01",asset:"USDT",time:3000,tranId:"4"}];
function input():any{return {baseline:base,atMs:5000,walletBalance:104.92,orders,fills,income,positions:[{symbol:"FETUSDT",positionAmt:"5",unRealizedProfit:"5",positionSide:"BOTH"}]};}
test("official partial fills, realized PnL, fees, funding and live marks reconcile by Runner",()=>{
 const r=reconcileStable4LiveMark(input());assert.ok(Math.abs(r.observation.accountEquityUsd-109.92)<1e-9);
 assert.ok(Math.abs(r.observation.netMtmPnlUsd.FET-9.92)<1e-9);
 assert.equal(r.observation.netMtmPnlUsd.IDLE,0);assert.equal(r.openPositions,1);
});
test("zero-quantity exchange rows are not owned positions",()=>{
 const x=input();x.positions.push(...Array.from({length:608},(_,i)=>({symbol:"ZERO"+i+"USDT",positionAmt:"0"})));
 assert.equal(reconcileStable4LiveMark(x).openPositions,1);
});
test("missing ownership, unsafe numeric IDs and unknown debits fail instead of filling zero",()=>{
 const a=input();a.orders=[];assert.throws(()=>reconcileStable4LiveMark(a),/OWNER/);
 const b=input();b.fills=[{...fills[0],id:90071992547409940},fills[1]];assert.throws(()=>reconcileStable4LiveMark(b),/ID_PRECISION/);
 const c=input();c.income=[...income,{incomeType:"COMMISSION",income:"-1",asset:"USDT",time:4500,tranId:"5"}];assert.throws(()=>reconcileStable4LiveMark(c),/OWNER/);
});
test("external transfers and unallocated positive rebates are explicit neutral flows",()=>{
 const x=input();x.walletBalance+=50;x.income=[...income,{incomeType:"TRANSFER",income:"50",asset:"USDT",time:4500,tranId:"5"}];
 const r=reconcileStable4LiveMark(x);assert.equal(r.observation.externalNetFlowUsd,50);
 assert.ok(Math.abs(r.observation.netMtmPnlUsd.FET-9.92)<1e-9);
});
test("venue recommendation rebate is neutral only for a positive account-level USDT credit",()=>{
 const rebate={symbol:"",incomeType:"APOLLOX_DEX_REBATE_RECOMMENDED",income:"0.00058003",asset:"USDT",time:4500,tradeId:"0",tranId:"5"};
 const x=input();x.walletBalance+=Number(rebate.income);x.income=[...income,rebate];
 const mark=reconcileStable4LiveMark(x);
 assert.equal(mark.observation.externalNetFlowUsd,Number(rebate.income));
 assert.ok(Math.abs(mark.observation.netMtmPnlUsd.FET-9.92)<1e-9);
 for(const change of [{income:"-0.00058003"},{symbol:"UNOWNEDUSDT"},{tradeId:"128"},{asset:"USDF"}]){
  assert.throws(()=>reconcileStable4LiveMark({...x,income:[...income,{...rebate,...change}]}),/OWNER_UNRESOLVED|UNSUPPORTED_INCOME_ASSET/);
 }
});
test("missing income, position quantity mismatch and missing nonzero mark fail conservation",()=>{
 const a=input();a.income=income.slice(1);assert.throws(()=>reconcileStable4LiveMark(a),/RECONCILIATION/);
 const b=input();b.positions=[{...b.positions[0],positionAmt:"6"}];assert.throws(()=>reconcileStable4LiveMark(b),/QUANTITY/);
 const c=input();c.positions=[{symbol:"FETUSDT",positionAmt:"5"}];assert.throws(()=>reconcileStable4LiveMark(c),/VALUE/);
});
test('same-direction holdings of different Runners share MTM and funding without a fake one-owner slot',()=>{
 const x=input();x.orders=[...orders,{runner:'IDLE',symbol:'FETUSDT',clientOrderId:'idle-entry',orderId:'90071992547409935',reduceOnly:false}];
 x.fills=[...fills,{symbol:'FETUSDT',id:'90071992547409945',orderId:'90071992547409935',side:'BUY',qty:'5',time:4500}];
 x.income=[...income,{symbol:'FETUSDT',incomeType:'FUNDING_FEE',income:'-1',asset:'USDT',time:4800,tranId:'9'}];
 x.walletBalance=103.92;x.positions=[{symbol:'FETUSDT',positionAmt:'10',unRealizedProfit:'10',positionSide:'BOTH'}];
 const r=reconcileStable4LiveMark(x);assert.ok(Math.abs(r.observation.netMtmPnlUsd.FET-9.42)<1e-9);assert.equal(r.observation.netMtmPnlUsd.IDLE,4.5);
});

const operatorFills = [
  {symbol:"EXAMPLEUSDT", orderId:"90071992547410020", id:"90071992547410030",
    positionSide:"BOTH", side:"SELL", time:5200, qty:"2", price:"8"},
  {symbol:"EXAMPLEUSDT", orderId:"90071992547410021", id:"90071992547410031",
    positionSide:"BOTH", side:"BUY", time:5500, qty:"2", price:"7.7"},
] as const;
const operatorIncome = [
  {symbol:"EXAMPLEUSDT", incomeType:"COMMISSION", income:"-0.15", tradeId:operatorFills[0].id, tranId:"21", time:5200, asset:"USDT"},
  {symbol:"EXAMPLEUSDT", incomeType:"REALIZED_PNL", income:"0.60", tradeId:operatorFills[1].id, tranId:"22", time:5500, asset:"USDT"},
  {symbol:"EXAMPLEUSDT", incomeType:"COMMISSION", income:"-0.25", tradeId:operatorFills[1].id, tranId:"23", time:5500, asset:"USDT"},
  {symbol:"EXAMPLEUSDT", incomeType:"FUNDING_FEE", income:"0.05", tranId:"24", time:5400, asset:"USDT"},
];
const hashed = (v: string) => createHash("sha256").update(v).digest("hex");
function operatorTrip(symbol = "EXAMPLEUSDT") {
  const [opening,closing] = operatorFills.map(fill => ({
    orderSha256: hashed(fill.orderId), fillSha256: hashed(fill.id), side: fill.side,
    atMs: fill.time, quantity: Number(fill.qty), price: Number(fill.price),
  }));
  return {symbol, opening, closing};
}
function operatorInput() {
  const x=input();
  return {...x, atMs:6000, walletBalance:x.walletBalance+0.25,
    fills:[...x.fills,...operatorFills], income:[...x.income,...operatorIncome],
    operatorRoundTrips:[operatorTrip()]};
}

test("fully verified operator cash effects preserve the seven Runner drawdown histories",()=>{
  const prior=reconcileStable4LiveMark(input());
  const initial=initializeRunnerCumulativeDd({...prior.observation,atMs:base.atMs,
    accountEquityUsd:base.equityUsd,proofId:"baseline",netMtmPnlUsd:Object.fromEntries(RUNNER_DD_IDS.map(key=>[key,0])) as RunnerDdAmounts});
  const running=advanceRunnerCumulativeDd(initial,prior.observation);
  const next=reconcileStable4LiveMark(operatorInput());
  assert.ok(Math.abs(next.cumulativeOperatorPnlUsd-0.25)<1e-9);
  assert.equal(next.operatorFills,2);
  assert.deepEqual(next.observation.netMtmPnlUsd,running.netMtmPnlUsd);
  assert.equal(next.observation.externalNetFlowUsd,0);
  const reconciled=advanceRunnerCumulativeDd(running,{...next.observation,operatorPnlDeltaUsd:next.cumulativeOperatorPnlUsd});
  assert.deepEqual(reconciled.runners,running.runners);
  assert.ok(Math.abs(reconciled.accountEquityUsd-running.accountEquityUsd-0.25)<1e-9);
  assert.throws(()=>advanceRunnerCumulativeDd(running,next.observation),/ACCOUNT_TO_RUNNER/);
});

test("a missing, changed or partial operator proof leaves DD unverified",()=>{
  const x=operatorInput();
  assert.throws(()=>reconcileStable4LiveMark({...x,operatorRoundTrips:[]}),/FILL_OWNER_UNRESOLVED/);
  const signedRows: Record<string,unknown>[] = x.fills;
  const incomplete={...x, fills:signedRows.filter(row=>row.id!==operatorFills[1].id)};
  assert.throws(()=>reconcileStable4LiveMark(incomplete),/OPERATOR_ORDER_FILL_NOT_UNIQUE/);
  const altered={...x, fills:signedRows.map(row=>row.id===operatorFills[1].id? {...row,price:"7.500"}:row)};
  assert.throws(()=>reconcileStable4LiveMark(altered),/OPERATOR_ORDER_FILL_MISMATCH/);
  const extra={...x,fills:[...x.fills,{...operatorFills[0],id:"90071992547410039",qty:"1"}]};
  assert.throws(()=>reconcileStable4LiveMark(extra),/OPERATOR_ORDER_FILL_NOT_UNIQUE/);
});

test("overlapping Runner ownership and duplicate owner proofs cannot be reassigned",()=>{
  const x=operatorInput();
  const mixed={...x, fills:[...fills,...operatorFills.map(f=>({...f,symbol:"FETUSDT"}))],
    operatorRoundTrips:[operatorTrip("FETUSDT")]};
  assert.throws(()=>reconcileStable4LiveMark(mixed),/OPERATOR_AND_RUNNER_INVENTORY_OVERLAP/);
  const collision={...x,orders:[...x.orders,{runner:"V4",symbol:"EXAMPLEUSDT",clientOrderId:"owned",orderId:operatorFills[0].orderId,reduceOnly:false}]};
  assert.throws(()=>reconcileStable4LiveMark(collision),/OPERATOR_ORDER_CONFLICTS_WITH_RUNNER/);
  assert.throws(()=>reconcileStable4LiveMark({...x,operatorRoundTrips:[operatorTrip(),operatorTrip()]}),/OPERATOR_ORDER_CONFLICT/);
});
