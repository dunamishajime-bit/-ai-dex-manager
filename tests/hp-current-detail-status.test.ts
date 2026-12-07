import test from "node:test";
import assert from "node:assert/strict";
import { buildFetRunnerGate } from "../lib/server/fet-gate-observability";
import { buildHypeRuntimeOverview } from "../lib/server/hype-runtime-observability";
import type { RunnerOrderObservation } from "../lib/hp-order-availability";

const at = Date.parse("2026-12-07T15:45:00Z");
const row: RunnerOrderObservation = {
  name: "FET", process: "RUNNING", sourceSha: "a".repeat(40), tickAt: at - 1200,
  permitExpiresAt: at + 60_000, decision: "NO_SIGNAL", runnerReportsNewOrdersAllowed: true,
};

test("FET fresh live no-signal is conclusive and stale data never pass", () => {
  assert.equal(buildFetRunnerGate(row).state, "NO");
  assert.equal(buildFetRunnerGate({ ...row, tickAt: null, decision: "STALE" }).state, "UNKNOWN");
  assert.equal(buildFetRunnerGate({ ...row, process: "STOPPED", tickAt: null, decision: "UNKNOWN" }).state, "UNKNOWN");
});

test("HYPE shows the executing H48 SHA and no signal while scoped permission coexists with shared hold", () => {
  const output = buildHypeRuntimeOverview({ ...row, name: "HYPE" }, true, at);
  assert.equal(output.releaseSha, row.sourceSha);
  assert.equal(output.sleeves.HYPE_LONG.status, "RUNNING");
  assert.equal(output.serviceActive, true);
  assert.equal(output.sharedKillActive, true);
  assert.equal(output.sleeves.HYPE_LONG.publicSignalEligible, null);
  assert.equal(output.sleeves.HYPE_LONG.gates.find(g => g.key === "SCOPED_PERMIT")?.status, "PASS");
  assert.equal(output.sleeves.HYPE_LONG.gates.find(g => g.key === "H48_DECISION")?.status, "BLOCKED");
});

test("HYPE does not present a fresh decision or permit for a stopped or unknown process", () => {
  for (const process of ["STOPPED", "UNKNOWN"] as const) {
    const output = buildHypeRuntimeOverview({ ...row, name: "HYPE", process, tickAt: null, decision: "UNKNOWN" }, null, at);
    assert.equal(output.serviceActive, process === "STOPPED" ? false : undefined);
    assert.equal(output.sleeves.HYPE_LONG.gates.find(g => g.key === "SCOPED_PERMIT")?.status, "UNKNOWN");
  }
});
