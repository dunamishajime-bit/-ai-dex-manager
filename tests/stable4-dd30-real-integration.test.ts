import assert from "node:assert/strict";
import {existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import test from "node:test";
import {Stable4CumulativeDdLedger, Stable4PersistentCumulativeDdLedger} from "../lib/stable4-cumulative-dd-ledger";
import {Stable4FormalRunnerBridge} from "../lib/stable4-formal-runner-bridge";
import {replayQaon7ResearchEvidence} from "../lib/disdex-q102-qaon7-evidence-replay";

const SHA = "a".repeat(40);
const NEXT_SHA = "b".repeat(40);
const ZERO = {V4: 0, Q102: 0, PENGU: 0, FET: 0, IDLE: 0, HYPE: 0, V52: 0};
const obs = (atMs: number, equity: number, pnl = ZERO, sha = SHA, proof = `proof-${atMs}`) => ({
  atMs, exactReleaseSha: sha, proofId: proof, accountEquityUsd: equity,
  externalNetFlowUsd: 0, netMtmPnlUsd: pnl,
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

test("persistent DD ledger is shared, locked, atomically restored, and release-continuous", () => {
  const root = mkdtempSync(join(tmpdir(), "stable4-dd-ledger-"));
  try {
    const file = join(root, "portfolio.json");
    const first = Stable4PersistentCumulativeDdLedger.open(file, obs(1_700_000_000_000, 10_000));
    first.update(obs(1_700_086_400_000, 6_900, {...ZERO, V4: -3_100}));
    const second = Stable4PersistentCumulativeDdLedger.open(file, obs(1_700_000_000_001, 10_000));
    assert.equal(second.state().runners.V4.maximumDd > 0.30, true);
    assert.equal(second.admission("V4", 1_700_086_400_001).status, "BLOCKED");
    assert.equal(second.canProtectExistingPosition("V4"), true);
    writeFileSync(`${file}.lock`, "busy\n", "utf8");
    assert.throws(() => second.update(obs(1_700_086_401_000, 6_800, {...ZERO, V4: -3_200})), /STABLE4_DD_LEDGER_BUSY/);
    rmSync(`${file}.lock`);
    const rotated = second.rotateRelease(NEXT_SHA, "release-rotation-proof");
    assert.equal(rotated.releaseSha, NEXT_SHA);
    assert.equal(rotated.runners.V4.maximumDd > 0.30, true);
    const continued = second.update(obs(1_700_086_401_000, 6_800, {...ZERO, V4: -3_200}, NEXT_SHA, "new-release-mark"));
    assert.equal(continued.releaseSha, NEXT_SHA);
    assert.equal(continued.runners.V4.maximumDd > 0.30, true);
    assert.equal(existsSync(file), true);
    assert.equal(JSON.parse(readFileSync(file, "utf8")).state.runners.V4.maximumDd > 0.30, true);
  } finally {
    rmSync(root, {recursive: true, force: true});
  }
});

test("formal bridge accepts the shared ledger and keeps protective exits non-authorizing", () => {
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

test("native engine adapter is a contract, not the removed simplified simulator", () => {
  const source = readFileSync("scripts/research/stable4-dd30-integrated-bt.ts", "utf8");
  assert.equal(source.includes("runStable4RealTapeBacktest"), false);
  assert.equal(source.includes("stable4-dd30-real-tape"), false);
  const manifest = JSON.parse(readFileSync("docs/research/stable4-dd30-integration/native-engine-source-manifest.json", "utf8"));
  assert.equal(manifest.researchSha, "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1");
  assert.equal(manifest.orderAuthority, false);
  assert.equal(Object.keys(manifest.modules).length >= 17, true);
});

test("QAON7 replay uses ASTER-first/Binance-fallback real-data parity counts", async () => {
  const decision = await replayQaon7ResearchEvidence({
    parityPath: "docs/research/stable4-dd30-integration/qaon7-native-observation/native-fallback-parity.json",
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
