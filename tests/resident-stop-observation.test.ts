import test from 'node:test';import assert from 'node:assert/strict';
import {observeResidentProtection,q102ProofsFromIndependentEvidence} from '../lib/resident-stop-observation';
import { readStopOrdersWithBudgetRetry } from '../lib/resident-stop-observation';

test('an existing queue drains outside the reservation lock before the signed GET', async () => {
  const events: string[] = [];
  const busy = [2800, 85, 0];
  const orders = await readStopOrdersWithBudgetRetry(
    async () => { events.push('GET'); return [order]; },
    async ms => { events.push(String(ms)); },
    async () => busy.shift() ?? 0,
  );
  assert.deepEqual(events, ['2800', '85', 'GET']);
  assert.deepEqual(orders, [order]);
});

test('bounded advisory pacing never starves the real rate limiter or bypasses it', async () => {
  let waited = 0, calls = 0;
  const failure = new Error('ASTER_GLOBAL_RATE_BUDGET_SATURATED:4762');
  await assert.rejects(readStopOrdersWithBudgetRetry(
    async () => { calls++; throw failure; },
    async ms => { waited += ms; },
    async () => 2950,
  ), (err: unknown) => err === failure);
  assert.equal(waited, 3000);
  assert.equal(calls, 1);
});

test('a free queue and an unreadable hint still use the normal signed GET path', async () => {
  for (const ahead of [async () => 0, async () => { throw new Error('unavailable'); }]) {
    assert.equal(await readStopOrdersWithBudgetRetry(async () => 17,
      async () => { assert.fail('unnecessary wait'); }, ahead), 17);
  }
});

test('a deferred local read waits once and reserves through the same signed GET client', async () => {
  const events: string[] = [];
  const read = async () => {
    events.push('get');
    if (events.length === 1) throw new Error('ASTER_GLOBAL_RATE_BUDGET_SATURATED:4762');
    return [order];
  };
  const rows = await readStopOrdersWithBudgetRetry(read, async ms => { events.push(String(ms)); });
  assert.deepEqual(rows, [order]);
  assert.deepEqual(events, ['get', '4762', 'get']);
});

test('a second local deferral is returned to the fail-closed observation writer', async () => {
  let attempts = 0;
  await assert.rejects(readStopOrdersWithBudgetRetry(async () => {
    attempts++;
    throw new Error('ASTER_GLOBAL_RATE_BUDGET_SATURATED:4967');
  }, async () => {}), /SATURATED:4967/);
  assert.equal(attempts, 2);
});

test('never replay a completed request, an unknown failure or an excessive delay', async () => {
  for (const message of ['HTTP 429', 'ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT', 'ETIMEDOUT',
    'ASTER_GLOBAL_RATE_BUDGET_SATURATED:0', 'ASTER_GLOBAL_RATE_BUDGET_SATURATED:5001',
    'ASTER_GLOBAL_RATE_BUDGET_SATURATED:4012x', 'response ASTER_GLOBAL_RATE_BUDGET_SATURATED:4012',
    'STOP_OWNER_PINS_CHANGED_DURING_OBSERVATION']) {
    let attempts = 0;
    const failure = new Error(message);
    await assert.rejects(readStopOrdersWithBudgetRetry(async () => {
      attempts++;
      throw failure;
    }, async () => { assert.fail('unexpected retry'); }), (error: unknown) => error === failure);
    assert.equal(attempts, 1);
  }
  class VenueError extends Error {}
  await assert.rejects(readStopOrdersWithBudgetRetry(async () => {
    throw new VenueError('ASTER_GLOBAL_RATE_BUDGET_SATURATED:4762');
  }, async () => { assert.fail('a venue response is not a local deferral'); }), VenueError);
  assert.deepEqual(await readStopOrdersWithBudgetRetry(async () => [], async () => {
    assert.fail('no delay on success');
  }), []);
});
const positions=[{symbol:'FETUSDT',positionAmt:'515'}];
const order={symbol:'FETUSDT',clientOrderId:'fet-stop-abc',orderId:55,type:'STOP_MARKET',side:'SELL',reduceOnly:true,status:'NEW',origQty:'515',executedQty:'0',stopPrice:'0.2419'};
const states={FET:{runtimeCommitSha:'7688ed7c93a1918d8b44837339b7da5584a868f5',updatedAt:10,position:{symbol:'FETUSDT',side:1,quantity:515,stopClientOrderId:order.clientOrderId,hardStop:.2419}}};
test('independent read-only observation verifies owned exact live FET stop',()=>{const s=observeResidentProtection(positions,[order],states,'new',10);assert.equal(s.positions[0].protected,true);assert.equal(s.ordersSent,0);assert.equal(s.positions[0].orders[0].orderId,55);});
for(const change of [{side:'BUY'},{origQty:'514'},{reduceOnly:false},{stopPrice:'.24'},{status:'UNKNOWN'}])test(`wrong venue shape is unprotected ${JSON.stringify(change)}`,()=>{assert.equal(observeResidentProtection(positions,[{...order,...change}],states,'new',10).unprotectedCount,1);});
test('duplicate and orphan STOPs remain invalid; writer SHA differs safely from pinned owner',()=>{assert.equal(observeResidentProtection(positions,[order,order],states,'new',10).unprotectedCount,1);assert.equal(observeResidentProtection(positions,[order],states,'other',10).unprotectedCount,0);assert.equal(observeResidentProtection([],[order],states,'new',10).orphanStops.length,1);});
test('V52 fixed emergency stop remains disabled/dynamic only',()=>{assert.equal(observeResidentProtection([{symbol:'TSLAUSDT',positionAmt:'1'}],[],{},'new',10).positions[0].readBackStatus,'DYNAMIC_BASIS_ONLY');});
for(const field of ['symbol','side','quantity','price','freshness'] as const)test(`owner ${field} mismatch cannot be protected`,()=>{
 const owner:any={symbol:'FETUSDT',side:1,quantity:515,stopClientOrderId:order.clientOrderId,hardStop:.2419};
 if(field==='symbol')owner.symbol='OTHERUSDT';if(field==='side')owner.side=-1;if(field==='quantity')owner.quantity=1;if(field==='price')delete owner.hardStop;
 const s={FET:{runtimeCommitSha:'7688ed7c93a1918d8b44837339b7da5584a868f5',updatedAt:field==='freshness'?1:500000,position:owner}};
 assert.equal(observeResidentProtection(positions,[order],s,'new',500000).positions[0].protected,false);
});

const q102Sha = "d".repeat(40);
const q102Unit = `disdex-quality102-causal-v1@${q102Sha}.service`;
const cgroup = `0::/system.slice/${q102Unit}`;
const checkedAt = 1_800_000_000_000;
function q102Fixture() {
 const start = checkedAt - 10_000;
 const stop = { protected:true, readBackStatus:"VERIFIED", clientOrderId:`q102-stop-${"c".repeat(22)}`,
  orderId:"90071992547409931", quantity:4.25, originalQuantity:5, symbol:"OPUSDT", side:"BUY", stopPrice:1.4, lastReconciledAt:start+500 };
 const state = {version:1, mode:"LIVE", strategyId:"QUALITY102_CAUSAL_V1", runtimeCommitSha:q102Sha,
  updatedAt:checkedAt-14_400_000,
  position:{symbol:stop.symbol, quantity:stop.quantity, side:-1, entryPrice:1.35, hardStop:0.05, residentStop:stop,
   stopLedger:{plans:[{clientOrderId:stop.clientOrderId}]}}};
 const tick = {schema:"disdex-runner-tick/v1", runnerId:state.strategyId, runtimeSha:q102Sha, expectedSha:q102Sha,
  serviceUnit:q102Unit, workingDirectory:`/home/deploy/disdex-trading/releases/${q102Sha}`, mainPid:1234,
  status:"held", reason:"QUALITY102_CAUSAL_V1_POSITION_HELD", tickStartedAt:start, tickCompletedAt:start+800};
 const positions = [{symbol:stop.symbol, positionAmt:"-4.25", positionSide:"BOTH" as const, entryPrice:"1.3500", markPrice:"1.35"}];
 const orders = [{symbol:stop.symbol, side:stop.side, clientOrderId:stop.clientOrderId, orderId:stop.orderId,
  reduceOnly:true, type:"STOP_MARKET", status:"PARTIALLY_FILLED", origQty:"5.00", executedQty:"0.75", stopPrice:"1.4000"}];
 return {state, tick, positions, orders};
}
function projectQ102(fixture = q102Fixture(), serviceCgroup = cgroup) {
 const {state,tick,positions,orders} = fixture;
 const proofs = q102ProofsFromIndependentEvidence(positions,orders,state,tick,serviceCgroup,q102Sha,checkedAt,q102Sha);
 return observeResidentProtection(positions,orders,{Q102:state},"b".repeat(40),checkedAt,[],proofs,{Q102:q102Sha});
}
test("Q102's active pinned hourly tick verifies the exact signed STOP even with an unchanged older entry record", () => {
 const result = projectQ102();
 assert.equal(result.unprotectedCount,0);
 assert.equal(result.positions[0].strategy,"Q102");
 assert.equal(result.positions[0].readBackStatus,"VERIFIED");
 assert.equal(result.ordersSent,0);
 assert.equal(result.cancelsSent,0);
});
for (const [label, edit] of Object.entries({
 "legacy SHA": (f:ReturnType<typeof q102Fixture>) => { f.tick.runtimeSha="a".repeat(40); },
 "stale tick": (f:ReturnType<typeof q102Fixture>) => { f.tick.tickCompletedAt-=3_900_000; f.tick.tickStartedAt-=3_900_000; },
 "failed decision": (f:ReturnType<typeof q102Fixture>) => { f.tick.status="blocked"; },
 "stale reconciled STOP": (f:ReturnType<typeof q102Fixture>) => { f.state.position.residentStop.lastReconciledAt=f.tick.tickStartedAt-1; },
 "different entry price": (f:ReturnType<typeof q102Fixture>) => { f.positions[0].entryPrice="1.36"; },
 "order ID mismatch": (f:ReturnType<typeof q102Fixture>) => { f.orders[0].orderId="90071992547409932"; },
 "unparseable order ID": (f:ReturnType<typeof q102Fixture>) => { f.orders[0].orderId="90071992547409931.0"; },
 "wrong price": (f:ReturnType<typeof q102Fixture>) => { f.orders[0].stopPrice="1.41"; },
 "uncovered remainder": (f:ReturnType<typeof q102Fixture>) => { f.orders[0].executedQty="0.8"; },
 "non-reduce-only order": (f:ReturnType<typeof q102Fixture>) => { f.orders[0].reduceOnly=false; },
 "duplicated order": (f:ReturnType<typeof q102Fixture>) => { f.orders.push({...f.orders[0]}); },
})) test(`Q102 ${label} stays unverified`, () => {
 const f = q102Fixture();
 edit(f);
 // A recently saved local position alone cannot claim the STOP either.
 f.state.updatedAt = f.tick.tickStartedAt - 1;
 assert.equal(projectQ102(f).unprotectedCount,1);
});
test("an unrelated PID cgroup cannot authorize the Q102 owner", () => {
 assert.equal(projectQ102(q102Fixture(),`0::/other.slice/unrelated.service`).unprotectedCount,1);
});

function completedQ102() {
 const f = q102Fixture(), t = f.tick.tickStartedAt;
 f.tick.status = "completed";
 f.tick.reason = "QUALITY102_CAUSAL_V1_ENTRY_FILLED";
 f.state.updatedAt = t + 650;
 Object.assign(f.state.position, {entryTs:t+100});
 Object.assign(f.state, {lastReconciledAt:t+350, pending:null});
 Object.assign(f.orders[0], {status:"NEW", origQty:"4.25", executedQty:"0"});
 f.state.position.residentStop.originalQuantity = 4.25;
 return f;
}
test("Q102 verifies a newly filled position before the next hourly held tick", () => {
 const result = projectQ102(completedQ102());
 assert.equal(result.unprotectedCount, 0);
 assert.equal(result.positions[0].strategy, "Q102");
 assert.equal(result.positions[0].readBackStatus, "VERIFIED");
});
test("Q102 completed tick requires fresh entry evidence and exact independent STOP ownership", () => {
 for(const change of [
  (f:any)=>f.tick.status="held",
  (f:any)=>f.tick.reason="QUALITY102_CAUSAL_V1_POSITION_HELD",
  (f:any)=>f.state.pending={},
  (f:any)=>delete f.state.position.entryTs,
  (f:any)=>f.state.position.entryTs=f.tick.tickStartedAt-1,
  (f:any)=>f.state.position.entryTs=f.tick.tickCompletedAt+1,
  (f:any)=>f.state.lastReconciledAt=f.tick.tickStartedAt-1,
  (f:any)=>f.state.updatedAt=f.tick.tickStartedAt-1,
  (f:any)=>f.state.position.residentStop.lastReconciledAt=f.tick.tickStartedAt-1,
  (f:any)=>f.orders[0].reduceOnly=false,
  (f:any)=>f.orders[0].origQty="3.25",
  (f:any)=>f.orders.push({...f.orders[0]}),
  (f:any)=>f.tick.expectedSha="e".repeat(40)
 ]){
  const f=completedQ102(); change(f);
  assert.equal(projectQ102(f).unprotectedCount,1,change.toString());
 }
});
