import assert from "node:assert/strict";
import { test } from "node:test";
import { orderAvailabilityLabel, summarizeOrderAvailability, type RunnerOrderObservation } from "../lib/hp-order-availability";

const now = 1_900_000_000_000;
const permitted: RunnerOrderObservation = {
  name: "Q102", process: "RUNNING", sourceSha: "a".repeat(40),
  permitExpiresAt: now + 60_000, tickAt: now - 10_000,
  decision: "NO_SIGNAL", runnerReportsNewOrdersAllowed: true,
};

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
