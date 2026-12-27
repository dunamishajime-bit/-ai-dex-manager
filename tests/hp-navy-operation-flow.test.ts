import assert from "node:assert/strict";
import test from "node:test";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { TestContext } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { jstDay,jstTime,runnerLabel,matchPositionOwner,operationMotion,RUNNERS,type OwnerPosition,
 confirmedSlotUsage,mergeRecentOperationEvents,type FlowEvent } from "../lib/hp-operation-summary";
import type { OfficialHistoryFill } from "../lib/aster-official-history-snapshot";
import type { RunnerOrderObservation } from "../lib/hp-order-availability";
import type { CurrentProductionRuntime } from "../lib/server/current-production-runtime";
import { loadOperationOwners } from "../lib/server/hp-operation-owners";
import { completeTick, V4_HP_TICK_MAX_AGE_MS } from "../lib/server/hp-runner-order-observation";
import { PositionExitSchedule } from "../components/features/PositionExitSchedule";
const owner:OwnerPosition={logic:"V4",symbol:"BTCUSDT",side:"LONG",quantity:0.01,entryPrice:100,signalAt:null,entryAt:null,fillAt:null};
test("seven lanes in the approved display order",()=>assert.deepEqual(RUNNERS.map(x=>x[1]),["V4","V52","PENGU","Q102","IDLE","HYPE","FET"]));
test("signed venue matching requires unique owner and exact side/quantity/price",()=>{
 assert.equal(matchPositionOwner([owner],owner),owner);
 assert.equal(matchPositionOwner([owner,{...owner,logic:"Q102"}],owner),null);
 for(const p of [{...owner,quantity:0.02},{...owner,entryPrice:120},{...owner,side:"SHORT"},{...owner,symbol:"ETHUSDT"}])assert.equal(matchPositionOwner([owner],p),null);
});
test("legacy V12 cannot be mislabelled as V4",()=>{
 assert.equal(runnerLabel("V12_X1.00_ALL","V12"),"V12");
 assert.equal(runnerLabel("V12_V4","V12"),"V4");
 assert.equal(runnerLabel("HYPE_TREND_LONG","UNATTRIBUTED"),"HYPE");
 assert.equal(runnerLabel("IDLE_PRIORITY_SHORT","UNATTRIBUTED"),"IDLE");
});
test("JST day boundary and unavailable timestamps",()=>{
 assert.notEqual(jstDay("2026-12-01T14:59:59Z"),jstDay("2026-12-01T15:00:00Z"));
 assert.equal(jstTime(null),"未取得");
 assert.equal(jstTime("invalid"),"未取得");
});
test("signal and skip motion uses a constant distance-based speed",()=>{
 for(const [,logic] of RUNNERS){
  const e=operationMotion("SIGNAL",logic,null);
  const s=operationMotion("SKIPPED",logic,null);
  const y=30+RUNNERS.findIndex(x=>x[1]===logic)*34;
  assert.equal(e.path,`M 112 132 H 165 V ${y} H 296 H 333 V 132 H 447`);
  assert.ok(e.tagFraction>0&&e.tagFraction<1);
  assert.ok(Math.abs(s.seconds-e.seconds-1.5)<1e-10);
 }
 assert.equal(operationMotion("ENTRY_FILL","V4",null).seconds,2.91);
 assert.equal(operationMotion("ENTRY_FILL","V4",null).path,"M 494 132 H 635 V 282");
 assert.equal(operationMotion("EXIT_FILL","V4",1).path,"M 635 282 V 132 H 746 V 83 H 856");
 assert.equal(operationMotion("EXIT_FILL","V4",-1).path,"M 635 282 V 132 H 746 V 181 H 856");
 assert.equal(operationMotion("EXIT_FILL","V4",null).path,"");
 assert.equal(operationMotion("SIGNAL","UNATTRIBUTED",null).path,"");
});


const v4Sha = "a".repeat(40);
const otherSha = "b".repeat(40);
const release = "/home/deploy/disdex-trading/releases/" + v4Sha;
const service = "disdex-v12-v4@" + v4Sha + ".service";
const checkAt = Date.parse("2026-12-17T03:50:00.000Z");
const fillAt = Date.parse("2026-12-16T10:00:53.450Z");
const fill: OfficialHistoryFill = {
  id: "90071992547409973", orderId: "90071992547410977", symbol: "ETHUSDT", side: "SELL",
  positionSide: "BOTH", quantity: 0.011, price: 1367.49, quoteQuantity: 15.04239,
  realizedPnl: 0, commission: 0.001, commissionAsset: "USDT", time: fillAt,
  executedAt: new Date(fillAt).toISOString(),
};
const pinnedRuntime = {
  productionReleaseShas: { v12: v4Sha },
  runtimeLineage: { units: { v12: { processActive: true, monitorOnly: false, matchesCurrent: false, mainPid: 101 } } },
} as unknown as CurrentProductionRuntime;
const observation: RunnerOrderObservation = {
  name: "V4", process: "RUNNING", sourceSha: v4Sha, permitExpiresAt: null, tickAt: null,
  decision: "UNKNOWN", runnerReportsNewOrdersAllowed: null,
};
const tick = {
  schema: "disdex-runner-tick/v1", runnerId: "V12_V4", expectedSha: v4Sha, runtimeSha: v4Sha,
  serviceUnit: service, workingDirectory: release, mainPid: 102, mode: null,
  tickStartedAt: checkAt - 3_000, tickCompletedAt: checkAt - 1_000, status: "blocked", outcome: "blocked",
  newOrdersAllowed: false,
};
function observeTick(report = tick, members = ["101", "102"]) {
  return completeTick(observation, report, "V12_V4", service, release, members, checkAt, V4_HP_TICK_MAX_AGE_MS);
}
function v4Ledger() {
  return {
    schema: 2, releaseSha: v4Sha,
    state: {
      legs: { entry: {
        id: "entry", status: "OPEN", qty: fill.quantity, entryNotional: fill.quoteQuantity, entryTs: fillAt,
        candidate: { symbol: "ETHUSDT", effectiveSide: "SHORT", route: "REC_X02_TIME_36H" },
      } },
      journal: [
        { type: "ENTRY_FILL", id: "entry", eventId: "venue-trade:ETHUSDT:" + fill.id, qty: fill.quantity },
        { type: "ENTRY_TERMINAL", id: "entry", eventId: "venue-terminal:ETHUSDT:" + fill.orderId },
      ],
    },
    intents: { original: { action: "ENTRY", legId: "entry", stage: "TERMINAL", venueOrderId: fill.orderId } },
  };
}
async function fixtureStore(t: TestContext) {
  const dir = await mkdtemp(join(tmpdir(), "disdex-hp-v4-owner-"));
  const path = join(dir, "orders.json");
  const before = process.env.V12_V4_EXECUTION_STORE_PATH;
  process.env.V12_V4_EXECUTION_STORE_PATH = path;
  t.after(async () => {
    if (before === undefined) delete process.env.V12_V4_EXECUTION_STORE_PATH;
    else process.env.V12_V4_EXECUTION_STORE_PATH = before;
    await rm(dir, { recursive: true, force: true });
  });
  return async (data = v4Ledger(), fills: readonly OfficialHistoryFill[] = [fill], proof = observeTick()) => {
    await writeFile(path, JSON.stringify(data));
    return loadOperationOwners(pinnedRuntime, { now: checkAt, officialFills: fills, v4Observation: proof });
  };
}
const liveEth = { symbol: "ETHUSDT", side: "SHORT", quantity: fill.quantity, entryPrice: fill.price };
function displayedV4Usage(data: Awaited<ReturnType<typeof loadOperationOwners>>, positions = [liveEth]) {
  return confirmedSlotUsage("V4", data.slots.find(x => x.name === "V4")?.used,
    positions.map(pos => matchPositionOwner(data.owners, pos)), "POSITION_RISK");
}

test("the exact ETH short appears once and a current Node child proves one open slot", async t => {
  const inspect = await fixtureStore(t);
  const data = await inspect(v4Ledger(), [fill, { ...fill }]);
  assert.equal(observeTick().decision, "BLOCKED");
  assert.equal(displayedV4Usage(data), 1);
  const [event] = data.events;
  assert.equal(data.events.length, 1);
  assert.deepEqual([event.id, event.logic, event.kind, event.side, event.at, event.executionPriceUsd],
    ["ETHUSDT:" + fill.id, "V4", "ENTRY_FILL", "SHORT", fill.executedAt, fill.price]);
  assert.equal(data.owners[0]?.fillAt, fill.executedAt);
});

test("confirmed V4 positions display the route deadline in JST and prefer a recorded exit decision", async t => {
  const inspect = await fixtureStore(t);
  const ledger = v4Ledger();
  const leg = ledger.state.legs.entry;
  leg.entryTs = Date.parse("2026-12-16T10:00:00Z");
  leg.candidate.route = "REC_X10_TIME_48H";
  const view = await inspect(ledger);
  const matched = matchPositionOwner(view.owners, liveEth);
  assert.deepEqual(matched?.exitSchedule, { at: "2026-12-18T10:00:00.000Z", basis: "TIME_LIMIT" });

  const render = (position: OwnerPosition | null, positionSource: "POSITION_RISK" | "ACCOUNT_DISCREPANCY") =>
    renderToStaticMarkup(createElement(PositionExitSchedule, {
      owner: position, positionSource, checkedAt: new Date(checkAt).toISOString(),
    }));
  assert.match(render(matched, "POSITION_RISK"), /2026\/12\/18 19:00:00 JST/);
  assert.match(render(matched, "ACCOUNT_DISCREPANCY"), /未確認/);
  assert.doesNotMatch(render(matched, "ACCOUNT_DISCREPANCY"), /<time/);
  assert.doesNotMatch(render(matchPositionOwner(view.owners, { ...liveEth, quantity: 1 }), "POSITION_RISK"), /<time/);

  const pending = Date.parse("2026-12-17T03:00:00Z");
  Object.assign(leg, { status: "PENDING_EXIT", plannedExit: { exitTs: pending } });
  const triggered = await inspect(ledger);
  assert.deepEqual(triggered.owners[0]?.exitSchedule, { at: new Date(pending).toISOString(), basis: "TRIGGERED" });
  assert.match(render(triggered.owners[0], "POSITION_RISK"), /決済条件成立・建玉あり/);

  Object.assign(leg, { status: "OPEN", plannedExit: undefined });
  leg.candidate.route = "UNKNOWN_ROUTE";
  assert.equal((await inspect(ledger)).owners[0]?.exitSchedule, null);
});

test("V4 fill attribution rejects mismatched identity, direction, quantity and order ambiguity", async t => {
  const inspect = await fixtureStore(t);
  const mismatch = [
    { symbol: "BTCUSDT" }, { id: "90071992547409972" }, { orderId: "90071992547410976" },
    { orderId: undefined }, { side: "BUY" as const }, { positionSide: "LONG" as const }, { quantity: 0.0111 },
  ];
  for (const field of mismatch) {
    const data = await inspect(v4Ledger(), [{ ...fill, ...field }]);
    assert.equal(data.events.some(event => event.kind === "ENTRY_FILL"), false, JSON.stringify(field));
  }

  const duplicate = v4Ledger();
  duplicate.state.journal.push({ ...duplicate.state.journal[0] });
  assert.equal((await inspect(duplicate)).events.length, 0);
  const conflictingOrder = v4Ledger();
  conflictingOrder.intents.original.venueOrderId = "90071992547410976";
  assert.equal((await inspect(conflictingOrder)).events.length, 0);
  const differentRelease = { ...v4Ledger(), releaseSha: otherSha };
  assert.equal((await inspect(differentRelease)).events.length, 0);
});

test("another service's PID, stale observations and switching releases leave the V4 slot unknown", async t => {
  const inspect = await fixtureStore(t);
  const variants = [
    observeTick({ ...tick, serviceUnit: "another-runner.service" }),
    observeTick(tick, ["101", "999"]),
    observeTick({ ...tick, mainPid: 999 }),
    observeTick({ ...tick, tickStartedAt: checkAt - V4_HP_TICK_MAX_AGE_MS - 10, tickCompletedAt: checkAt - V4_HP_TICK_MAX_AGE_MS - 1 }),
    observeTick({ ...tick, expectedSha: otherSha, runtimeSha: otherSha }),
    { ...observeTick(), sourceSha: otherSha },
    { ...observeTick(), process: "UNKNOWN" as const },
  ];
  for (const proof of variants) {
    const data = await inspect(v4Ledger(), [fill], proof);
    assert.equal(displayedV4Usage(data), null);
    assert.equal(displayedV4Usage(data, []), null);
  }
});

test("V4 slot follows the verified position and requires unambiguous ownership", async t => {
  const inspect = await fixtureStore(t);
  const open = await inspect();
  assert.equal(displayedV4Usage(open, [{ ...liveEth, quantity: 0.022 }]), null);
  assert.equal(confirmedSlotUsage("V4", 1, [matchPositionOwner([
    open.owners[0], { ...open.owners[0], logic: "Q102" },
  ], liveEth)], "POSITION_RISK"), null);
  assert.equal(confirmedSlotUsage("V4", 1, [open.owners[0]], "ACCOUNT_DISCREPANCY"), null);
  assert.equal(confirmedSlotUsage("V4", 1, [open.owners[0]], "ACCOUNT_SNAPSHOT"), 1);
  assert.equal(confirmedSlotUsage("V4", 0, [], "ACCOUNT_DISCREPANCY"), null);
  assert.equal(confirmedSlotUsage("V4", 0, [], "UNAVAILABLE"), null);

  const settled = v4Ledger();
  settled.state.legs.entry.status = "CLOSED";
  settled.state.legs.entry.qty = 0;
  const closed = await inspect(settled);
  assert.equal(displayedV4Usage(closed, []), 0);
  assert.equal(closed.events.filter(event => event.kind === "ENTRY_FILL").length, 1);
});

test("the V4 fallback preserves the existing latest-ten order and skips an already displayed fill", () => {
  const history: FlowEvent[] = Array.from({ length: 12 }, (_, i) => ({
    id: "existing:" + i, logic: "Q102", symbol: "ETHUSDT", kind: "EXIT_FILL",
    at: new Date(fillAt + (5 - i) * 1_000).toISOString(), pnl: 1, side: "SHORT",
    signalAt: null, reason: null,
  }));
  const newEntry: FlowEvent = {
    ...history[0], id: "ETHUSDT:" + fill.id, logic: "V4", kind: "ENTRY_FILL", at: fill.executedAt, pnl: null,
  };
  const result = mergeRecentOperationEvents(history, [newEntry, newEntry, { ...history[0], logic: "V4" }]).slice(0, 10);
  assert.equal(result.filter(event => event.id === newEntry.id).length, 1);
  assert.equal(result[6].id, newEntry.id);
  assert.deepEqual(result.filter(event => event.id !== newEntry.id), history.slice(0, 9));
});

import {classifyCurrentRunnerDecision as coverage} from "../lib/hp-runner-decision-coverage";
test("temporary waits stay blocked and retain their individual reasons", () => {
  const reason = "V4_RATE_BUDGET_RECONCILIATION_BLOCKED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:1234";
  const row = observeTick({...tick,reason} as typeof tick);
  assert.equal(coverage(row).note,"API枠待ち・照合保留");
  assert.equal(coverage(row).status,"BLOCKED_PRECHECK");
  assert.equal(row.runnerReportsNewOrdersAllowed,false);
  assert.equal(row.permitExpiresAt,null);
  const idle = completeTick({...observation,name:"IDLE"},{...tick,runnerId:"IDLE_PRIORITY_SHORT",status:"locked",outcome:"locked",reason:"IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY"},"IDLE_PRIORITY_SHORT",service,release,["102"],checkAt,90000);
  assert.equal(coverage(idle).note,"口座ロック待ち");
  assert.equal(idle.decision,"BLOCKED");
  const check = (reason:string,extra={})=>observeTick({...tick,reason,...extra} as typeof tick);
  assert.equal(coverage(check("V4_ENTRY_ADMISSION_HOLD:MIN_LIFT_BLOCKED")).note,"注文数量で見送り");
  assert.equal(coverage(check("NO_FRESH_NON_DUPLICATE_CANDIDATE",{status:"observing",outcome:"observing"})).note,"新しい候補なし");
  assert.equal(check(reason,{mainPid:999}).decision,"UNKNOWN");
  assert.equal(check(reason,{tickStartedAt:1,tickCompletedAt:2}).decision,"STALE");
  for(const r of [reason+"x","IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY","STOP_MISSING","API_WAIT"]) {
    assert.equal(check(r).wait,undefined);
    assert.equal(check(r).decision,"BLOCKED");
  }
});
