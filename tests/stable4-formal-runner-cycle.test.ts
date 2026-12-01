import assert from "node:assert/strict";
import {initializeRunnerCumulativeDd} from "../lib/disdex-runner-cumulative-dd";
import {initialStable4FormalState, runStable4FormalSevenRunnerCycle, STABLE4_RUNNERS} from "../lib/stable4-seven-runner-runtime";

const sha = "a".repeat(40);
const now = 1_800_000_000_000;
const dd = initializeRunnerCumulativeDd({
  atMs: now - 1_000, exactReleaseSha: sha, proofId: "formal-cycle-fixture", accountEquityUsd: 10_000, externalNetFlowUsd: 0,
  netMtmPnlUsd: {V4: 0, Q102: 0, PENGU: 0, FET: 0, IDLE: 0, HYPE: 0, V52: 0},
  provenance: "SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED",
});
const states = Object.fromEntries(STABLE4_RUNNERS.map((runner) => [runner, initialStable4FormalState(runner, sha)])) as Record<(typeof STABLE4_RUNNERS)[number], ReturnType<typeof initialStable4FormalState>>;
const candidates = {
  V4: {id: "v4-r21", symbol: "ETHUSDT", side: "SHORT" as const, gross: .3, route: "R21_OLD24", entryTs: now - 6 * 3_600_000, sourcePin: sha},
  Q102: {id: "q102", symbol: "AVAXUSDT", side: "SHORT" as const, gross: .75, route: "QAON7", entryTs: now - 500, sourcePin: sha},
  PENGU: {id: "p91", symbol: "PENGUUSDT", side: "SHORT" as const, gross: .75, route: "P91_BINANCE_H1_ASTER_CLOSED_M5", entryTs: now - 500, sourcePin: sha, p91: {confirmed: true}},
  FET: {id: "fet", symbol: "FETUSDT", side: "SHORT" as const, gross: .5, route: "BRK48", entryTs: now - 500, sourcePin: sha},
  IDLE: {id: "r26", symbol: "TAOUSDT", side: "SHORT" as const, gross: .25, route: "R26", entryTs: now - 500, sourcePin: sha, r26: {historyStatus: "VERIFIED" as const, candidateCount: 197}},
  HYPE: {id: "h48", symbol: "HYPEUSDT", side: "LONG" as const, gross: 1.5, route: "H48", entryTs: now - 500, sourcePin: sha, h48: {decision: "RESEARCH_RECORDED" as const, reason: "H48_NATIVE_MONITOR"}},
  V52: {id: "v52", symbol: "AMZNUSDT", side: "LONG" as const, gross: 2, route: "V52_V11", entryTs: now - 500, sourcePin: sha},
};
const report = runStable4FormalSevenRunnerCycle({now, releaseSha: sha, ddState: dd, states, candidates});
for (const runner of STABLE4_RUNNERS) {
  assert.equal(report[runner].startupChecked, true);
  assert.equal(report[runner].ordersSent, 0);
  assert.equal(report[runner].orderAuthority, false);
  assert.equal(report[runner].decisionStage, "DECISION_RECORDED");
  assert.ok(report[runner].entryPlan);
}

const exit = runStable4FormalSevenRunnerCycle({
  now: now + 1_000, releaseSha: sha, ddState: dd, states: Object.fromEntries(STABLE4_RUNNERS.map((runner) => [runner, report[runner].state])) as typeof states,
  candidates: {}, positions: {HYPE: {symbol: "HYPEUSDT", side: "LONG", entryTs: now - 10_000, entryPrice: 10, route: "H48", stop8Verified: true}}, exits: {HYPE: {requested: true, reason: "H48_TIME48"}},
});
assert.equal(exit.HYPE.positionStage, "POSITION_RECONCILED");
assert.equal(exit.HYPE.exitPlan?.orderAuthority, false);
console.log(JSON.stringify({ok: true, runners: STABLE4_RUNNERS, entryPlans: STABLE4_RUNNERS.length, ordersSent: 0}));
