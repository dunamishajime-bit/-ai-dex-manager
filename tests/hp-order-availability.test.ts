import assert from "node:assert/strict";
import { test } from "node:test";
import { v4ProcessStatus, orderAvailabilityLabel, summarizeOrderAvailability, type RunnerOrderObservation } from "../lib/hp-order-availability";

const now = 1_900_000_000_000;
const permitted: RunnerOrderObservation = {
  name: "Q102", process: "RUNNING", sourceSha: "a".repeat(40),
  permitExpiresAt: now + 60_000, tickAt: now - 10_000,
  decision: "NO_SIGNAL", runnerReportsNewOrdersAllowed: true,
};

test("V4 unavailable observations do not prove a stopped process", () => {
  const v4 = { ...permitted, name: "V4" as const, permitExpiresAt: null };
  assert.equal(v4ProcessStatus(), "UNCONFIRMED");
  assert.equal(v4ProcessStatus(permitted), "UNCONFIRMED");
  assert.equal(v4ProcessStatus({...v4, process:"UNKNOWN"}), "UNCONFIRMED");
  assert.equal(v4ProcessStatus({...v4, sourceSha:null}), "UNCONFIRMED");
  assert.equal(v4ProcessStatus({...v4, process:"STOPPED"}), "STOPPED");
  for (const decision of ["NO_SIGNAL","UNKNOWN","STALE","BLOCKED"] as const) {
    const row = {...v4, decision};
    assert.equal(v4ProcessStatus(row), "RUNNING");
    assert.doesNotMatch(orderAvailabilityLabel(summarizeOrderAvailability([row], true),now), /1\/7/);
  }
});

test("a valid scoped permit is displayed under global hold", () => {
  const summary = summarizeOrderAvailability([permitted], true);
  assert.equal(orderAvailabilityLabel(summary, now), "個別許可 1/7");
  assert.equal(orderAvailabilityLabel(summary, now + 60_000), "共有保護中・個別未確認");
});

test("a verified process without proof of a permit never shows orders allowed", () => {
  const summary = summarizeOrderAvailability([{...permitted, permitExpiresAt: null}], true);
  assert.equal(orderAvailabilityLabel(summary, now), "共有保護中・個別未確認");
  assert.equal(orderAvailabilityLabel(summarizeOrderAvailability([], null), now), "未確認");
});

test("market closure and no-signal are distinct from a revoked order permit", () => {
  const summary = summarizeOrderAvailability([
    permitted,
    {...permitted, name: "V52", decision: "MARKET_CLOSED", runnerReportsNewOrdersAllowed: false},
  ], true);
  assert.equal(orderAvailabilityLabel(summary, now), "個別許可 2/7");
  assert.equal(summary.runners[1].decision, "MARKET_CLOSED");
  assert.equal(summary.runners[1].runnerReportsNewOrdersAllowed, false);
});

test("an absent, unknown or stopped process cannot contribute to the scoped label", () => {
  for (const process of ["STOPPED", "UNKNOWN"] as const) {
    const summary = summarizeOrderAvailability([{...permitted, process}], true);
    assert.equal(orderAvailabilityLabel(summary, now), "共有保護中・個別未確認");
  }
});

import { installedOrigin, matchesHpOperation } from "../lib/server/hp-runner-order-observation";
import { runnerDecisionLabel } from "../lib/hp-order-availability";

test("display accepts sealed H48 only with matching launch, source, policy and protection", () => {
  const sha = "b".repeat(40), origin = "c".repeat(64);
  const operation = "SEALED_HYPE_STRATEGY_SWITCH", policy = "H48_R4_RESIDENT_STOP8";
  const permit = { operation, policy };
  const plan = { schema: "disdex-h48-stop8-certificate-plan/v3", sourceSha: sha, originPlan: origin,
    operation, scope: "HYPE_TREND_LONG", policy, residentStopRequired: true, stopReduceOnly: true,
    stopTriggerPct: 8, stopOrderType: "STOP_MARKET", separateOrderPermitRequired: true };
  assert.ok(matchesHpOperation(permit, permit, plan, sha, origin));
  for (const key of Object.keys(plan)) {
    assert.equal(matchesHpOperation(permit, permit, {...plan, [key]: null}, sha, origin), false, key);
  }
  assert.equal(matchesHpOperation(permit, {...permit, operation: "other"}, plan, sha, origin), false);
  assert.equal(matchesHpOperation(permit, permit, plan, sha, "a".repeat(64)), false);
  const legacy = { operation: "HYPE_STABLE4_H48_STOP8_LIVE" };
  assert.ok(matchesHpOperation(legacy, legacy, {}, sha));
  const cmd = "export DISDEX_FKP_ORIGIN_PLAN_SHA256=" + origin + " next";
  assert.equal(installedOrigin(cmd, "no"), origin);
  assert.equal(installedOrigin(cmd, "yes"), undefined);
  assert.equal(installedOrigin(cmd + cmd, "no"), undefined);
});

test("a permit is distinct from a rejected entry or missing observation", () => {
  const row = {...permitted, decision: "BLOCKED" as const, decisionReason: "V4_ENTRY_FKP_SOURCE_OR_SIZE_UNAVAILABLE"};
  assert.match(runnerDecisionLabel(row), /数量/);
  assert.equal(orderAvailabilityLabel(summarizeOrderAvailability([row], true), now), "個別許可 1/7");
  for (const decision of ["UNKNOWN","STALE"] as const) {
    assert.equal(orderAvailabilityLabel(summarizeOrderAvailability([{...row,decision}], true), now), "共有保護中・個別未確認");
  }
});
