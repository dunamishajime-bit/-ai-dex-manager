import test from "node:test";
import assert from "node:assert/strict";
import { nativeDisplayPaths, validateNativeDisplayEvidence } from "../lib/server/pinned-native-runtime-display";
import { RUNNER_PIN_PREFIX, type RunnerPin, type RunnerPinId } from "../lib/server/runner-pin-manifest";

type Obj = Record<string, unknown>;
const sha = "a".repeat(40), now = 1_800_000_000_000, pid = 100, child = 101;
function pin(id: RunnerPinId): RunnerPin {
  return { sha, releaseRoot: "/home/deploy/disdex-trading/releases/" + sha,
    serviceUnit: RUNNER_PIN_PREFIX[id] + "@" + sha + ".service",
    evidenceMode: "legacy", statePath: "", healthPath: "", tickPath: "" };
}
function tick(id: RunnerPinId, patch: Obj = {}): Obj {
  const p = pin(id);
  return { schema: "disdex-runner-tick/v1", runnerId: id, runtimeSha: sha, expectedSha: sha,
    serviceUnit: p.serviceUnit, workingDirectory: p.releaseRoot, mainPid: child,
    tickStartedAt: now - 3_000, tickCompletedAt: now - 2_000,
    status: id === "FET_BRK48_RESIDUAL" ? "no-signal" : "no-change",
    outcome: id === "FET_BRK48_RESIDUAL" ? "no-signal" : "no-change",
    newOrdersAllowed: true, ordersSent: 0, cancelsSent: 0, positionChangesSent: 0, ...patch };
}
function heartbeat(id: RunnerPinId, patch: Obj = {}): Obj {
  return { ...tick(id), schema: "disdex-runner-heartbeat/v1", mainPid: pid,
    heartbeatAt: now - 1_000, mode: "MONITOR_ONLY", liveEnabled: false,
    safetyState: "BLOCKED", ...patch };
}
function state(id: RunnerPinId, patch: Obj = {}): Obj {
  const identity: Partial<Record<RunnerPinId, Obj>> = {
    PENGU_V8: { version: 2, strategyId: "PENGU_DUAL_LS_V2_FINAL", mode: "LIVE", runtimeCommitSha: sha },
    QUALITY102_CAUSAL_V1: { version: 1, strategyId: "QUALITY102_CAUSAL_V1", mode: "LIVE", runtimeCommitSha: sha },
    FET_BRK48_RESIDUAL: { schema: "fet-brk48-residual-state/v1", strategyId: "FET_BRK48_RESIDUAL", runtimeCommitSha: sha },
    IDLE_PRIORITY_SHORT: { schema: "disdex-idle-priority-state/v2", runtimeSha: sha, manualReview: null },
    V52: { schemaVersion: 3, strategyId: "DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96", runtimeCommitSha: sha },
  };
  return { ...identity[id], updatedAt: now - 2_000, ...patch };
}
function check(id: RunnerPinId, t = tick(id), s: Obj | undefined = state(id), h: Obj | undefined = heartbeat(id), members = [pid, child]) {
  return validateNativeDisplayEvidence(id, pin(id), pid, t, s, h, now, members);
}

test("native output paths ignore leftover monitor paths and preserve V4/HYPE adapters", () => {
  assert.equal(nativeDisplayPaths("V52")?.tick, "/var/lib/disdex/runner-health/ticks/v52.json");
  assert.equal(nativeDisplayPaths("FET_BRK48_RESIDUAL")?.state, "/var/lib/disdex/fet-brk48-residual/state.json");
  assert.equal(nativeDisplayPaths("V12_V4"), undefined);
  assert.equal(nativeDisplayPaths("HYPE_TREND_LONG"), undefined);
});

test("FET native evidence reports observed LIVE without inventing a state mode", () => {
  const result = check("FET_BRK48_RESIDUAL");
  assert.equal(result.mode, "LIVE");
  assert.equal(result.liveEnabled, true);
  assert.equal(result.monitorOnly, false);
  assert.equal(result.mainPid, pid);
  assert.equal(result.updatedAt, now - 2_000);
  assert.equal("mode" in state("FET_BRK48_RESIDUAL"), false);
  const entered = tick("FET_BRK48_RESIDUAL", { status: "entered", outcome: "entered", ordersSent: 1 });
  assert.equal(check("FET_BRK48_RESIDUAL", entered).liveEnabled, true);
});

test("H1 decisions need separate fresh liveness and ignore supervisor legacy mode", () => {
  for (const id of ["PENGU_V8", "QUALITY102_CAUSAL_V1"] as const) {
    const at = now - 27 * 60_000;
    const t = tick(id, { tickStartedAt: at - 1_000, tickCompletedAt: at });
    const s = state(id, { updatedAt: at });
    const result = check(id, t, s);
    assert.equal(result.liveEnabled, true);
    assert.equal(result.updatedAt, now - 1_000);
    assert.notEqual(result.updatedAt, at);
    assert.throws(() => validateNativeDisplayEvidence(id, pin(id), pid, t, s, undefined, now, [pid, child]), /LIVENESS_UNAVAILABLE/);
    assert.throws(() => check(id, t, s, heartbeat(id, { heartbeatAt: now - 300_001 })), /LIVENESS_TIME_INVALID/);
    assert.throws(() => check(id, t, s, heartbeat(id, { mainPid: child })), /PID_MISMATCH/);
  }
});

test("a fresh supervisor cannot revive an expired H1 decision or older state", () => {
  const id = "QUALITY102_CAUSAL_V1";
  const at = now - 65 * 60_000 - 1;
  assert.throws(() => check(id, tick(id, { tickStartedAt: at - 1_000, tickCompletedAt: at }), state(id, { updatedAt: at })), /TICK_TIME_INVALID/);
  assert.throws(() => check(id, tick(id), state(id, { updatedAt: now - 27 * 60_000 })), /STATE_TICK_TIME_MISMATCH/);
});

test("tick identity rejects foreign PID/SHA/unit/cwd and invalid time or counters", () => {
  const id = "FET_BRK48_RESIDUAL";
  for (const patch of [
    { runtimeSha: "b".repeat(40) }, { expectedSha: "b".repeat(40) },
    { schema: "other" }, { runnerId: "PENGU_V8" }, { mainPid: 999 },
    { serviceUnit: "other.service" }, { workingDirectory: "/other" },
    { tickCompletedAt: true }, { tickStartedAt: now + 1 },
    { tickCompletedAt: now + 10_001 }, { tickCompletedAt: now - 300_001 },
    { ordersSent: true }, { cancelsSent: -1 }, { outcome: "other" },
    { newOrdersAllowed: "true" }, { mode: "SHADOW" },
  ]) assert.throws(() => check(id, tick(id, patch)), /PINNED_NATIVE_/);
  assert.throws(() => check(id, tick(id), state(id), heartbeat(id), [pid]), /PID_MISMATCH/);
});

test("H1 liveness independently binds heartbeat identity and rejects future time", () => {
  const id = "PENGU_V8", at = now - 27 * 60_000;
  const t = tick(id, { tickStartedAt: at - 1_000, tickCompletedAt: at });
  const s = state(id, { updatedAt: at });
  for (const patch of [
    { runtimeSha: "b".repeat(40) }, { expectedSha: "b".repeat(40) },
    { runnerId: "QUALITY102_CAUSAL_V1" }, { schema: "other" },
    { serviceUnit: "other" }, { workingDirectory: "/other" },
    { heartbeatAt: true }, { heartbeatAt: now + 10_001 },
  ]) assert.throws(() => check(id, t, s, heartbeat(id, patch)), /PINNED_NATIVE_/);
});

test("positive state identity, SHA and freshness are required without fallback", () => {
  for (const id of ["PENGU_V8", "QUALITY102_CAUSAL_V1", "FET_BRK48_RESIDUAL"] as const) {
    for (const patch of [
      { strategyId: "other" }, { runtimeCommitSha: undefined },
      { runtimeCommitSha: "b".repeat(40) }, { runtimeSha: "b".repeat(40) },
      { updatedAt: true }, { updatedAt: now - 66 * 60_000 },
    ]) assert.throws(() => check(id, tick(id), state(id, patch)), /PINNED_NATIVE_/);
    assert.throws(() => validateNativeDisplayEvidence(id, pin(id), pid, tick(id), undefined, heartbeat(id), now, [pid, child]), /STATE_UNAVAILABLE/);
  }
  assert.throws(() => check("PENGU_V8", tick("PENGU_V8"), state("PENGU_V8", { version: 1 })), /STATE_IDENTITY/);
  assert.throws(() => check("QUALITY102_CAUSAL_V1", tick("QUALITY102_CAUSAL_V1"), state("QUALITY102_CAUSAL_V1", { mode: "SHADOW" })), /STATE_IDENTITY/);
});

test("manual review, pending phases and protection review cannot be LIVE", () => {
  for (const patch of [
    { pending: { phase: "manual_review" } }, { pending: { phase: "unrecognized" } },
    { position: { recoveryV8: { protectionLifecycle: "MANUAL_REVIEW" } } },
    { manualReview: "needs-review" }, { newOrdersAllowed: false }, { liveEnabled: "true" },
  ]) assert.equal(check("PENGU_V8", tick("PENGU_V8"), state("PENGU_V8", patch)).liveEnabled, false);
  assert.equal(check("FET_BRK48_RESIDUAL", tick("FET_BRK48_RESIDUAL"), state("FET_BRK48_RESIDUAL", { manualReview: "review" })).liveEnabled, false);
});

test("blocked, unrecognized, planned and negative-permission ticks stay non-LIVE", () => {
  const id = "QUALITY102_CAUSAL_V1";
  for (const status of ["held", "locked", "manual-review", "failed", "disabled", "blocked", "blocked-local", "shadow", "planned", "unrecognized"]) {
    assert.equal(check(id, tick(id, { status, outcome: status })).liveEnabled, false);
  }
  assert.equal(check(id, tick(id, { newOrdersAllowed: false })).liveEnabled, false);
});

test("IDLE current manual-review is observable without reviving old state", () => {
  const id = "IDLE_PRIORITY_SHORT";
  const t = tick(id, { status: "manual-review", outcome: "manual-review", newOrdersAllowed: false });
  const result = validateNativeDisplayEvidence(id, pin(id), pid, t, undefined, undefined, now, [pid, child]);
  assert.equal(result.matchesCurrent, true);
  assert.equal(result.liveEnabled, false);
  assert.equal(result.monitorOnly, false);
  assert.equal(result.safetyState, "MANUAL_REVIEW");
});

test("V52 market-closed is current evidence without proving LIVE permission", () => {
  const id = "V52", t = tick(id, { status: "market-closed", outcome: "market-closed", newOrdersAllowed: false });
  const result = check(id, t);
  assert.equal(result.matchesCurrent, true);
  assert.equal(result.liveEnabled, false);
  assert.equal(result.monitorOnly, false);
  assert.equal(result.safetyState, "MARKET_CLOSED");
  assert.equal(result.mode, "UNKNOWN");
  const withMode = check(id, t, state(id, { mode: "LIVE" }));
  assert.equal(withMode.mode, "LIVE");
  assert.equal(withMode.liveEnabled, false);
});
