import assert from "node:assert/strict";
import test from "node:test";
import {Stable4CumulativeDdLedger} from "../lib/stable4-cumulative-dd-ledger";
import {Stable4FormalRunnerBridge} from "../lib/stable4-formal-runner-bridge";
import {loadStable4ResearchTape, runStable4RealTapeBacktest} from "../lib/stable4-dd30-real-tape";
import {replayQaon7ResearchEvidence} from "../lib/disdex-q102-qaon7-evidence-replay";

const SHA = "a".repeat(40);
const ZERO = {V4: 0, Q102: 0, PENGU: 0, FET: 0, IDLE: 0, HYPE: 0, V52: 0};
const obs = (atMs: number, equity: number, pnl = ZERO) => ({
  atMs,
  exactReleaseSha: SHA,
  proofId: `proof-${atMs}`,
  accountEquityUsd: equity,
  externalNetFlowUsd: 0,
  netMtmPnlUsd: pnl,
  provenance: "SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED" as const,
});

test("shared cumulative DD survives restart/day boundary and blocks only new entries", () => {
  const ledger = new Stable4CumulativeDdLedger(obs(1_700_000_000_000, 10_000));
  ledger.update(obs(1_700_086_400_000, 6_900, {...ZERO, V4: -3_100}));
  const restored = Stable4CumulativeDdLedger.restore(ledger.snapshot());
  assert.equal(restored.state().runners.V4.maximumDd > 0.30, true);
  assert.equal(restored.admission("V4", 1_700_086_400_001).status, "BLOCKED");
  assert.equal(restored.canProtectExistingPosition("V4"), true);
  assert.equal(restored.state().updatedAt, 1_700_086_400_000);
});

test("formal bridge consumes the shared ledger and still permits protective exits", () => {
  const baseTs = 1_699_999_200_000;
  const ledger = new Stable4CumulativeDdLedger(obs(baseTs, 10_000));
  const bridge = new Stable4FormalRunnerBridge(SHA, ledger);
  const entry = bridge.tick({
    runner: "V4", now: baseTs + 1,
    candidate: {id: "r21", symbol: "ETHUSDT", side: "SHORT", gross: .3, route: "R21_NEW48", entryTs: baseTs, sourcePin: SHA},
  });
  assert.ok(entry.entryPlan);
  bridge.updateDd(obs(baseTs + 2, 6_900, {...ZERO, V4: -3_100}));
  const blocked = bridge.tick({
    runner: "V4", now: baseTs + 3,
    candidate: {id: "r21-next", symbol: "ETHUSDT", side: "SHORT", gross: .3, route: "R21_NEW48", entryTs: baseTs + 2, sourcePin: SHA},
  });
  assert.equal(blocked.entryPlan, null);
  const exit = bridge.tick({
    runner: "V4", now: baseTs + 4,
    position: {symbol: "ETHUSDT", side: "SHORT", entryTs: baseTs, entryPrice: 100, route: "R21_NEW48"},
    exit: {requested: true, reason: "DD_PROTECTIVE_EXIT"},
  });
  assert.equal(exit.positionStage, "POSITION_RECONCILED");
  assert.equal(exit.exitPlan?.orderAuthority, false);
});

test("real tape loader rejects duplicate IDs and preserves the complete period", async () => {
  const tape = await loadStable4ResearchTape({
    path: "docs/research/stable4-dd30-integration/updated-annual/STRICT-tape.json.gz",
    expectedStartMs: Date.parse("2025-10-01T00:00:00.000Z"),
    expectedEndMs: Date.parse("2026-10-01T00:00:00.000Z"),
  });
  assert.equal(tape.source.schema, "stable4-research-candidate-tape/v1");
  assert.equal(tape.candidates.length > 0, true);
  assert.equal(tape.candidates.every((c) => c.entryTs >= tape.period.startMs && c.entryTs < tape.period.endExclusiveMs), true);
  assert.equal(new Set(tape.candidates.map((c) => c.id)).size, tape.candidates.length);
});

test("real tape execution reports behavioral counters and no mutation", async () => {
  const result = await runStable4RealTapeBacktest({
    releaseSha: SHA,
    tapePath: "docs/research/stable4-dd30-integration/updated-annual/STRICT-tape.json.gz",
    costBps: 10,
    compounding: false,
    maximumDd: .30,
    initialCapital: 10_000,
  });
  assert.equal(result.ordersSent, 0);
  assert.equal(result.cancelsSent, 0);
  assert.equal(result.positionChangesSent, 0);
  assert.equal(result.behavioral.entryCandidates > 0, true);
  assert.equal(result.behavioral.exitEvents > 0, true);
  assert.equal(result.behavioral.fundingEvents > 0, true);
  assert.equal(result.behavioral.stopExitEvents + result.behavioral.timeExitEvents + result.behavioral.takeProfitExitEvents > 0, true);
  assert.equal(result.behavioral.maxObservedGross <= result.safety.totalGrossCap + 1e-9, true);
  assert.equal(result.behavioral.ddChecks > 0, true);
  assert.equal(result.source.schema, "stable4-research-candidate-tape/v1");
});

test("QAON7 replay uses the close-only real-data parity counts and is non-authorizing", async () => {
  const decision = await replayQaon7ResearchEvidence({
    parityPath: "docs/research/stable4-dd30-integration/qaon7-native-observation/native-close-only-parity.json",
    tapePath: "docs/research/stable4-dd30-integration/qaon7-native-observation/annual/candidate-tape.json.gz",
    now: Date.parse("2026-01-01T00:00:00.000Z"),
  });
  assert.equal(decision.evidence.featureRows, 2_438);
  assert.equal(decision.evidence.predictionRows, 2_438);
  assert.equal(decision.evidence.rawSignals, 68);
  assert.equal(decision.evidence.selectedSignals, 54);
  assert.equal(decision.observation.orderAuthority, false);
  assert.equal(decision.observation.entryEligible, false);
  assert.notEqual(decision.observation.reason, "QAON7_MATURED_LABELS_UNAVAILABLE");
});
