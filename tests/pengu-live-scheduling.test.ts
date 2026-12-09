import assert from "node:assert/strict";
import { test } from "node:test";

import { PENGU_HOUR_MS, nextPenguDaemonWaitMs } from "../lib/pengu-live-scheduling";

test("PENGU retries a transient account-lock collision instead of waiting for the next hour", () => {
  const waitMs = nextPenguDaemonWaitMs("locked", 12_345, 5_000, 5_000);
  assert.equal(waitMs, 5_000);
  assert.ok(waitMs < PENGU_HOUR_MS);
});

test("PENGU keeps the hour-boundary schedule after a completed tick", () => {
  const now = 12_345;
  assert.equal(nextPenguDaemonWaitMs("no-change", now, 5_000, 5_000), PENGU_HOUR_MS - now + 5_000);
});

test("PENGU uses the bounded cadence only when monitor mode requests it", () => {
  const now = 12_345;
  assert.equal(nextPenguDaemonWaitMs("no-change", now, 5_000, 5_000, undefined, 5_000), 5_000);
  assert.equal(nextPenguDaemonWaitMs("no-change", now, 5_000, 5_000), PENGU_HOUR_MS - now + 5_000);
});


test("PENGU retries a transient global rate-budget saturation within the bounded retry interval", () => {
  const now = 12_345;
  const waitMs = nextPenguDaemonWaitMs(
    "failed",
    now,
    5_000,
    5_000,
    "ASTER_GLOBAL_RATE_BUDGET_SATURATED:5015",
  );
  assert.equal(waitMs, 5_000);
  assert.ok(waitMs < PENGU_HOUR_MS);
});

test("PENGU does not short-retry an unknown failed tick", () => {
  const now = 12_345;
  assert.equal(
    nextPenguDaemonWaitMs("failed", now, 5_000, 5_000, "MANUAL_REVIEW_REQUIRED"),
    PENGU_HOUR_MS - now + 5_000,
  );
});

test("P91 performs a single follow-up after the first closed M5 bar", () => {
  const now = PENGU_HOUR_MS + 8_000;
  const wait = nextPenguDaemonWaitMs("no-change", now, 5_000, 5_000, undefined, 0, { p91FlatNoEntry: true });
  assert.equal(now + wait, PENGU_HOUR_MS + 305_000);
  const after = now + wait;
  assert.equal(after + nextPenguDaemonWaitMs("no-change", after, 5_000, 5_000, undefined, 0, { p91FlatNoEntry: true }), 2 * PENGU_HOUR_MS + 5_000);
});

test("P91 scheduling preserves lock retries, other outcomes and the monitor cadence", () => {
  const now = PENGU_HOUR_MS + 8_000, opts = { p91FlatNoEntry: true };
  assert.equal(nextPenguDaemonWaitMs("locked", now, 5_000, 2_000, undefined, 0, opts), 2_000);
  assert.equal(nextPenguDaemonWaitMs("no-change", now, 5_000, 2_000, undefined, 3_000, opts), 3_000);
  assert.equal(now + nextPenguDaemonWaitMs("held", now, 5_000, 2_000, undefined, 0, opts), 2 * PENGU_HOUR_MS + 5_000);
});
test("P91 catches a pre-confirmation tick that crosses M5 without reviving an expired window", () => {
  const started = PENGU_HOUR_MS + 8_000, completed = PENGU_HOUR_MS + 340_000;
  const checks = { p91FlatNoEntry: true, tickStartedAt: started };
  assert.equal(nextPenguDaemonWaitMs("no-change", completed, 5_000, 5_000, undefined, 0, checks), 1_000);
  const expired = PENGU_HOUR_MS + 900_000;
  assert.equal(expired + nextPenguDaemonWaitMs("no-change", expired, 5_000, 5_000, undefined, 0, checks), 2 * PENGU_HOUR_MS + 5_000);
  const nextHour = 2 * PENGU_HOUR_MS + 8_000;
  assert.equal(nextHour + nextPenguDaemonWaitMs("no-change", nextHour, 5_000, 5_000, undefined, 0, checks), 3 * PENGU_HOUR_MS + 5_000);
});
