import { strict as assert } from "node:assert";
import { test } from "node:test";
import {
  RUNNER_ORDER_PERMIT_SCHEMA,
  RUNNER_ORDER_PERMIT_ROOT,
  isMissingRunnerBundleActivation,
  validateRunnerOrderPermit,
  type RunnerOrderPermit,
} from "../lib/runner-order-permit";

const SOURCE = "1657e173d250ad58f53e62f7bb0a3428fb405496";
const PLAN = "a".repeat(64);
const KILL = "b".repeat(64);
const NONCE = "c".repeat(64);
const now = 1_800_000_000_000;
const APPROVAL = "5ad3c5a3-0833-4d27-bd05-f057ca434efa";

test("only a missing canonical bundle activation marker can shorten the staged daemon cadence",()=>{
  const marker=RUNNER_ORDER_PERMIT_ROOT+"/bundles/"+PLAN+".active.json";
  const missing=(path:string,code="ENOENT")=>Object.assign(new Error("test"),{path,code});
  assert.equal(isMissingRunnerBundleActivation(missing(marker)),true);
  for(const error of [
    missing(marker,"EACCES"),missing(RUNNER_ORDER_PERMIT_ROOT+"/PENGU_V8/"+PLAN+".json"),
    missing("/var/lib/disdex/shared/kill-switch.json"),missing(marker.replace("/bundles/","/other/")),
    missing(marker.replace(PLAN,"invalid")),new Error("RUNNER_ORDER_PERMIT_BUNDLE_MEMBER_BINDING"),
  ]) assert.equal(isMissingRunnerBundleActivation(error),false);
});

function permit(overrides: Partial<RunnerOrderPermit> = {}): RunnerOrderPermit {
  return {
    schema: RUNNER_ORDER_PERMIT_SCHEMA,
    approvedSha: SOURCE,
    planSha256: PLAN,
    deploymentTarget: "professional-dismanager.net",
    operation: "PENGU_V8_SCOPED_ORDER_ENABLE",
    scope: "PENGU_V8",
    runner: "PENGU_V8",
    policy: "STABLE4_SCOPED_HOLD_BYPASS",
    ordersEnabled: true,
    killSwitchPath: "/var/lib/disdex/shared/kill-switch.json",
    killSwitchSha256: KILL,
    approvalId: APPROVAL,
    approvalNonceSha256: NONCE,
    issuedAt: now - 10_000,
    expiresAt: now + 86_400_000,
    operator: "disdex-runner-scoped-order-enable",
    ordersSent: 0,
    cancelsSent: 0,
    positionChangesSent: 0,
    ...overrides,
  };
}

const hold = {
  active: true,
  action: "HOLD_PROTECTED" as const,
  scope: "GLOBAL" as const,
  operator: "disdex-stable4-formal-owner-hold",
  strategyId: "STABLE4_H48_CUTOVER",
  reason: "STABLE4_RESEARCH_ROLLOUT:e0e4f1d8f22b62e9410188ef6e590a20e31f760f",
};

const context = {
  sourceSha: SOURCE,
  planSha256: PLAN,
  runner: "PENGU_V8" as const,
  scope: "PENGU_V8" as const,
  operation: "PENGU_V8_SCOPED_ORDER_ENABLE" as const,
  approvalId: APPROVAL,
  killSwitchSha256: KILL,
  now,
  killSwitch: hold,
};

test("accepts an exact Runner-scoped permit under the protected GLOBAL HOLD", () => {
  assert.equal(validateRunnerOrderPermit(permit(), context).runner, "PENGU_V8");
});

test("rejects wrong Runner, scope, operation, source, plan, expiry and mutation counters", () => {
  const checks: Array<Partial<RunnerOrderPermit>> = [
    { runner: "V52" },
    { scope: "FULL_PROJECT" },
    { operation: "ALL_RUNNERS_ORDER_ENABLE" },
    { approvedSha: "d".repeat(40) },
    { planSha256: "e".repeat(64) },
    { expiresAt: now },
    { ordersSent: 1 },
  ];
  for (const diff of checks) assert.throws(() => validateRunnerOrderPermit(permit(diff), context));
});

test("rejects inactive, non-GLOBAL, wrong-provenance or changed HOLD", () => {
  for (const killSwitch of [
    { ...hold, active: false },
    { ...hold, scope: "V52_REFERENCE_ONLY" as const },
    { ...hold, action: "FLATTEN_MANAGED" as const },
    { ...hold, strategyId: "OTHER" },
    { ...hold, reason: "OTHER" },
  ]) {
    assert.throws(() => validateRunnerOrderPermit(permit(), { ...context, killSwitch }));
  }
});

test("does not accept the FULL_PROJECT scope or HYPE operation", () => {
  assert.throws(() => validateRunnerOrderPermit(permit({ scope: "FULL_PROJECT" }), context));
  assert.throws(() => validateRunnerOrderPermit(permit({ operation: "HYPE_STABLE4_H48_TIME_ONLY_LIVE" }), context));
});
