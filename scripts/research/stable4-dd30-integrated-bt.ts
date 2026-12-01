/**
 * STABLE4 DD30 research-tape backtest.
 *
 * This is the formal annual/six-regime monitor-only replay. The former sine
 * wave/fixed-entry harness is preserved as stable4-dd30-smoke-bt.ts and is not
 * used for research claims.
 */
import {mkdir, writeFile} from "node:fs/promises";
import {join} from "node:path";
import {runStable4RealTapeBacktest} from "../../lib/stable4-dd30-real-tape";

const RELEASE_SHA = String(process.env.DISDEX_RELEASE_SHA || "8f20e0b8508ed0329b3846f7c41bf14bd20d8eb2").toLowerCase();
if (!/^[a-f0-9]{40}$/.test(RELEASE_SHA)) throw new Error("STABLE4_REAL_BT_RELEASE_SHA_INVALID");
const EVIDENCE_ROOT = process.env.DISDEX_STABLE4_EVIDENCE_ROOT || "docs/research/stable4-dd30-integration";
const OUTPUT_ROOT = process.env.DISDEX_AI_OUTPUT_ROOT || "C:/Users/dis/Desktop/DisDex_AI_Files";
const ANNUAL_TAPE = join(EVIDENCE_ROOT, "updated-annual", "STRICT-tape.json.gz");
const SYNTHETIC_REGIMES = ["BEAR", "BULL", "BULL_PULLBACK", "RANGE", "REVERSAL", "SQUEEZE"] as const;
const costs = [10, 30] as const;
const modes = [false, true] as const;

async function main() {
  const annual: Awaited<ReturnType<typeof runStable4RealTapeBacktest>>[] = [];
  const synthetic: Awaited<ReturnType<typeof runStable4RealTapeBacktest>>[] = [];
  for (const costBps of costs) for (const compounding of modes) annual.push(await runStable4RealTapeBacktest({releaseSha: RELEASE_SHA, tapePath: ANNUAL_TAPE, costBps, compounding, initialCapital: 10_000, maximumDd: .30}));
  for (const regime of SYNTHETIC_REGIMES) for (const costBps of costs) for (const compounding of modes) synthetic.push(await runStable4RealTapeBacktest({releaseSha: RELEASE_SHA, tapePath: join(EVIDENCE_ROOT, "updated-synthetic", regime, "joint", "updated-candidate-tape.json.gz"), costBps, compounding, initialCapital: 10_000, maximumDd: .30}));
  if (annual.length !== 4 || synthetic.length !== 24 || [...annual, ...synthetic].some((result) => result.ordersSent !== 0 || result.cancelsSent !== 0 || result.positionChangesSent !== 0)) throw new Error("STABLE4_REAL_BT_COMPLETENESS_OR_MUTATION");
  const report = {
    schema: "stable4-dd30-real-tape-backtest/v1",
    generatedAt: new Date().toISOString(),
    releaseSha: RELEASE_SHA,
    researchEvidence: "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1",
    period: {start: "2025-10-01T00:00:00.000Z", endExclusive: "2026-10-01T00:00:00.000Z"},
    initialCapital: 10_000,
    costsBps: [10, 30],
    compounding: ["simple", "compound"],
    annual,
    synthetic,
    safety: {ordersEnabled: false, ordersSent: 0, cancelsSent: 0, positionChangesSent: 0},
    limitations: ["This report is a monitor-only research-tape replay, not a signed venue-fill, native-L2, owner, or MTM certification.", "The source tapes contain modeled/proxy exits and funding; V52 has no source candidates and is reported as zero observed candidates rather than fabricated.", "The former sine-wave harness is retained separately as a smoke test and is not part of these results."],
  };
  const dir = join(OUTPUT_ROOT, "01_BT_Research", "2026-12-01_stable4-dd30-real-tape");
  await mkdir(dir, {recursive: true});
  await writeFile(join(dir, "stable4-dd30-real-tape-backtest.json"), JSON.stringify(report, null, 2) + "\n", "utf8");
  console.log(JSON.stringify({status: "PASS", schema: report.schema, annualConditions: annual.length, syntheticConditions: synthetic.length, output: join(dir, "stable4-dd30-real-tape-backtest.json"), ordersSent: 0}));
}

main().catch((error) => { console.error(JSON.stringify({status: "FAIL", message: error instanceof Error ? error.message : String(error), ordersSent: 0})); process.exitCode = 1; });
