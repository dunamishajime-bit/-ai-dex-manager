import assert from "node:assert/strict";
import { test } from "node:test";
import { summarizeRunnerProcesses, type RunnerOrderObservation } from "../lib/hp-order-availability";
import { buildV12V4HpPresentation } from "../lib/v12-v4-hp-ui";

const now = 1_900_000_000_000;
const observation: RunnerOrderObservation = {
  name: "V4", process: "RUNNING", sourceSha: "a".repeat(40),
  permitExpiresAt: now + 60_000, tickAt: now - 10_000,
  decision: "NO_SIGNAL", runnerReportsNewOrdersAllowed: false,
};

test("the aggregate includes the seven actual RUNNING states", () => {
  assert.deepEqual(summarizeRunnerProcesses(Array(7).fill("RUNNING")), {
    count: 7, allRunning: true, label: "7/7 Runner稼働確認",
  });
  assert.deepEqual(summarizeRunnerProcesses(["RUNNING", "LIVE", "MONITOR_ONLY", "UNCONFIRMED"]), {
    count: 3, allRunning: false, label: "3/4 Runner稼働確認",
  });
  assert.equal(summarizeRunnerProcesses(["STOPPED", "STALE", "UNAVAILABLE"]).label, "稼働未確認");
});

test("the V4 presentation displays verified runtime and individual permit independently", () => {
  const view = buildV12V4HpPresentation(null, { observation, now });
  assert.equal(view.runtimeLabel, "稼働確認 / 個別許可確認");
  assert.equal(view.isLiveVerified, false);
  assert.match(view.actualSummary, /aaaaaaaaaaaa/);
  const expired = buildV12V4HpPresentation(null, { observation, now: now + 120_000 });
  assert.equal(expired.runtimeLabel, "稼働確認 / 個別許可未確認");
});

test("another Runner, invalid SHA or unknown process cannot provide V4 evidence", () => {
  for (const row of [
    { ...observation, name: "HYPE" as const },
    { ...observation, process: "UNKNOWN" as const },
    { ...observation, sourceSha: "invalid" },
  ]) assert.equal(buildV12V4HpPresentation(null, { observation: row, now }).runtimeStatus, "UNAVAILABLE");
});
