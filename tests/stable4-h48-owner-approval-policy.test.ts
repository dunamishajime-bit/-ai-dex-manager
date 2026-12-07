import { strict as assert } from "node:assert";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import {
  DEPLOY_APPROVAL_OPERATION_POLICY,
  STABLE4_H48_TIME_ONLY_APPROVAL,
  isExactStable4H48OwnerApprovalRequest,
  H48_STOP8_APPROVAL_OPERATION,
  isExactH48Stop8ApprovalIdentity,
  isExactH48Stop8ApprovalRequest,
} from "../lib/deploy-approval-token";
import { makeOwnerGoal, assertSameOwnerGoal } from "../lib/owner-goal-approval";

const p = STABLE4_H48_TIME_ONLY_APPROVAL;
const valid = {
  targetSha: p.targetSha,
  planSha256: p.planSha256,
  h48Policy: p.policy,
  actor: "dunamishajime-bit",
};

test("STABLE4 H48 only permits exact Owner, source, plan and policy", () => {
  assert.equal(isExactStable4H48OwnerApprovalRequest(valid), true);
  for (const diff of [
    { targetSha: "a".repeat(40) },
    { planSha256: "f".repeat(64) },
    { h48Policy: "HYPE_SHA_RESTORE" },
    { actor: "not-owner" },
    { targetSha: null },
    { planSha256: null },
    { h48Policy: null },
    { actor: null },
  ]) {
    assert.equal(isExactStable4H48OwnerApprovalRequest({ ...valid, ...diff }), false);
  }
});

test("STABLE4 H48 has explicit no-resident-STOP exception and reviewed gross bounds", () => {
  const operation = DEPLOY_APPROVAL_OPERATION_POLICY.HYPE_STABLE4_H48_TIME_ONLY_LIVE;
  assert.equal(operation.scope, p.scope);
  assert.equal(operation.ordersEnabled, true);
  assert.match(operation.label, /H48/);
  assert.match(operation.label, /常駐STOP/);
  assert.equal(p.residentStopRequired, false);
  assert.equal(p.residentTakeProfitRequired, false);
  assert.deepEqual(p.approvedGross, { crypto: 3, stock: 4, total: 4.25, hype: 1.5 });
});

test("Owner-triggered GitHub workflow is exact, isolated and non-trading", () => {
  const workflow = readFileSync(".github/workflows/disdex-v4-hp-approval-request.yml", "utf8");
  assert.match(workflow, /github\.actor == 'dunamishajime-bit'/);
  assert.match(workflow, /github\.event\.issue\.number == 317/);
  assert.ok(workflow.includes(p.targetSha));
  assert.ok(workflow.includes(p.planSha256));
  assert.ok(workflow.includes("POLICY=H48_TIME_ONLY"));
  assert.ok(workflow.includes("STABLE4_H48_EXACT_SOURCE_AND_POLICY_PLAN_REQUIRED"));
  assert.ok(workflow.includes("APPROVAL_REQUEST_PUBLISHED_VIA_API=TRUE"));
  assert.ok(workflow.includes("TRADING_MUTATION=0"));
});

test("HP risk disclosure describes time-only exit and does not override holds", () => {
  const ui = readFileSync("app/production-approval/page.tsx", "utf8");
  assert.ok(ui.includes("HYPE_STABLE4_H48_TIME_ONLY_LIVE"));
  assert.ok(ui.includes("常駐STOP注文・常駐TP注文を要求しません"));
  assert.ok(ui.includes("GLOBAL HOLD"));
  assert.ok(ui.includes("SHAまたはPlanが一致しません"));
});


test("STOP8 operation is distinct and refuses every unregistered plan", () => {
  assert.notEqual(H48_STOP8_APPROVAL_OPERATION, "HYPE_STABLE4_H48_TIME_ONLY_LIVE");
  assert.equal(DEPLOY_APPROVAL_OPERATION_POLICY[H48_STOP8_APPROVAL_OPERATION].scope, "HYPE_TREND_LONG");
  for (const input of [valid, {...valid,h48Policy:"H48_R4_RESIDENT_STOP8"}, {
    targetSha:"a".repeat(40),planSha256:"b".repeat(64),actor:"dunamishajime-bit",h48Policy:"H48_R4_RESIDENT_STOP8"
  }]) {
    assert.equal(isExactH48Stop8ApprovalRequest(input), false);
    assert.equal(isExactH48Stop8ApprovalIdentity(input), false);
  }
});
test("canonical STOP8 Owner goal is not a legacy exact-plan approval", () => {
  const goal = makeOwnerGoal({
    kind: "SWITCH_STRATEGY_LOGIC",
    operation: H48_STOP8_APPROVAL_OPERATION,
    subject: "HYPE_TREND_LONG",
    strategyId: "H48_R4_RESIDENT_STOP8",
  });
  assert.doesNotThrow(() => assertSameOwnerGoal(goal));
  assert.equal(goal.operation, H48_STOP8_APPROVAL_OPERATION);
  assert.equal(goal.ordersEnabled, true);
  const goalIdentity = {
    targetSha: "0".repeat(40),
    planSha256: goal.fingerprint,
    actor: "dunamishajime-bit",
    h48Policy: "H48_R4_RESIDENT_STOP8",
  };
  assert.equal(isExactH48Stop8ApprovalRequest(goalIdentity), false);
  assert.equal(isExactH48Stop8ApprovalIdentity(goalIdentity), false);
});

// Admin goal validation, OTP binding, both CAS boundaries and zero signing are
// exercised through the real route in hype-h48-gpt05-owner-goal-route.test.mjs.
test("STOP8 legacy resolver and exact guards precede publish and redeem effects", () => {
  const system = readFileSync("app/api/system/deploy-approval/route.ts", "utf8");
  const resolverStart = system.indexOf("function resolveOperation(");
  const resolverEnd = system.indexOf("function recordOperation(", resolverStart);
  assert.ok(resolverStart >= 0, "operation resolver must exist");
  assert.ok(resolverEnd > resolverStart, "operation resolver boundary must exist");
  assert.match(system.slice(resolverStart, resolverEnd),
    /if\s*\(operation\s*===\s*HYPE_STOP8_GOAL_OPERATION\)\s*return null;/);

  const publishStart = system.indexOf('if (body?.action === "publish")');
  const redeemStart = system.indexOf('if (body?.action === "redeem")');
  assert.ok(publishStart >= 0, "publish branch must exist");
  assert.ok(redeemStart > publishStart, "redeem branch must follow publish");
  const publish = system.slice(publishStart, redeemStart);
  const redeem = system.slice(redeemStart);
  const assertBefore = (source: string, guard: string, action: string) => {
    const guardAt = source.indexOf(guard);
    const actionAt = source.indexOf(action);
    assert.ok(guardAt >= 0, "missing guard: " + guard);
    assert.ok(actionAt >= 0, "missing guarded action: " + action);
    assert.ok(guardAt < actionAt, "guard must precede the guarded action");
  };
  assertBefore(publish, "const operation = resolveOperation(",
    "const record = await createPendingDeploymentApproval({");
  assertBefore(publish, "!isExactH48Stop8ApprovalRequest({",
    "const record = await createPendingDeploymentApproval({");
  assertBefore(redeem, "const requestedOperation = resolveOperation(",
    "mutateDeploymentApprovalAtomic(approvalId,");
  assertBefore(redeem,
    "!isExactH48Stop8ApprovalIdentity({targetSha,planSha256,actor:record.requestActor})",
    "const issueTransportToken = () => issueDeploymentApprovalToken({");
});
