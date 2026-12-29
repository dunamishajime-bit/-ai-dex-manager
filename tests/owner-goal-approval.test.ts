import assert from "node:assert/strict";
import crypto from "node:crypto";
import test from "node:test";
import fs from "node:fs";
import { execFileSync } from "node:child_process";
import {
  GOAL_RELEASE_PLAN_SCHEMA,
  GOAL_CI_WORKFLOW,
  GOAL_CI_WORKFLOW_NAME,
  makeOwnerGoal,
  isReusableOwnerGoal,
  assertOwnerGoalCandidate,
} from "../lib/owner-goal-approval";
import { verifyOwnerGoalRelease } from "../lib/server/owner-goal-attestation";

test("formal candidate CI exercises the QAON7 execution and protection contract when present", () => {
  const entry = "lib/disdex-q102-qaon7-entry.ts";
  const asset = "ops/market-data/q102-qaon7-anchored-h1.json.gz";
  const source = "scripts/disdex-quality102-causal-v1-live-runner.ts";
  const routeTest = "tests/quality102-qaon7-live-route.test.ts";
  const connected = fs.existsSync(entry) || fs.existsSync(asset) || fs.existsSync(routeTest)
    || fs.readFileSync(source, "utf8").includes("QUALITY102_QAON7_ENTRY_ENABLED");
  if (!connected) return;
  for (const path of [entry, asset, routeTest]) {
    assert.ok(fs.statSync(path).isFile(), `QAON7 required input missing: ${path}`);
  }
  const output = execFileSync(process.execPath, [
    "--import", "tsx", "--test", routeTest,
    "tests/dd30-q102-qaon7-observation.test.ts",
    "tests/dd30-q102-qaon7-history-runtime.test.ts",
    "tests/quality102-pending-order-recovery.test.ts",
    "tests/quality102-live-scheduling.test.ts",
  ], { encoding: "utf8", timeout: 45_000 });
  const sources = execFileSync(process.platform === "win32" ? "python" : "python3", [
    "-B", "scripts/ops/deploy/stable4_dd30_integrated_source_gate.py",
  ], { encoding: "utf8", timeout: 30_000 });
  assert.match(sources, /STABLE4_DD30_INTEGRATED_SOURCE_OFFLINE_PASS/);
  console.log(output.trim(), "\nQAON7_FORMAL_RUNTIME_CONTRACT=PASS");
});

const GOAL_ID = "11111111-2222-3333-4444-555555555555";
const SHA = "a".repeat(40);
const CI_ID = "1122334455";
const FINGERPRINT_SHA = "b".repeat(40);

const baseGoal = makeOwnerGoal({
  kind: "RESTORE_RUNNER_LIVE",
  operation: "V12_V4_LIVE",
  subject: "V12_V4",
});
const switches = makeOwnerGoal({
  kind: "SWITCH_STRATEGY_LOGIC",
  operation: "V12_V4_LIVE",
  subject: "V12_V4",
  strategyId: "STABLE4",
});
const ROOT_PLAN = "e".repeat(64);
function planFor(goal = baseGoal, sha = SHA, ordersEnabled = false,
                 executionPlanSha256?: string) {
  return {
    schema: GOAL_RELEASE_PLAN_SCHEMA,
    goalFingerprint: goal.fingerprint,
    kind: goal.kind,
    operation: goal.operation,
    scope: goal.scope,
    subject: goal.subject,
    ...(goal.strategyId ? { strategyId: goal.strategyId } : {}),
    target: goal.target,
    sourceBinding: "GITHUB_RUN_HEAD_SHA",
    ...(executionPlanSha256 ? { executionPlanSha256 } : {}),
    ordersEnabled,
    safeguards: {
      failClosed: true,
      signedVenueReconciliation: true,
      protectExistingStops: true,
      noTestOrders: true,
      enforceSharedRisk: true,
      rollbackOnFailure: true,
    },
  };
}

test("Goal fingerprint is stable when implementation SHA and executable plan change", () => {
  assert.equal(baseGoal.fingerprint.length, 64);
  assert.equal(makeOwnerGoal({
    kind: "RESTORE_RUNNER_LIVE", operation: "V12_V4_LIVE", subject: "V12_V4",
  }).fingerprint, baseGoal.fingerprint);
  assert.notEqual(baseGoal.fingerprint, switches.fingerprint);
  assert.equal(isReusableOwnerGoal({
    goal: baseGoal, requested: baseGoal, status: "REDEEMED", approvedAt: 1,
  }), true);
  assert.equal(isReusableOwnerGoal({
    goal: baseGoal, requested: switches, status: "APPROVED", approvedAt: 1,
  }), false);
  assert.equal(isReusableOwnerGoal({
    goal: baseGoal, requested: baseGoal, status: "COMPLETED", approvedAt: 1,
  }), false);
});

test("Goal cannot silently expand the Runner, order authority, strategy, or exceptional HYPE scope", () => {
  assert.throws(() => makeOwnerGoal({
    kind: "RESTORE_RUNNER_LIVE", operation: "V12_V4_LIVE", subject: "FULL_PROJECT",
  }), /GOAL_SCOPE_MISMATCH/);
  assert.throws(() => makeOwnerGoal({
    kind: "SWITCH_STRATEGY_LOGIC", operation: "V12_V4_LIVE", subject: "V12_V4",
  }), /GOAL_STRATEGY_REQUIRED/);
  assert.throws(() => makeOwnerGoal({
    kind: "RESTORE_RUNNER_LIVE", operation: "HYPE_STABLE4_H48_TIME_ONLY_LIVE",
    subject: "HYPE_TREND_LONG",
  }), /GOAL_OPERATION_OUT_OF_SCOPE/);
  const monitorOnly = makeOwnerGoal({
    kind: "RESTORE_RUNNER_LIVE",
    operation: "ALL_RUNNERS_LIVE_RESTORE", subject: "FULL_PROJECT",
  });
  assert.throws(() => assertOwnerGoalCandidate({
    goal: monitorOnly, sha: SHA, planSha256: "f".repeat(64),
    executionPlanSha256: ROOT_PLAN, ordersEnabled: true, plan: planFor(monitorOnly, SHA, true),
  }), /GOAL_ORDER_PERMISSION_ESCALATION/);
});

test("Revised SHA is accepted only when the new plan still matches approved purpose and safeguards", () => {
  const plan = planFor(switches, FINGERPRINT_SHA, true, ROOT_PLAN);
  assert.doesNotThrow(() => assertOwnerGoalCandidate({
    goal: switches, sha: FINGERPRINT_SHA, planSha256: "f".repeat(64),
    executionPlanSha256: ROOT_PLAN, ordersEnabled: true, plan,
  }));
  assert.throws(() => assertOwnerGoalCandidate({
    goal: switches, sha: FINGERPRINT_SHA, planSha256: "f".repeat(64),
    executionPlanSha256: ROOT_PLAN, ordersEnabled: false, plan,
  }), /GOAL_PLAN_OUTSIDE_APPROVED_PURPOSE/);
  // The same plan can be used with another candidate commit only after that
  // new run's head_sha / source tree / plan bytes are independently attested.
  assert.doesNotThrow(() => assertOwnerGoalCandidate({
    goal: switches, sha: SHA, planSha256: "f".repeat(64),
    executionPlanSha256: ROOT_PLAN, ordersEnabled: true, plan,
  }));
  assert.throws(() => assertOwnerGoalCandidate({
    goal: switches, sha: FINGERPRINT_SHA, planSha256: "f".repeat(64),
    executionPlanSha256: ROOT_PLAN, ordersEnabled: true, plan: { ...plan, safeguards: { ...plan.safeguards, protectExistingStops: false } },
  }), /GOAL_REQUIRED_SAFEGUARDS_MISSING/);
  assert.throws(() => assertOwnerGoalCandidate({
    goal: switches, sha: SHA, planSha256: "f".repeat(64),
    ordersEnabled: true, plan,
  }), /GOAL_ROOT_PLAN_REQUIRED_FOR_TRADING/);
  assert.throws(() => assertOwnerGoalCandidate({
    goal: switches, sha: SHA, planSha256: "f".repeat(64),
    executionPlanSha256: "d".repeat(64), ordersEnabled: true, plan,
  }), /GOAL_PLAN_OUTSIDE_APPROVED_PURPOSE/);
});

test("HYPE STOP8 goal is tied to the exact Runner and adopted strategy", () => {
  const input = {
    kind: "SWITCH_STRATEGY_LOGIC", operation: "HYPE_STABLE4_H48_STOP8_LIVE",
    subject: "HYPE_TREND_LONG", strategyId: "H48_R4_RESIDENT_STOP8",
  };
  const goal = makeOwnerGoal(input);
  assert.equal(goal.scope, "HYPE_TREND_LONG");
  assert.equal(goal.ordersEnabled, true);
  assert.doesNotThrow(() => assertOwnerGoalCandidate({
    goal, sha: SHA, planSha256: "f".repeat(64), executionPlanSha256: ROOT_PLAN,
    ordersEnabled: true, plan: planFor(goal, SHA, true, ROOT_PLAN),
  }));
  assert.throws(() => makeOwnerGoal({...input, kind:"RESTORE_RUNNER_LIVE"}), /GOAL_OPERATION_OUT_OF_SCOPE/);
  assert.throws(() => makeOwnerGoal({...input, strategyId:"H48_TIME_ONLY"}), /GOAL_HYPE_STOP8_STRATEGY_MISMATCH/);
  assert.throws(() => makeOwnerGoal({...input, subject:"STABLE4_SCOPED_RUNNERS"}), /GOAL_SCOPE_MISMATCH/);
});

type StubConfig = { good?: boolean; candidate?: string; masterBlob?: string; candidateBlob?: string; corrupted?: boolean; changedPlan?: boolean };
function githubStub(config: StubConfig = {}) {
  const raw = Buffer.from(JSON.stringify(planFor()), "utf8");
  const bytes = config.changedPlan ? Buffer.from("{}", "utf8") : raw;
  const out = {
    planSha: crypto.createHash("sha256").update(raw).digest("hex"),
    fetcher: (async (input: RequestInfo | URL) => {
      const url = String(input);
      let payload: Record<string, unknown>;
      if (url.includes("/actions/runs/")) {
        payload = {
          repository: { full_name: "dunamishajime-bit/-ai-dex-manager" },
          head_sha: config.candidate ?? SHA,
          event: "workflow_dispatch", workflow_id: 123,
          status: "completed", conclusion: config.good === false ? "failure" : "success",
        };
      } else if (url.includes("/actions/workflows/")) {
        payload = { path: GOAL_CI_WORKFLOW, name: GOAL_CI_WORKFLOW_NAME, state: "active" };
      } else if (url.includes("/contents/" + GOAL_CI_WORKFLOW)) {
        payload = {
          sha: url.includes("ref=master") ? (config.masterBlob ?? "workflow-blob")
            : (config.candidateBlob ?? "workflow-blob"),
          type: "file",
        };
      } else if (url.includes("/contents/docs/implementation/goal-campaigns/")) {
        payload = {
          type: "file", encoding: "base64",
          content: bytes.toString("base64"), size: bytes.length,
        };
      } else { return new Response("Not Found", { status: 404 }); }
      return new Response(JSON.stringify(payload), { status: 200 });
    }) as typeof fetch,
  };
  return out;
}

test("Fresh exact-SHA token eligibility comes only from verified immutable workflow + plan", async () => {
  const stub = githubStub();
  await verifyOwnerGoalRelease({
    approvalId: GOAL_ID, goal: baseGoal,
    candidateSha: SHA, planSha256: stub.planSha,
    ordersEnabled: false, ciRunId: CI_ID, fetcher: stub.fetcher,
  });
  const params = {
    approvalId: GOAL_ID, goal: baseGoal, candidateSha: SHA,
    planSha256: stub.planSha, ordersEnabled: false, ciRunId: CI_ID,
  };
  await assert.rejects(verifyOwnerGoalRelease({ ...params, fetcher: githubStub({ good: false }).fetcher }), /GOAL_CI_RUN_NOT_ELIGIBLE/);
  await assert.rejects(verifyOwnerGoalRelease({ ...params, fetcher: githubStub({ candidate: "c".repeat(40) }).fetcher }), /GOAL_CI_RUN_NOT_ELIGIBLE/);
  await assert.rejects(verifyOwnerGoalRelease({ ...params, fetcher: githubStub({ candidateBlob: "untrusted" }).fetcher }), /GOAL_CI_WORKFLOW_MODIFIED/);
  await assert.rejects(verifyOwnerGoalRelease({ ...params, fetcher: githubStub({ changedPlan: true }).fetcher }), /GOAL_PLAN_SHA_MISMATCH/);
});

test("Goal attestation fetches independent evidence concurrently after the CI run gate", async () => {
  const stub = githubStub();
  let active = 0;
  let maxActive = 0;
  let ciVerifiedFirst = false;
  const observed: string[] = [];
  const fetcher = (async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/actions/runs/")) {
      observed.push("ci");
      const response = await stub.fetcher(input);
      ciVerifiedFirst = true;
      return response;
    }
    assert.equal(ciVerifiedFirst, true, "all independent requests must follow the CI run gate");
    active += 1;
    maxActive = Math.max(maxActive, active);
    try {
      await new Promise((resolve) => setTimeout(resolve, 5));
      return await stub.fetcher(input);
    } finally {
      active -= 1;
    }
  }) as typeof fetch;
  await verifyOwnerGoalRelease({
    approvalId: GOAL_ID, goal: baseGoal,
    candidateSha: SHA, planSha256: stub.planSha,
    ordersEnabled: false, ciRunId: CI_ID, fetcher,
  });
  assert.deepEqual(observed, ["ci"]);
  assert.equal(maxActive, 4, "four independent GitHub reads should overlap");
});

test("Legacy redeem rejects goal charter, and only admin OTP can approve the charter", () => {
  const route = fs.readFileSync("app/api/system/deploy-approval/route.ts", "utf8");
  const admin = fs.readFileSync("app/api/admin/deploy-approval/route.ts", "utf8");
  assert.match(route, /GOAL_MUST_USE_CI_ATTESTED_RELEASE_CLAIM/);
  assert.match(route, /if \(operation === HYPE_STOP8_GOAL_OPERATION\) return null/);
  assert.match(route, /verifyOwnerGoalRelease/);
  assert.match(route, /mutateDeploymentApprovalAtomic\(id/);
  assert.match(admin, /if \(current.goal\) assertSameOwnerGoal\(current.goal\)/);
  assert.match(admin, /consumeOtpChallenge/);
  assert.match(admin, /GOAL_REVOKED_BY_OWNER/);
});


test("Goal request Action only publishes a charter and cannot deploy or redeem production authority", () => {
  const workflow = fs.readFileSync(".github/workflows/disdex-owner-goal-approval-request.yml", "utf8");
  assert.match(workflow, /"action": "publish_goal"/);
  assert.match(workflow, /environment:\s*\n\s+name:\s*disdex-production/);
  assert.match(workflow, /body\["goal_id"\] = os\.environ\["GOAL_ID"\]/);
  assert.doesNotMatch(workflow, /\bssh\b|systemctl|disdex_owner_approval\.py verify/);
  assert.doesNotMatch(workflow, /"action": "redeem"/);
  assert.match(workflow, /GOAL_APPROVAL_ID=/);
});


test("Official protected V4 cutover consumes goal once but verifies every new SHA and Root plan", () => {
  const source = fs.readFileSync(".github/workflows/disdex-v4-formal-production-live.yml","utf8");
  assert.match(source, /goal_id:/);
  assert.match(source, /environment:\s*\n\s+name:\s*disdex-production/);
  assert.match(source, /"action":"get_goal_status"/);
  assert.match(source, /"action":"claim_goal_release"/);
  assert.match(source, /"execution_plan_sha256":os\.environ\["ROOT_PLAN"\]/);
  assert.match(source, /"orders_enabled":True/);
  assert.match(source, /goal\["operation"\]=="V12_V4_LIVE"/);
  assert.match(source, /signed\["signedPlanSha256"\]==os\.environ\["ROOT_PLAN"\]/);
  assert.match(source, /"action":"finish_goal_release"/);
  assert.match(source, /--preflight-readonly --read-approval-stdin/);
  assert.match(source, /--execute --read-approval-stdin/);
  assert.match(source, /cat "\$RUNNER_TEMP\/disdex-owner-token" \| ssh/);
  assert.doesNotMatch(source, /echo ["']\$TOKEN["']/);
});

test("Existing certified Runner resume accepts a goal charter without sacrificing scoped restoration", () => {
  const source = fs.readFileSync(".github/workflows/disdex-allrunner-v4-idle-live-resume.yml", "utf8");
  assert.match(source, /goal_id:/);
  assert.match(source, /"action":"claim_goal_release"/);
  assert.match(source, /goal\["operation"\]=="ALL_RUNNERS_LIVE_RESTORE"/);
  assert.match(source, /goal\["ordersEnabled"\] is False/);
  assert.match(source, /"final":False/);
  assert.match(source, /--orders-enabled false/);
  assert.match(source, /environment:\s*\n\s+name:\s*disdex-production/);
});

test("sealed single scope is distinct from legacy, recovery and bundle approvals", () => {
  const args={kind:"SWITCH_STRATEGY_LOGIC",operation:"SEALED_HYPE_STRATEGY_SWITCH",
    subject:"HYPE_TREND_LONG",strategyId:"sealed-"+"a".repeat(64)};
  const goal=makeOwnerGoal(args);
  for(const bad of [{kind:"RESTORE_RUNNER_LIVE"},{subject:"STABLE4_SCOPED_RUNNERS"},
    {strategyId:"H48_R4_RESIDENT_STOP8"},{strategyId:"sealed-1"}])
    assert.throws(()=>makeOwnerGoal({...args,...bad}));
  const plan={...planFor(goal,SHA,true,ROOT_PLAN),sealedRelease:true,preserveAuthority:true,independentCertification:true};
  const check=(p:unknown)=>assertOwnerGoalCandidate({goal,sha:SHA,planSha256:"f".repeat(64),
    executionPlanSha256:ROOT_PLAN,ordersEnabled:true,plan:p});
  check(plan);
  for(const key of ["sealedRelease","preserveAuthority","independentCertification","strategyId","executionPlanSha256"])
    assert.throws(()=>check({...plan,[key]:false}));
});

test("maintenance is bound to existing authority, with no switch or replay across scopes", () => {
  const kind = "RENEW_EXISTING_AUTHORITY", strategyId = "sealed-" + "d".repeat(64);
  const now = test.mock.method(Date, "now", () => Date.parse("2026-12-26T22:00:00Z"));
  try {
    for (const [operation,subject,enabled] of [
      ["HYPE_EXISTING_PERMIT_RENEWAL","HYPE_TREND_LONG",true],
      ["V4_TIME37_LEASE_RENEWAL","V12_V4",false],
    ] as const) {
      const request = {kind,operation,subject,strategyId};
      const goal = makeOwnerGoal(request);
      assert.equal(goal.ordersEnabled,enabled);
      for (const other of ["RESTORE_RUNNER_LIVE","SWITCH_STRATEGY_LOGIC"])
        assert.throws(() => makeOwnerGoal({...request,kind:other}));
      assert.throws(() => makeOwnerGoal({...request,strategyId:""}));
      const plan = {...planFor(goal,SHA,enabled,ROOT_PLAN),maintenanceOnly:true,noRestart:true,
        maintenanceUntil:"2027-06-13T03:00:00Z",preserveAuthority:true,preserveCumulativeDd:true,
        preserveGlobalHold:true,onlyBeforeExpiry:true,independentCertification:true,sealedRelease:true,
        maintenanceExecutorSha256:"1".repeat(64)};
      const input = {goal,sha:SHA,planSha256:"9".repeat(64),executionPlanSha256:ROOT_PLAN,ordersEnabled:enabled,plan};
      assertOwnerGoalCandidate(input);
      for (const key of ["maintenanceOnly","noRestart","preserveAuthority","preserveCumulativeDd",
        "preserveGlobalHold","onlyBeforeExpiry","independentCertification","sealedRelease","maintenanceUntil","maintenanceExecutorSha256"])
        assert.throws(() => assertOwnerGoalCandidate({...input,plan:{...plan,[key]:false}}));
      assert.throws(() => assertOwnerGoalCandidate({...input,ordersEnabled:!enabled}));
      assert.throws(() => assertOwnerGoalCandidate({...input,goal:switches}));
      now.mock.mockImplementationOnce(() => Date.parse("2027-06-13T03:00:00Z"));
      assert.throws(() => assertOwnerGoalCandidate(input),/MAINTENANCE/);
    }
  } finally { now.mock.restore(); }
});

test("sealed recovery is bound to existing authority, with no switch or replay across scopes", () => {
  const kind = "RECOVER_SEALED_STATE", strategyId = "sealed-" + "d".repeat(64);
  const now = test.mock.method(Date, "now", () => Date.parse("2026-12-26T22:00:00Z"));
  try {
    for (const [operation,subject,enabled] of [
      ["SEALED_HYPE_REAUTH","HYPE_TREND_LONG",true],
      ["SEALED_DD_REPAIR","DD_STATE_ONLY",false],
      ["SEALED_V4_SINGLE_SETTLEMENT","V12_V4",false],
      ["SEALED_TIME37_REISSUE","V12_V4",false],
    ] as const) {
      const request = {kind,operation,subject,strategyId};
      const goal = makeOwnerGoal(request);
      assert.equal(goal.ordersEnabled,enabled);
      for (const other of ["RESTORE_RUNNER_LIVE","SWITCH_STRATEGY_LOGIC"])
        assert.throws(() => makeOwnerGoal({...request,kind:other}));
      assert.throws(() => makeOwnerGoal({...request,strategyId:""}));
      const settlement=operation==="SEALED_V4_SINGLE_SETTLEMENT";
      const writer=operation==="SEALED_DD_REPAIR" || settlement;
      const plan = {...planFor(goal,SHA,enabled,ROOT_PLAN),recoveryOnly:true,
        ...(settlement?{settlementCount:1,requireFlat:true,terminalStopVerifiedZero:true,preserveStops:true,
          noCancellation:true,singleUse:true,requireStoppedOwner:true}:{}),...(writer
        ? {exclusiveWriterReplacement:true,writerRollbackRequired:true,noRunnerRestart:true,preserveWriterHistory:true,noOrderAuthority:true}
        : {noRestart:true}),
        maintenanceUntil:"2027-06-13T03:00:00Z",preserveAuthority:true,preserveCumulativeDd:true,
        preserveGlobalHold:true,preservePositions:true,noRiskReset:true,signedBeforeAfter:true,reissueOnlyAfterExpiry:!writer,independentCertification:true,sealedRelease:true,
        recoveryExecutorSha256:"1".repeat(64)};
      const input = {goal,sha:SHA,planSha256:"9".repeat(64),executionPlanSha256:ROOT_PLAN,ordersEnabled:enabled,plan};
      assertOwnerGoalCandidate(input);
      if (settlement) {
        for (const key of ["requireFlat","terminalStopVerifiedZero","preserveStops","noCancellation","singleUse","requireStoppedOwner"])
          assert.throws(()=>assertOwnerGoalCandidate({...input,plan:{...plan,[key]:false}}));
        for (const settlementCount of [true,0,2]) assert.throws(()=>assertOwnerGoalCandidate({...input,plan:{...plan,settlementCount}}));
      }
      if (writer) {
        for(const flag of ["noRunnerRestart","exclusiveWriterReplacement","preserveWriterHistory","noOrderAuthority","writerRollbackRequired"])
          assert.throws(()=>assertOwnerGoalCandidate({...input,plan:{...plan,[flag]:false}}));
      } else assert.throws(()=>assertOwnerGoalCandidate({...input,plan:{...plan,exclusiveWriterReplacement:true}}));
      assert.throws(()=>assertOwnerGoalCandidate({...input,plan:{...plan,reissueOnlyAfterExpiry:!plan.reissueOnlyAfterExpiry}}));
      for (const key of ["recoveryOnly","noRestart","preserveAuthority","preserveCumulativeDd",
        "preserveGlobalHold","preservePositions","noRiskReset","signedBeforeAfter","independentCertification","sealedRelease","maintenanceUntil","recoveryExecutorSha256"])
        assert.throws(() => assertOwnerGoalCandidate({...input,plan:{...plan,[key]:false}}));
      assert.throws(() => assertOwnerGoalCandidate({...input,ordersEnabled:!enabled}));
      assert.throws(() => assertOwnerGoalCandidate({...input,goal:switches}));
      now.mock.mockImplementationOnce(() => Date.parse("2027-06-13T03:00:00Z"));
      assert.throws(() => assertOwnerGoalCandidate(input),/RECOVERY/);
    }
  } finally { now.mock.restore(); }
});
