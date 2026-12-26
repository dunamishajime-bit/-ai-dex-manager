import assert from "node:assert/strict";
import test from "node:test";
import { diagnosticSnapshot, diagnosticsForRunner, marginMailGate, observePinnedV4Process } from "../lib/server/runner-diagnostic-notification";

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

test("IDLE conditional Guard age is informational only for a verified no-candidate tick", () => {
  const idle = {
    ...row, serviceUnit: `disdex-idle-priority-short@${sha}.service`,
    preorderMargin: { status: "GUARD_CONDITIONAL_FRESHNESS" },
    idleEntryGuardDecision: "NOT_EXERCISED_NO_CANDIDATE",
  };
  const entry = (input: typeof idle) => diagnosticsForRunner(input, undefined, now, false).find(x => x.key === "entry")?.detail;
  assert.equal(entry(idle), undefined);
  assert.equal(entry({ ...idle, status: "TICK_STALE" }), "GUARD_CONDITIONAL_FRESHNESS");
  assert.equal(entry({ ...idle, preorderMargin: { status: "GUARD_STALE" } }), "GUARD_STALE");
  assert.equal(entry({ ...idle, preorderMargin: { status: "CURRENT" },
    idleEntryGuardDecision: "MARGIN_GUARD_REJECTED" }), "IDLE_ENTRY_MARGIN_GUARD_REJECTED");
});

test("only fresh server-authored observation can update diagnostic mail state", () => {
  const snapshot = { schema: "disdex-mixed-runner-observation/v1", observedAt: now, readOnly: true, runners: { V12_V4: row } };
  assert.equal(diagnosticSnapshot(snapshot, now)?.observedAt, now);
  assert.equal(diagnosticSnapshot({ ...snapshot, observedAt: now + 1 }, now), undefined);
  assert.equal(diagnosticSnapshot({ ...snapshot, readOnly: false }, now), undefined);
  assert.equal(diagnosticSnapshot({ ...snapshot, observedAt: now - 180_001 }, now), undefined);
});



test("recurring margin abnormalities are one incident across brief recoveries", () => {
  const tick = (minutes: number, abnormal: boolean, last?: { observedAt: number; badSince?: number; healthySince?: number }) => {
    const observedAt = now + minutes * 60_000;
    const result = marginMailGate("entry", abnormal, observedAt, last);
    assert.ok(result);
    return { ...result, observedAt };
  };
  const first = tick(0, true);
  assert.equal(first.allowMail, false);
  const brief = tick(2, false, first);
  assert.equal(brief.allowMail, false);
  assert.equal(brief.pending, true);
  const recurring = tick(5, true, brief);
  assert.equal(recurring.allowMail, true);
  const recovering = tick(6, false, recurring);
  const halfway = tick(9, false, recovering);
  const recovered = tick(11, false, halfway);
  assert.equal(halfway.pending, true);
  assert.equal(recovered.pending, false);
  assert.equal(recovered.allowMail, false);
  assert.equal(tick(12, true, recovered).allowMail, false);
});
test("persistent margin issue alerts, gaps reset, other diagnostics are unchanged", () => {
  assert.equal(marginMailGate("entry", true, now, { observedAt: now-60_000, badSince: now-300_000 })?.allowMail, true);
  assert.equal(marginMailGate("entry-snapshot", true, now, { observedAt: now-180_001, badSince: now-900_000 })?.allowMail, false);
  assert.equal(marginMailGate("decision", true, now), undefined);
  assert.equal(marginMailGate("stop", false, now), undefined);
});

test("current IDLE no-change observations do not alert on conditional Guard age", () => {
  const sha = "d".repeat(40);
  const now = 2_000_000_000_000;
  const row = { serviceUnit: "disdex-idle-priority-short@" + sha + ".service", sourceSha: sha,
    processStatus: "CURRENT", status: "CURRENT", runnerDecision: "no-change",
    preorderMargin: { status: "GUARD_CONDITIONAL_FRESHNESS" } };
  const entry = (r: typeof row & { idleEntryGuardDecision?: string }) =>
    diagnosticsForRunner(r, null, now, false).find(x => x.key === "entry")?.detail;
  assert.equal(entry(row), undefined);
  assert.equal(entry({ ...row, idleEntryGuardDecision: "MARGIN_GUARD_REJECTED" }), "IDLE_ENTRY_MARGIN_GUARD_REJECTED");
  assert.equal(entry({ ...row, preorderMargin: { status: "GUARD_STALE" } }), "GUARD_STALE");
  assert.equal(entry({ ...row, status: "TICK_STALE" }), "GUARD_CONDITIONAL_FRESHNESS");
  assert.equal(entry({ ...row, runnerDecision: "unknown" }), "GUARD_CONDITIONAL_FRESHNESS");
});

const v4Pin = {
  sha, releaseRoot: "/home/deploy/disdex-trading/releases/" + sha,
  serviceUnit: row.serviceUnit, evidenceMode: "legacy", statePath: "", healthPath: "", tickPath: "",
} as const;
const liveSystemd = {
  Id: v4Pin.serviceUnit, LoadState: "loaded", WorkingDirectory: v4Pin.releaseRoot,
  ActiveState: "active", SubState: "running", MainPID: "2448794",
};

test("V4 current pin remains active without a mixed-runner diagnostic snapshot", () => {
  const stale = { schema: "disdex-mixed-runner-observation/v1", readOnly: true,
    observedAt: now - 180_001, runners: { V12_V4: { ...row, sourceSha: "b".repeat(40) } } };
  assert.equal(diagnosticSnapshot(stale, now), undefined);
  const observed = observePinnedV4Process(v4Pin, liveSystemd, [v4Pin.serviceUnit], sha, v4Pin.releaseRoot);
  assert.equal(observed.service, v4Pin.serviceUnit);
  assert.equal(observed.status, "ACTIVE");
});

test("a stopped or failed current V4 pin retains its process alert", () => {
  const inactive = { ...liveSystemd, ActiveState: "inactive", SubState: "dead", MainPID: "0" };
  assert.equal(observePinnedV4Process(v4Pin, inactive, [], sha).status, "INACTIVE");
  assert.equal(observePinnedV4Process(v4Pin, { ...inactive, ActiveState: "failed" }, [], sha).status, "FAILED");
});

test("a stale V4 unit, mismatched release, missing pin, and duplicate active writer give UNKNOWN", () => {
  const obsolete = "disdex-v12-v4@" + "b".repeat(40) + ".service";
  assert.equal(observePinnedV4Process(undefined).status, "UNKNOWN");
  assert.equal(observePinnedV4Process(v4Pin, { ...liveSystemd, Id: obsolete }, [obsolete], sha).status, "UNKNOWN");
  assert.equal(observePinnedV4Process(v4Pin, liveSystemd, [v4Pin.serviceUnit, obsolete], sha, v4Pin.releaseRoot).status, "UNKNOWN");
  assert.equal(observePinnedV4Process(v4Pin, liveSystemd, [v4Pin.serviceUnit], "b".repeat(40), v4Pin.releaseRoot).status, "UNKNOWN");
  assert.equal(observePinnedV4Process(v4Pin, liveSystemd, [v4Pin.serviceUnit], sha, "/tmp").status, "UNKNOWN");
});

test("shared STOP alerts preserve unresolved evidence without assigning ownership", () => {
  const proof = { schema: "resident-stop-v4-verification/v1", readOnly: true, checkedAt: now,
    v4Sha: sha, status: "BLOCKED", unresolved: [{symbol:"OPUSDT", reason:"V4_OWNERSHIP_MISSING_OR_AMBIGUOUS"}] };
  const detail = (p: unknown) => diagnosticsForRunner(row, p, now, true).at(-1)?.detail;
  assert.equal(detail(proof), "STOP_RECONCILIATION_BLOCKED / OPUSDT V4_OWNERSHIP_MISSING_OR_AMBIGUOUS");
  assert.equal(detail({...proof, checkedAt: now - 180001}), "STOP_RECONCILIATION_UNVERIFIED");
  assert.equal(detail({...proof, unresolved: [null]}), "STOP_RECONCILIATION_BLOCKED / UNKNOWN UNVERIFIED");
  assert.equal(detail({...proof, unresolved: [], reason:"VENUE_OBSERVATION_INCOMPLETE"}), "VENUE_OBSERVATION_INCOMPLETE");
});

test("a STOP proof published during the read is valid only after publication", () => {
  const proof = {schema:"resident-stop-v4-verification/v1", status:"HEALTHY", readOnly:true,
    v4Sha:sha, checkedAt:now + 11};
  const detail = (at:number) => diagnosticsForRunner(row, proof, at, true).at(-1)?.detail;
  assert.equal(detail(now), "STOP_RECONCILIATION_UNVERIFIED");
  assert.equal(detail(now + 12), undefined);
  assert.equal(detail(now + 180012), "STOP_RECONCILIATION_UNVERIFIED");
});
