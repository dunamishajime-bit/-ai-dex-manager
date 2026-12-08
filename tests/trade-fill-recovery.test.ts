import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import {
  buildRecoveredTradeFillEvent,
  collectHypeRecoveryCandidates,
  collectV4RecoveryCandidates,
} from "../lib/trade-fill-recovery";

// Synthetic versions of the deployed H48 intent/journal and V4 execution
// document schemas. These tests never construct a venue client or mail sender.
const HYPE_SHA = "a8808a1f5b9295ca4bbb00d3fb16c4faefe89084";
const V4_SHA = "c23a63e8e89c9869869c42de1df0a90d9261b23b";
const PLAN = "b".repeat(64);
const OTHER_SHA = "d".repeat(40);
const HOUR = 3_600_000;
const BASELINE = Date.UTC(2026, 11, 8);
const NOW = BASELINE + 60_000;
const FILL_TIME = BASELINE + 10_000;
const CLOCK = { baselineAt: BASELINE, nowMs: NOW };
type Action = "ENTRY" | "EXIT" | "STOP" | "TAKE_PROFIT";
type Candidate = ReturnType<typeof collectV4RecoveryCandidates>["candidates"][number];

function hash(text: string, size: number): string {
  return createHash("sha256").update(text).digest("hex").slice(0, size);
}

function hypeFixture(entryTs = BASELINE - 48 * HOUR) {
  const positionId = `H48|HYPEUSDT|${entryTs}`;
  const entryClientOrderId = "h48e-" + hash(`${HYPE_SHA}|${positionId}|ENTRY`, 30);
  const exitClientOrderId = "h48x-" + hash(`${HYPE_SHA}|${positionId}|EXIT`, 30);
  const stopClientOrderId = "h48s-" + hash(`${HYPE_SHA}|${positionId}|STOP8`, 30);
  const contract = {
    schemaVersion: 1,
    kind: "H48_TIME_ONLY",
    route: "HYPE_REDESIGN_CAUSAL_H48R4_WSIG",
    positionId,
    sourceSha: HYPE_SHA,
    logicalEntryTs: entryTs,
    logicalExitTs: entryTs + 48 * HOUR,
  };
  const stop = {
    schema: "disdex-h48-stop8-intent/v1",
    sourceSha: HYPE_SHA,
    planSha256: PLAN,
    positionId,
    entryClientOrderId,
    stopClientOrderId,
    entryPrice: 100,
    quantity: 2,
    tickSize: 0.01,
    stopPrice: 92,
    stage: "CONFIRMED",
    issuedAt: entryTs + 4_000,
    submittedAt: entryTs + 5_000,
    confirmedAt: entryTs + 6_000,
  };
  const position = {
    contract,
    quantity: 2,
    entryPrice: 100,
    entryClientOrderId,
    observedAt: entryTs + 3_000,
  };
  const journal = {
    schema: "disdex-h48-native-execution-journal/v1",
    sourceSha: HYPE_SHA,
    revision: 3,
    mode: "OPEN",
    research: {
      schema: "disdex-h48-r4-wsig-research-sequence/v1",
      sourceSha: HYPE_SHA,
      lastEvaluatedEntryTs: entryTs,
      nextBaseEligibleTs: entryTs + 48 * HOUR,
    },
    pending: null,
    position,
    reviewReason: null,
  };
  return { contract, stop, journal, entryClientOrderId, exitClientOrderId, stopClientOrderId };
}

function collectHype(stopIntents: unknown[], journal?: unknown) {
  return collectHypeRecoveryCandidates({
    sourceSha: HYPE_SHA, planSha256: PLAN, stopIntents, journal, ...CLOCK,
  });
}

function v4Fixture(action: Action = "STOP", positionSide: "LONG" | "SHORT" = "LONG") {
  const legId = "synthetic-v4-owned-leg";
  const sequence = 0;
  const clientOrderId = "v12-v4-" + hash(JSON.stringify([V4_SHA, legId, action, sequence]), 28);
  const command = {
    legId, action, sequence, symbol: "BTCUSDT", positionSide,
    quantity: 2, price: action === "STOP" ? 92 : 100, signalTs: BASELINE - HOUR,
  };
  const intent = {
    clientOrderId, legId, action, sequence, stage: "ACKNOWLEDGED",
    createdAt: BASELINE - 3_000, updatedAt: BASELINE + 1_000,
    command, venueOrderId: "9001",
  };
  const leg = {
    id: legId,
    candidate: { symbol: "BTCUSDT", effectiveSide: positionSide, route: "SYNTHETIC_V4_ROUTE" },
    qty: 2, entryNotional: 200, requestedQty: 2, reservationUsd: 0,
    entryTs: BASELINE - HOUR, status: "OPEN", exitRemainingQty: 0,
    realizedUsd: 0, feesUsd: 0, fundingUsd: 0,
  };
  const execution = {
    schema: 2, releaseSha: V4_SHA, revision: 4, legacyReleaseShas: [],
    state: {
      initial: { equityUsd: 1_000, foreign: [], holdProtected: false },
      foreign: [], foreignBasisEquityUsd: 1_000, equityUsd: 1_000,
      equityPeakUsd: 1_000, maxDrawdown: 0, prices: { BTCUSDT: 100 },
      legs: { [legId]: leg }, journal: [], cooldown: {},
    },
    intents: { [clientOrderId]: intent },
    protections: {},
  };
  return { execution, intent, leg, clientOrderId };
}

function collectV4(execution: unknown) {
  return collectV4RecoveryCandidates({ sourceSha: V4_SHA, execution, ...CLOCK });
}

function pick(result: { candidates: Candidate[] }, action: Action): Candidate {
  const candidate = result.candidates.find((item) => item.action === action);
  assert.ok(candidate, `expected an owned ${action} candidate`);
  return candidate;
}

function v4Candidate(action: Action = "STOP", side: "LONG" | "SHORT" = "LONG") {
  return pick(collectV4(v4Fixture(action, side).execution), action);
}

function signedOrder(candidate: Candidate, overrides: Record<string, unknown> = {}) {
  const entry = candidate.action === "ENTRY";
  return {
    symbol: candidate.symbol,
    clientOrderId: candidate.clientOrderId,
    orderId: "9001",
    side: candidate.side,
    type: candidate.action === "STOP" ? "STOP_MARKET"
      : candidate.action === "TAKE_PROFIT" ? "TAKE_PROFIT_MARKET" : "MARKET",
    reduceOnly: !entry,
    positionSide: "BOTH",
    status: "FILLED",
    origQty: "2", executedQty: "2", avgPrice: "100", cumQuote: "200",
    stopPrice: candidate.action === "TAKE_PROFIT" ? "100" : "92",
    time: BASELINE - 1_000,
    updateTime: FILL_TIME,
    ...overrides,
  };
}

function assertError(result: ReturnType<typeof buildRecoveredTradeFillEvent>) {
  assert.equal(result.kind, "error");
  if (result.kind === "error") assert.ok(result.reason.length > 0);
}

test("an owned HYPE STOP8 created before activation remains eligible for a new fill", () => {
  const f = hypeFixture();
  const candidates = collectHype([f.stop], f.journal);
  const candidate = pick(candidates, "STOP");
  assert.equal(candidate.strategyId, "HYPE_LONG");
  assert.equal(candidate.clientOrderId, f.stopClientOrderId);
  const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate), CLOCK);
  assert.equal(result.kind, "event");
  if (result.kind === "event") {
    assert.equal(result.event.strategyId, "HYPE_LONG");
    assert.equal(result.event.eventType, "EXIT_FILL");
    assert.equal(result.event.side, "SELL");
    assert.equal(result.event.reduceOnly, true);
  }
});

test("HYPE submitted ENTRY and EXIT journals identify their own deterministic client IDs", () => {
  for (const action of ["ENTRY", "EXIT"] as const) {
    const f = hypeFixture(action === "ENTRY" ? BASELINE : BASELINE - 48 * HOUR);
    const cid = action === "ENTRY" ? f.entryClientOrderId : f.exitClientOrderId;
    const journal = {
      ...f.journal, mode: action === "ENTRY" ? "ENTRY_PENDING" : "EXIT_PENDING",
      position: action === "ENTRY" ? null : f.journal.position,
      pending: {
        phase: action, stage: "SUBMITTED", clientOrderId: cid, contract: f.contract,
        quantity: 2, referencePrice: 100, certificateSha256: "c".repeat(64),
        authorizationExpiresAt: BASELINE + 90_000,
        preparedAt: BASELINE + 1_000, submittedAt: BASELINE + 2_000,
      },
    };
    const candidate = pick(collectHype([], journal), action);
    assert.equal(candidate.clientOrderId, cid);
    assert.equal(candidate.notBeforeClock, "LOCAL");
    const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate), CLOCK);
    assert.equal(result.kind, "event");
    if (result.kind === "event") assert.equal(result.event.eventType, action === "ENTRY" ? "ENTRY_FILL" : "EXIT_FILL");
    assert.equal(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
      time: journal.pending.submittedAt - 100, updateTime: journal.pending.submittedAt - 50,
    }), CLOCK).kind, "event", "venue time can lag the local submission clock");

    journal.pending.preparedAt = BASELINE + 10;
    journal.pending.submittedAt = BASELINE + 20;
    const nearBoundary = pick(collectHype([], journal), action);
    assertError(buildRecoveredTradeFillEvent(nearBoundary, signedOrder(nearBoundary, {
      time: BASELINE - 100, updateTime: BASELINE - 1,
    }), { ...CLOCK, baselineAt: BASELINE - 10_000 }));
  }
});

test("HYPE rejects a source, plan or deterministic STOP8 client-ID mismatch", () => {
  const f = hypeFixture();
  for (const patch of [
    { sourceSha: OTHER_SHA }, { planSha256: "e".repeat(64) },
    { stopClientOrderId: "h48s-" + "f".repeat(30) },
  ]) {
    const result = collectHype([{ ...f.stop, ...patch }]);
    assert.equal(result.candidates.length, 0);
    assert.ok(result.issues.length > 0);
  }
});

test("a settled partial HYPE entry retains executed size without inventing its original requested size", () => {
  const f = hypeFixture(BASELINE);
  for (const ownership of [collectHype([f.stop], f.journal), collectHype([], f.journal)]) {
    const candidate = pick(ownership, "ENTRY");
    assert.equal(candidate.confirmedEntryQuantity, 2);
    for (const status of ["CANCELED", "EXPIRED"]) {
      const result = buildRecoveredTradeFillEvent(candidate,
        signedOrder(candidate, { status, origQty: "3", executedQty: "2" }), CLOCK);
      assert.equal(result.kind, "event");
      if (result.kind === "event") {
        assert.equal(result.event.status, status);
        assert.equal(result.event.executedQuantity, 2);
      }
    }
    assertError(buildRecoveredTradeFillEvent(candidate,
      signedOrder(candidate, { status: "CANCELED", origQty: "3", executedQty: "1", cumQuote: "100" }), CLOCK));
  }
});

test("HYPE deduplicates identical ownership evidence and rejects contradictory quantities", () => {
  const f = hypeFixture();
  const repeated = collectHype([f.stop, structuredClone(f.stop)]);
  assert.equal(new Set(repeated.candidates.map((item) => item.clientOrderId)).size, repeated.candidates.length);
  assert.ok(repeated.candidates.some((item) => item.clientOrderId === f.stopClientOrderId));
  const conflict = collectHype([f.stop, { ...f.stop, quantity: 3 }]);
  assert.ok(conflict.issues.length > 0);
  assert.equal(conflict.candidates.some((item) => item.clientOrderId === f.stopClientOrderId), false);
});

test("V4 maps all owned actions and both position directions to the correct fill class", () => {
  for (const side of ["LONG", "SHORT"] as const) {
    for (const action of ["ENTRY", "EXIT", "STOP", "TAKE_PROFIT"] as const) {
      const candidate = v4Candidate(action, side);
      const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate), CLOCK);
      assert.equal(result.kind, "event", `${side}/${action}`);
      if (result.kind !== "event") continue;
      const expectedSide = action === "ENTRY" ? (side === "LONG" ? "BUY" : "SELL") : (side === "LONG" ? "SELL" : "BUY");
      assert.equal(result.event.strategyId, "V12_V4");
      assert.equal(result.event.eventType, action === "ENTRY" ? "ENTRY_FILL" : "EXIT_FILL");
      assert.equal(result.event.side, expectedSide);
      assert.equal(result.event.reduceOnly, action !== "ENTRY");
      assert.equal(result.event.orderId, "9001");
      assert.equal(result.event.executedAt, new Date(FILL_TIME).toISOString());
    }
  }
});

test("V4 retains closed-leg TERMINAL intents but does not treat terminality as a fill", () => {
  const f = v4Fixture("EXIT");
  f.intent.stage = "TERMINAL";
  f.leg.status = "CLOSED";
  f.leg.qty = 0;
  f.leg.entryNotional = 0;
  const candidate = pick(collectV4(f.execution), "EXIT");
  const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    status: "CANCELED", executedQty: "0", avgPrice: "0", cumQuote: "0",
  }), CLOCK);
  assert.equal(result.kind, "skip");
});

test("PREPARED V4 intents are not eligible signed-order recovery candidates", () => {
  const f = v4Fixture("ENTRY");
  f.intent.stage = "PREPARED";
  const result = collectV4(f.execution);
  assert.equal(result.candidates.length, 0);
});

test("only validated TERMINAL V4 intents older than activation are excluded", () => {
  const historical = v4Fixture();
  historical.intent.stage = "TERMINAL";
  historical.intent.updatedAt = BASELINE - 1;
  const skipped = collectV4(historical.execution);
  assert.deepEqual(skipped.candidates, []);
  assert.deepEqual(skipped.issues, []);

  historical.intent.updatedAt = BASELINE;
  assert.equal(collectV4(historical.execution).candidates.length, 1);

  historical.intent.stage = "ACKNOWLEDGED";
  historical.intent.updatedAt = BASELINE - 1;
  assert.equal(collectV4(historical.execution).candidates.length, 1);

  historical.intent.stage = "TERMINAL";
  historical.intent.command.symbol = "ETHUSDT";
  const invalid = collectV4(historical.execution);
  assert.equal(invalid.candidates.length, 0);
  assert.ok(invalid.issues.length > 0, "age filtering must not bypass ownership validation");
});

test("V4 ownership update time survives candidate construction for terminal checkpoint invalidation", () => {
  const f = v4Fixture();
  f.intent.stage = "TERMINAL";
  const before = pick(collectV4(f.execution), "STOP");
  assert.equal(before.ownerUpdatedAt, f.intent.updatedAt);
  f.intent.updatedAt += 1_000;
  const after = pick(collectV4(f.execution), "STOP");
  assert.equal(after.clientOrderId, before.clientOrderId);
  assert.equal(after.ownerUpdatedAt, f.intent.updatedAt);
  assert.notDeepEqual(after, before);
});

test("venue-rounded average prices do not erase an otherwise exact signed fill", () => {
  const candidate = v4Candidate();
  const result = buildRecoveredTradeFillEvent(candidate,
    signedOrder(candidate, { avgPrice: "100.12", cumQuote: "200.25" }), CLOCK);
  assert.equal(result.kind, "event");
  if (result.kind === "event") {
    assert.equal(result.event.averagePrice, 100.12, "preserve venue facts for existing dedupe keys");
    assert.equal(result.event.quoteQuantity, 200.25);
  }
  assertError(buildRecoveredTradeFillEvent(candidate,
    signedOrder(candidate, { avgPrice: "100.12", cumQuote: "205.00" }), CLOCK));
  assertError(buildRecoveredTradeFillEvent(candidate,
    signedOrder(candidate, { avgPrice: "100.12000000", cumQuote: "200.25" }), CLOCK));
});

test("a canceled or expired order cannot claim the entire requested quantity as a partial fill", () => {
  const candidate = v4Candidate();
  for (const status of ["CANCELED", "EXPIRED"]) {
    assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { status }), CLOCK));
  }
});

test("V4 rejects release, deterministic ID and owner symbol or direction conflicts", () => {
  for (const mutate of [
    (f: ReturnType<typeof v4Fixture>) => { f.execution.releaseSha = OTHER_SHA; },
    (f: ReturnType<typeof v4Fixture>) => { f.intent.clientOrderId = "v12-v4-" + "f".repeat(28); },
    (f: ReturnType<typeof v4Fixture>) => { f.intent.command.symbol = "ETHUSDT"; },
    (f: ReturnType<typeof v4Fixture>) => { f.leg.candidate.effectiveSide = "SHORT"; },
  ]) {
    const f = v4Fixture();
    mutate(f);
    const result = collectV4(f.execution);
    assert.equal(result.candidates.length, 0);
    assert.ok(result.issues.length > 0);
  }
});

test("signed order identity, side, reduceOnly and known venue order ID must match ownership", () => {
  const candidate = v4Candidate("EXIT");
  for (const patch of [
    { symbol: "ETHUSDT" }, { clientOrderId: "unowned-client-id" },
    { side: "BUY" }, { reduceOnly: false }, { orderId: "9002" },
    { type: "LIMIT" }, { type: undefined },
  ]) assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, patch), CLOCK));
});

test("HYPE STOP8 requires its exact protective order type and trigger", () => {
  const f = hypeFixture();
  const candidate = pick(collectHype([f.stop]), "STOP");
  for (const patch of [{ type: "MARKET" }, { stopPrice: "91" }]) {
    assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, patch), CLOCK));
  }
});

test("V4 STOP and TAKE_PROFIT require the owned trigger price and protective order type", () => {
  for (const action of ["STOP", "TAKE_PROFIT"] as const) {
    const candidate = v4Candidate(action);
    for (const patch of [{ type: "MARKET" }, { stopPrice: "91" }]) {
      assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, patch), CLOCK));
    }
  }
});

test("venue-normalized quantity can be smaller than the owned maximum", () => {
  const candidate = v4Candidate("ENTRY");
  const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    origQty: "1.5", executedQty: "1.5", cumQuote: "150",
  }), CLOCK);
  assert.equal(result.kind, "event");
  if (result.kind === "event") assert.equal(result.event.executedQuantity, 1.5);
});

test("quantity overflow and malformed numeric fill facts cannot produce notifications", () => {
  const candidate = v4Candidate("EXIT");
  for (const patch of [
    { origQty: "2.1", executedQty: "2.1", cumQuote: "210" },
    { executedQty: "2.1", cumQuote: "210" },
    { origQty: "0" }, { executedQty: "-1" },
    { executedQty: "NaN" }, { avgPrice: "NaN" }, { avgPrice: "0" },
  ]) assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, patch), CLOCK));
});

test("historical fills are skipped, the baseline boundary is included, and future clocks fail", () => {
  const candidate = v4Candidate("EXIT");
  assert.equal(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { updateTime: BASELINE - 1 }), CLOCK).kind, "skip");
  assert.equal(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { updateTime: BASELINE }), CLOCK).kind, "event");
  assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { updateTime: NOW + 1 }), CLOCK));
  assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { updateTime: 0 }), CLOCK));
});

test("V4 local creation bounds allow at most two seconds of venue clock skew", () => {
  const f = v4Fixture("EXIT");
  f.intent.createdAt = BASELINE + 3_000;
  f.intent.updatedAt = BASELINE + 4_000;
  const candidate = pick(collectV4(f.execution), "EXIT");
  assert.equal(candidate.notBeforeClock, "LOCAL");
  for (const lag of [50, 2_000]) {
    const updateTime = f.intent.createdAt - lag;
    assert.equal(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
      time: BASELINE, updateTime,
    }), CLOCK).kind, "event");
  }
  assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    time: BASELINE, updateTime: f.intent.createdAt - 2_001,
  }), CLOCK));
});

test("HYPE STOP local time permits small skew while derived logical bounds remain exact", () => {
  const recent = hypeFixture(BASELINE);
  const stop = pick(collectHype([recent.stop]), "STOP");
  assert.equal(stop.notBeforeClock, "LOCAL");
  assert.equal(buildRecoveredTradeFillEvent(stop, signedOrder(stop, {
    time: recent.stop.submittedAt - 100, updateTime: recent.stop.submittedAt - 50,
  }), CLOCK).kind, "event");

  for (const [fixture, action] of [[recent, "ENTRY"], [hypeFixture(), "EXIT"]] as const) {
    const candidate = pick(collectHype([fixture.stop], fixture.journal), action);
    assert.equal(candidate.notBeforeClock, "POLICY");
    assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
      time: BASELINE - 100, updateTime: BASELINE - 1,
    }), { ...CLOCK, baselineAt: BASELINE - 10_000 }));
  }
});

test("local clock allowance never shifts the requested notification baseline", () => {
  const f = v4Fixture("ENTRY");
  f.intent.createdAt = BASELINE + 1_000;
  const candidate = pick(collectV4(f.execution), "ENTRY");
  const before = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    time: BASELINE - 1_000, updateTime: BASELINE - 1,
  }), CLOCK);
  assert.deepEqual(before, { kind: "skip", reason: "BEFORE_BASELINE", terminal: true });
  assert.equal(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    time: BASELINE - 1_000, updateTime: BASELINE,
  }), CLOCK).kind, "event");
});

test("venue creation time allows only bounded ordering skew and never a future timestamp", () => {
  const candidate = v4Candidate("EXIT");
  for (const time of [FILL_TIME + 23, FILL_TIME + 2_000]) {
    const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { time }), CLOCK);
    assert.equal(result.kind, "event");
    if (result.kind === "event") assert.equal(result.event.executedAt, new Date(FILL_TIME).toISOString());
  }
  for (const time of [FILL_TIME + 2_001, NOW + 1]) {
    assertError(buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, { time }), CLOCK));
  }
  assertError(buildRecoveredTradeFillEvent(candidate,
    signedOrder(candidate, { updateTime: NOW, time: NOW + 1 }), CLOCK));
});

test("actual venue timestamps 23 ms out of order preserve a confirmed historical fill", () => {
  // Actual observed fill facts; the deterministic owner identity is synthetic.
  const f = v4Fixture("ENTRY");
  f.intent.createdAt = 1_794_729_824_471;
  f.intent.updatedAt = 1_794_729_886_480;
  f.intent.command.signalTs = Math.floor(f.intent.createdAt / HOUR) * HOUR;
  f.leg.entryTs = f.intent.command.signalTs;
  f.intent.command.quantity = 0.855;
  f.intent.command.price = 44.68;
  const historicalClock = { ...CLOCK, baselineAt: 1 };
  const candidate = pick(collectV4RecoveryCandidates({ sourceSha: V4_SHA,
    execution: f.execution, ...historicalClock }), "ENTRY");
  const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    origQty: "0.855", executedQty: "0.855", avgPrice: "44.68", cumQuote: "38.2014",
    time: 1_794_729_860_673, updateTime: 1_794_729_860_650,
  }), historicalClock);
  assert.equal(result.kind, "event");
  if (result.kind === "event") {
    assert.equal(result.event.executedAt, new Date(1_794_729_860_650).toISOString());
    assert.equal(result.event.executedQuantity, 0.855);
    assert.equal(result.event.averagePrice, 44.68);
    assert.equal(result.event.quoteQuantity, 38.2014);
  }
});

test("venue time ordering allowance never moves a fill across the baseline", () => {
  const candidate = v4Candidate("EXIT");
  const before = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    updateTime: BASELINE - 1, time: BASELINE + 22,
  }), CLOCK);
  assert.deepEqual(before, { kind: "skip", reason: "BEFORE_BASELINE", terminal: true });
  const boundary = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    updateTime: BASELINE, time: BASELINE + 23,
  }), CLOCK);
  assert.equal(boundary.kind, "event");
  if (boundary.kind === "event") assert.equal(boundary.event.executedAt, new Date(BASELINE).toISOString());
});

test("partial then completed fills preserve their cumulative facts without inventing a new order", () => {
  const candidate = v4Candidate("EXIT");
  const first = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
    status: "PARTIALLY_FILLED", executedQty: "0.5", cumQuote: "50",
  }), CLOCK);
  const complete = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate), CLOCK);
  assert.equal(first.kind, "event");
  assert.equal(complete.kind, "event");
  if (first.kind === "event" && complete.kind === "event") {
    assert.equal(first.event.status, "PARTIALLY_FILLED");
    assert.equal(first.event.executedQuantity, 0.5);
    assert.equal(complete.event.status, "FILLED");
    assert.equal(complete.event.executedQuantity, 2);
    assert.equal(first.event.clientOrderId, complete.event.clientOrderId);
    assert.equal(first.event.orderId, complete.event.orderId);
  }
});

test("canceled or expired orders with positive executions retain their raw status in notifications", () => {
  const candidate = v4Candidate("EXIT");
  for (const status of ["CANCELED", "EXPIRED"]) {
    const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
      status, executedQty: "0.5", cumQuote: "50",
    }), CLOCK);
    assert.equal(result.kind, "event");
    if (result.kind === "event") {
      assert.equal(result.event.status, status);
      assert.equal(result.event.metadata?.rawOrderStatus, status);
      assert.equal(result.event.executedQuantity, 0.5);
      assert.equal(result.event.eventType, "EXIT_FILL");
      assert.equal(result.event.reduceOnly, true);
    }
  }
});

test("NEW, zero-fill terminal and rejected orders never become fill events", () => {
  const candidate = v4Candidate("EXIT");
  for (const status of ["NEW", "CANCELED", "EXPIRED", "REJECTED"]) {
    const result = buildRecoveredTradeFillEvent(candidate, signedOrder(candidate, {
      status, executedQty: "0", avgPrice: "0", cumQuote: "0",
    }), CLOCK);
    assert.equal(result.kind, "skip");
  }
});

test("re-reading one signed fill produces identical notification facts", () => {
  const candidate = v4Candidate("STOP");
  const order = signedOrder(candidate);
  const before = structuredClone({ candidate, order });
  const first = buildRecoveredTradeFillEvent(candidate, order, CLOCK);
  const repeated = buildRecoveredTradeFillEvent(candidate, order, { ...CLOCK, nowMs: NOW + 30_000 });
  assert.deepEqual(repeated, first);
  assert.deepEqual({ candidate, order }, before);
});
