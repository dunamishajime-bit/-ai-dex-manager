import test from "node:test";
import assert from "node:assert/strict";
import { buildIdleRuntimeDisplay, currentIdleSnapshot } from "../lib/server/idle-runtime-display";
import { validateNativeDisplayEvidence } from "../lib/server/pinned-native-runtime-display";
import type { RunnerPin } from "../lib/server/runner-pin-manifest";

const id = "IDLE_PRIORITY_SHORT";
const sha = "a".repeat(40);
const oldSha = "b".repeat(40);
const now = 1_800_000_000_000;
const pin: RunnerPin = {
  sha, serviceUnit: "disdex-idle-priority-short@" + sha + ".service",
  releaseRoot: "/home/deploy/disdex-trading/releases/" + sha,
  evidenceMode: "legacy", statePath: "", healthPath: "", tickPath: "",
};
const state = { schema: "disdex-idle-priority-state/v2", runtimeSha: sha, updatedAt: now - 301_000 };
const tick = {
  schema: "disdex-runner-tick/v1", runnerId: id, runtimeSha: sha, expectedSha: sha,
  serviceUnit: pin.serviceUnit, workingDirectory: pin.releaseRoot, mainPid: 101,
  tickStartedAt: now - 303_000, tickCompletedAt: now - 300_500, status: "no-change",
  outcome: "no-change", reason: "IDLE_GENERIC_CANDIDATE_NOT_SELECTED_ROUTE", newOrdersAllowed: false,
};
const oldHeartbeat = {
  schema: "disdex-runner-heartbeat/v1", runtimeSha: oldSha, expectedSha: oldSha,
  heartbeatAt: now - 1_000, mainPid: 0, mode: "MONITOR_ONLY", safetyState: "BLOCKED",
};
const details = { schema: "disdex-idle-priority-decision-details/v1", runtimeSha: sha,
  updatedAt: now - 302_000, decisionTs: now - 600_000, symbols: [], residual: [] };

function observe(override = {}) {
  return validateNativeDisplayEvidence(id, pin, 100, { ...tick, ...override }, state, oldHeartbeat, now, [100, 101]);
}

test("current IDLE process and native result drive HP despite a fresh legacy blocked supervisor", () => {
  const observation = observe();
  const result = buildIdleRuntimeDisplay(observation);
  assert.equal(result.status, "RUNNING");
  assert.equal(result.heartbeat?.runtimeSha, sha);
  assert.equal(result.heartbeat?.mainPid, 100);
  assert.equal(result.heartbeat?.heartbeatAt, tick.tickCompletedAt);
  assert.equal(result.heartbeat?.newOrdersAllowed, false);
  assert.equal(currentIdleSnapshot(details, result.releaseSha, details.schema, now), details);
});

test("actual IDLE account-lock deferral remains visible without implying that the process stopped", () => {
  const result = buildIdleRuntimeDisplay(observe({
    status: "locked", outcome: "locked", reason: "IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY",
  }));
  assert.equal(result.status, "BLOCKED");
  assert.equal(result.heartbeat?.processActive, true);
  assert.equal(result.heartbeat?.decisionReason, "IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY");
  assert.equal(result.heartbeat?.newOrdersAllowed, false);
});

test("a stopped, stale or unverified IDLE never claims a current decision or order authority", () => {
  for (const state of ["STOPPED", "STALE", undefined]) {
    const current = observe();
    const result = buildIdleRuntimeDisplay({
      ...current, matchesCurrent: false, processActive: state === "STALE", safetyState: state, updatedAt: undefined,
    });
    assert.equal(result.status, state ?? "UNKNOWN");
    assert.equal(result.heartbeat?.heartbeatAt, undefined);
    assert.equal(result.heartbeat?.newOrdersAllowed, false);
  }
  assert.equal(buildIdleRuntimeDisplay(null).status, "UNKNOWN");
  assert.throws(() => observe({ tickStartedAt: now - 610_000, tickCompletedAt: now - 600_001 }), /TICK_TIME_INVALID/);
  assert.throws(() => observe({ runtimeSha: oldSha }), /SHA_MISMATCH/);
});

test("old, invalid or ambiguous decision snapshots are never returned as current", () => {
  for (const snapshot of [
    { ...details, runtimeSha: oldSha }, { ...details, schema: "other" },
    { ...details, updatedAt: now - 600_001 }, { ...details, updatedAt: now + 10_001 },
    { ...details, updatedAt: String(now) },
  ]) assert.equal(currentIdleSnapshot(snapshot, sha, details.schema, now), null);
  assert.equal(currentIdleSnapshot(details, undefined, details.schema, now), null);
});
