import assert from "node:assert/strict";
import test from "node:test";
import { diagnosticSnapshot, diagnosticsForRunner } from "../lib/server/runner-diagnostic-notification";

const now = 1_796_825_000_000;
const sha = "a".repeat(40);
const row = {
  serviceUnit: `disdex-v12-v4@${sha}.service`,
  sourceSha: sha,
  processStatus: "CURRENT",
  status: "CURRENT",
  preorderMargin: { status: "GUARD_JSON_INVALID" },
  entryMarginSnapshot: { status: "CURRENT" },
};

test("process, decision freshness, order-time Guard and resident STOP evidence stay independent", () => {
  const stop = { schema: "resident-stop-v4-verification/v1", readOnly: true, checkedAt: now, v4Sha: sha, status: "HEALTHY" };
  const alarms = diagnosticsForRunner(row, stop, now, true).filter(x => x.detail);
  assert.deepEqual(alarms.map(x => [x.key, x.detail]), [["entry", "GUARD_JSON_INVALID"]]);
  assert.deepEqual(diagnosticsForRunner({ ...row, processStatus: "INACTIVE" }, stop, now, true), []);
  assert.deepEqual(diagnosticsForRunner({ ...row, sourceSha: "b".repeat(40) }, stop, now, true), []);
});

test("stale or old SHA STOP evidence cannot confirm a current protected position", () => {
  const stop = { schema: "resident-stop-v4-verification/v1", readOnly: true, checkedAt: now, v4Sha: "b".repeat(40), status: "HEALTHY" };
  assert.equal(diagnosticsForRunner(row, stop, now, true).at(-1)?.detail, "STOP_RECONCILIATION_UNVERIFIED");
  assert.equal(diagnosticsForRunner(row, { ...stop, v4Sha: sha, checkedAt: now - 180_001 }, now, true).at(-1)?.detail,
    "STOP_RECONCILIATION_UNVERIFIED");
});

test("only fresh server-authored observation can update diagnostic mail state", () => {
  const snapshot = { schema: "disdex-mixed-runner-observation/v1", observedAt: now, readOnly: true, runners: { V12_V4: row } };
  assert.equal(diagnosticSnapshot(snapshot, now)?.observedAt, now);
  assert.equal(diagnosticSnapshot({ ...snapshot, observedAt: now + 1 }, now), undefined);
  assert.equal(diagnosticSnapshot({ ...snapshot, readOnly: false }, now), undefined);
  assert.equal(diagnosticSnapshot({ ...snapshot, observedAt: now - 180_001 }, now), undefined);
});

