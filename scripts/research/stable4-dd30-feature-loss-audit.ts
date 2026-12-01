/**
 * Static feature-loss audit for the Stable4 DD30 repair.
 *
 * This is intentionally a source audit, not an execution certificate.  It
 * checks that the adopted research contracts are present at the formal runner
 * boundary and that every runner has a bridge call.  The resulting artifact is
 * kept separate from venue/MTM evidence and orders remain disabled.
 */
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";

type Check = Readonly<{ id: string; file: string; patterns: readonly string[] }>;

const RELEASE_SHA = String(process.env.DISDEX_RELEASE_SHA || "a227cceeea4c521a95d120cf915d6825bb5266d1").toLowerCase();
const RESEARCH_SHA = "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1";

const checks: readonly Check[] = [
  { id: "qaon7_market_and_mature_labels", file: "lib/disdex-q102-qaon7-runtime-path.ts", patterns: ["Qaon7Observer", "MATURED_LABELS_UNAVAILABLE", "sourceDataCutoffTs"] },
  { id: "qaon7_live_prediction_path", file: "scripts/disdex-quality102-causal-v1-live-runner.ts", patterns: ["replayQaon7FromQuality102History", "prediction: observation.prediction"] },
  { id: "r21_formal_lifecycle", file: "lib/v12-v4-production-lifecycle.ts", patterns: ["adoptedR21CandidateIdentity", "R21_M5_EXIT_SOURCE_REQUIRED", "R21_SINGLE_SLOT_OCCUPIED"] },
  { id: "r21_live_runner_entry_exit", file: "scripts/v12-v4-production-runner.ts", patterns: ["Stable4FormalRunnerBridge", "formalCandidateFromSignal", "formalCycle"] },
  { id: "r26_formal_selection", file: "lib/idle-priority-short-runner.ts", patterns: ["resolveIdleR26EntrySelection", "IDLE_R26_POLICY_FILTERED"] },
  { id: "r26_live_runner_boundary", file: "scripts/disdex-idle-priority-short-live-runner.ts", patterns: ["Stable4FormalRunnerBridge", "runner:\"IDLE\""] },
  { id: "p91_formal_selection", file: "scripts/disdex-pengu-dual-ls-v2-live-runner.ts", patterns: ["P91", "Stable4FormalRunnerBridge", "formalCandidateFromSignal"] },
  { id: "h48_native_coordinator", file: "lib/hype-h48-native-stop8-coordinator.ts", patterns: ["H48NativeCoordinator", "STOP8", "restart"] },
  { id: "h48_native_lifecycle", file: "lib/hype-h48-native-lifecycle.ts", patterns: ["H48_ENTRY_ATTESTED_READ_ONLY", "H48_EXIT_ATTESTED_READ_ONLY", "H48_NOT_DUE_READ_ONLY"] },
  { id: "h48_live_runner_boundary", file: "scripts/disdex-hype-h48-native-shadow.ts", patterns: ["Stable4FormalRunnerBridge", "runner:\"HYPE\""] },
  { id: "fet_live_runner_boundary", file: "scripts/disdex-fet-brk48-live-runner.ts", patterns: ["Stable4FormalRunnerBridge", "runner:\"FET\""] },
  { id: "q102_live_runner_boundary", file: "scripts/disdex-quality102-causal-v1-live-runner.ts", patterns: ["Stable4FormalRunnerBridge", "runner:\"Q102\""] },
  { id: "v52_supervisor_boundary", file: "scripts/disdex-v13d-v11eq-v96-live-runner.ts", patterns: ["Stable4FormalRunnerBridge", "runner: \"V52\"", "ordersSent !== 0"] },
  { id: "seven_runner_formal_state_machine", file: "lib/stable4-seven-runner-runtime.ts", patterns: ["STABLE4_RUNNERS", "advanceStable4FormalRunnerCycle", "positionStage", "exitPlan", "orderAuthority: false"] },
];

async function main() {
  const rows: Array<Record<string, unknown>> = [];
  for (const check of checks) {
    const source = await readFile(check.file, "utf8");
    const missing = check.patterns.filter((pattern) => !source.includes(pattern));
    rows.push({ id: check.id, file: check.file, status: missing.length === 0 ? "PASS" : "FAIL", missing });
  }
  const failed = rows.filter((row) => row.status !== "PASS");
  const report = {
    schema: "stable4-dd30-feature-loss-audit/v1",
    generatedAt: new Date().toISOString(),
    releaseSha: RELEASE_SHA,
    researchSha: RESEARCH_SHA,
    ordersEnabled: false,
    ordersSent: 0,
    checks: rows,
    status: failed.length === 0 ? "PASS" : "FAIL",
    limitations: [
      "This verifies source integration markers and formal runner wiring; it is not a native venue execution or signed MTM certificate.",
      "External historical fills, proxy marks, and unavailable L2 history are not treated as production evidence.",
    ],
  };
  const root = process.env.DISDEX_AI_OUTPUT_ROOT || "C:/Users/dis/Desktop/DisDex_AI_Files";
  const dir = join(root, "01_BT_Research", "2026-12-01_stable4-dd30-final-integration");
  await mkdir(dir, { recursive: true });
  await writeFile(join(dir, "stable4-dd30-feature-loss-audit.json"), `${JSON.stringify(report, null, 2)}\n`, "utf8");
  console.log(JSON.stringify({ status: report.status, checks: rows.length, failed: failed.length, ordersSent: 0 }));
  if (failed.length) process.exitCode = 1;
}

main().catch((error) => {
  console.error(JSON.stringify({ status: "FAIL", message: error instanceof Error ? error.message : String(error), ordersSent: 0 }));
  process.exitCode = 1;
});
