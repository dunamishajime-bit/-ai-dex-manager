import assert from "node:assert/strict";
import test from "node:test";
import { assessPinnedHypeH48Tick, matchesH48EntrypointArgs, matchesH48EntrypointContract } from "../lib/server/hype-pinned-tick-observability";
import { newH48ExecutionJournal } from "../lib/hype-h48-execution-journal";
import { createHypeH48TimeOnlyContract } from "../lib/hype-stable4-time-only-contract";

const SHA = "a".repeat(40), NOW = 1_800_000_000_000;
const ROOT = "/home/deploy/disdex-trading/releases/" + SHA;
const UNIT = "disdex-hype-long@" + SHA + ".service";
const SCRIPT = "scripts/disdex-hype-h48-native-live.ts";
const SERVICE = { activeState: "active", subState: "running", mainPid: 100,
  workingDirectory: ROOT, processCwd: ROOT, nativeEntrypointVerified: true, producerPids: [100, 101] };
function tick(patch: Record<string, unknown> = {}) {
  return { schema: "disdex-runner-tick/v1", runnerId: "HYPE_TREND_LONG", runtimeSha: SHA, expectedSha: SHA,
    serviceUnit: UNIT, workingDirectory: ROOT, mainPid: 101,
    tickStartedAt: NOW - 3_000, tickCompletedAt: NOW - 2_000,
    status: "RESEARCH_RECORDED", outcome: "RESEARCH_RECORDED", newOrdersAllowed: true, ...patch };
}
function journal() { return newH48ExecutionJournal(SHA); }
function assess(t: unknown = tick(), j: unknown = journal(), s = SERVICE, now = NOW, marker = SHA) {
  return assessPinnedHypeH48Tick(SHA, t, j, s, marker, now);
}
function contract() {
  return createHypeH48TimeOnlyContract({ positionId: "fixture-h48", sourceSha: SHA,
    logicalEntryTs: Math.floor(NOW / 21_600_000) * 21_600_000 });
}

test("H48 reports its verified current bool without a fabricated journal timestamp", () => {
  const j = journal(), result = assess(tick(), j);
  assert.equal("updatedAt" in j, false);
  assert.equal(result.matchesCurrent, true);
  assert.equal(result.processActive, true);
  assert.equal(result.monitorOnly, false);
  assert.equal(result.mode, "LIVE");
  assert.equal(result.liveEnabled, true);
  assert.equal(result.updatedAt, NOW - 2_000);
  assert.equal(result.mainPid, SERVICE.mainPid);
  assert.match(result.healthReason ?? "", /Runner自身の現在報告/);
  assert.match(result.healthReason ?? "", /journal.mode=FLAT/);
  assert.match(result.healthReason ?? "", /HPによる注文権限の認証・発行は行っていません/);
});

test("false permission is preserved and unknown outcomes never imply LIVE", () => {
  const denied = assess(tick({ newOrdersAllowed: false }));
  assert.equal(denied.matchesCurrent, true);
  assert.equal(denied.liveEnabled, false);
  for (const status of ["POSITION_PROTECTED", "ORDER_HANDOFF", "HOLD_PROTECTED"]) {
    const result = assess(tick({ status, outcome: status }));
    assert.equal(result.matchesCurrent, true);
    assert.equal(result.liveEnabled, false);
  }
  for (const patch of [{ status: "UNKNOWN", outcome: "UNKNOWN" }, { outcome: "OTHER" }, { newOrdersAllowed: "true" }, { ordersSent: true },
    { mode: "MONITOR_ONLY" }, { mode: "SHADOW" }, { mode: "UNKNOWN" }]) {
    const result = assess(tick(patch));
    assert.equal(result.matchesCurrent, false);
    assert.equal(result.liveEnabled, false);
  }
});

test("H48 manual review preserves the reason without promoting the bool", () => {
  const j = { ...journal(), mode: "MANUAL_REVIEW", reviewReason: "H48_AMBIGUOUS_EXECUTION" };
  const result = assess(tick(), j);
  assert.equal(result.matchesCurrent, true);
  assert.equal(result.liveEnabled, false);
  assert.equal(result.safetyState, "REVIEW_REQUIRED");
  assert.match(result.healthReason ?? "", /journal.mode=MANUAL_REVIEW/);
  assert.match(result.healthReason ?? "", /reviewReason=H48_AMBIGUOUS_EXECUTION/);
});

test("valid OPEN and pending journal modes do not inherit a prior flat permission", () => {
  const c = contract(), j = journal();
  const open = { ...j, mode: "OPEN", position: { contract: c, quantity: 1, entryPrice: 1,
    entryClientOrderId: "h48e-" + "1".repeat(30), observedAt: NOW - 1_000 } };
  const pending = { ...j, mode: "ENTRY_PENDING", pending: { phase: "ENTRY", stage: "PREPARED",
    clientOrderId: "h48e-" + "1".repeat(30), contract: c, quantity: 1, referencePrice: 1,
    certificateSha256: "2".repeat(64), authorizationExpiresAt: NOW + 60_000, preparedAt: NOW, submittedAt: null } };
  for (const state of [open, pending]) {
    const result = assess(tick(), state);
    assert.equal(result.matchesCurrent, true);
    assert.equal(result.liveEnabled, false);
    assert.match(result.healthReason ?? "", new RegExp("journal.mode=" + state.mode));
  }
});

test("missing, malformed, foreign or invented-timestamp journals fail closed", () => {
  for (const j of [undefined, null, {},
    { ...journal(), sourceSha: "b".repeat(40) }, { ...journal(), revision: true },
    { ...journal(), updatedAt: NOW }, { ...journal(), mode: "LIVE" },
    { ...journal(), mode: "OPEN" }, { ...journal(), pending: {} },
  ]) {
    const result = assessPinnedHypeH48Tick(SHA, tick(), j, SERVICE, SHA, NOW);
    assert.equal(result.matchesCurrent, false);
    assert.equal(result.liveEnabled, false);
    assert.equal(result.error, "H48_PIN_JOURNAL_INVALID");
  }
});

test("native ticks use a five minute deadline, not the legacy 35 minute window", () => {
  for (const patch of [
    { tickStartedAt: NOW - 301_000, tickCompletedAt: NOW - 300_001 },
    { tickCompletedAt: NOW + 10_001 }, { tickStartedAt: NOW + 1 },
    { tickCompletedAt: true }, { tickStartedAt: 1.5 },
  ]) {
    const result = assess(tick(patch));
    assert.equal(result.matchesCurrent, false);
    assert.equal(result.liveEnabled, false);
  }
});

test("H48 identity requires source contract and proven child membership", () => {
  for (const patch of [
    { schema: "other" }, { runnerId: "other" }, { runtimeSha: "b".repeat(40) },
    { expectedSha: "b".repeat(40) }, { serviceUnit: "other" },
    { workingDirectory: "/other" }, { mainPid: 102 },
  ]) assert.equal(assess(tick(patch)).liveEnabled, false);
  for (const s of [
    { ...SERVICE, nativeEntrypointVerified: false }, { ...SERVICE, producerPids: [100] },
    { ...SERVICE, processCwd: "/other" }, { ...SERVICE, mainPid: 0 },
  ]) assert.equal(assess(tick(), journal(), s).liveEnabled, false);
  assert.equal(assess(tick(), journal(), SERVICE, NOW, "b".repeat(40)).liveEnabled, false);
  assert.equal(matchesH48EntrypointContract(Buffer.from("unknown producer")), false);
});

test("stopped native process never carries a previous positive permission", () => {
  const result = assess(tick(), journal(), { ...SERVICE, activeState: "inactive", subState: "dead", mainPid: 0, processCwd: "" });
  assert.equal(result.processActive, false);
  assert.equal(result.safetyState, "STOPPED");
  assert.equal(result.liveEnabled, false);
  assert.equal(result.matchesCurrent, false);
});

test("argv verifies the real entrypoint, not a script name in later arguments", () => {
  for (const args of [
    ["/usr/bin/node", ROOT + "/" + SCRIPT],
    ["/usr/bin/node", ROOT + "/node_modules/.bin/tsx", SCRIPT],
    ["/usr/bin/node", ROOT + "/node_modules/tsx/dist/cli.mjs", "./" + SCRIPT],
    ["/usr/bin/node", "--require", ROOT + "/node_modules/tsx/dist/preflight.cjs",
      "--import", "file://" + ROOT + "/node_modules/tsx/dist/loader.mjs", SCRIPT],
  ]) assert.equal(matchesH48EntrypointArgs(args, ROOT), true, args.join(" "));
  for (const args of [
    ["/usr/bin/node", ROOT + "/scripts/other.ts", SCRIPT],
    ["/usr/bin/node", "-e", "anything", SCRIPT],
    ["/usr/bin/node", "-p", "anything", SCRIPT],
    ["/bin/sh", "-c", "anything", SCRIPT],
    ["/usr/bin/node", ROOT + "/node_modules/.bin/tsx", "scripts/other.ts", SCRIPT],
    ["/usr/bin/node", SCRIPT, "--initialize-journal"],
    ["/usr/bin/node", "--require", "/unknown.js", SCRIPT],
    ["/usr/bin/node", "/another-release/" + SCRIPT],
  ]) assert.equal(matchesH48EntrypointArgs(args, ROOT), false, args.join(" "));
});
