import crypto from "node:crypto";
import {
  canonicalJson,
  DEPLOY_APPROVAL_OPERATION_POLICY,
  HYPE_STOP8_GOAL_OPERATION, SEALED_HYPE_GOAL,
  type DeploymentApprovalOperation,
  type DeploymentApprovalScope,
} from "@/lib/deploy-approval-token";

/**
 * One Owner OTP authorizes one stable, named objective and an immutable maximum
 * authority envelope. Each individual candidate still needs new exact-SHA
 * CI evidence, a short-lived Ed25519 token and normal production safety gates.
 */
export const GOAL_APPROVAL_SCHEMA = "disdex-owner-purpose-campaign/v1" as const;
export const GOAL_RELEASE_PLAN_SCHEMA = "disdex-owner-purpose-release/v1" as const;
export const GOAL_CI_WORKFLOW = ".github/workflows/disdex-owner-goal-candidate-ci.yml";
export const GOAL_CI_WORKFLOW_NAME = "DisDex Owner Goal Candidate CI";

export type GoalKind = "RESTORE_RUNNER_LIVE" | "SWITCH_STRATEGY_LOGIC" | "RENEW_EXISTING_AUTHORITY" | "RECOVER_SEALED_STATE";
export type GoalApproval = {
  schema: typeof GOAL_APPROVAL_SCHEMA;
  kind: GoalKind;
  operation: DeploymentApprovalOperation;
  scope: DeploymentApprovalScope;
  subject: string;
  strategyId?: string;
  ordersEnabled: boolean;
  target: "professional-dismanager.net";
  safeguardProfile: "FAIL_CLOSED_SIGNED_ROOT_V1";
  fingerprint: string;
};

const RESTORE_OPERATIONS = new Set<DeploymentApprovalOperation>([
  "ALL_RUNNERS_LIVE_RESTORE", "ALL_RUNNERS_ORDER_ENABLE",
  "V12_V4_LIVE", "PENGU_V8_LIVE",
  "V12_V4_SCOPED_ORDER_ENABLE", "PENGU_V8_SCOPED_ORDER_ENABLE",
  "QUALITY102_CAUSAL_V1_SCOPED_ORDER_ENABLE",
  "V52_SCOPED_ORDER_ENABLE", "FET_BRK48_RESIDUAL_SCOPED_ORDER_ENABLE",
  "IDLE_PRIORITY_SHORT_SCOPED_ORDER_ENABLE",
  "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE",
]);
const SWITCH_OPERATIONS = new Set<DeploymentApprovalOperation>([
  "V12_V4_LIVE", "PENGU_V8_LIVE", "V12_V4_SCOPED_ORDER_ENABLE",
  "PENGU_V8_SCOPED_ORDER_ENABLE", "QUALITY102_CAUSAL_V1_SCOPED_ORDER_ENABLE",
  "V52_SCOPED_ORDER_ENABLE", "FET_BRK48_RESIDUAL_SCOPED_ORDER_ENABLE",
  "IDLE_PRIORITY_SHORT_SCOPED_ORDER_ENABLE",
  "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE",
  HYPE_STOP8_GOAL_OPERATION, SEALED_HYPE_GOAL,
]);
const REPAIRS = new Set<DeploymentApprovalOperation>(["SEALED_V4_SINGLE_SETTLEMENT", "SEALED_DD_REPAIR", "SEALED_HYPE_REAUTH", "SEALED_TIME37_REISSUE"]);
const RENEWALS = new Set<DeploymentApprovalOperation>([
  "HYPE_EXISTING_PERMIT_RENEWAL", "V4_TIME37_LEASE_RENEWAL",
]);
const RENEWAL_END = "2027-06-13T03:00:00Z";
const SHA_RE = /^[0-9a-f]{40}$/;
const HASH_RE = /^[0-9a-f]{64}$/;
const SUBJECT_RE = /^[A-Z0-9_]{2,64}$/;
const STRATEGY_RE = /^[A-Za-z0-9_.-]{2,80}$/;

export function makeOwnerGoal(input: {
  kind: string;
  operation: string;
  subject: string;
  strategyId?: string;
}): GoalApproval {
  if (input.kind !== "RESTORE_RUNNER_LIVE" && input.kind !== "SWITCH_STRATEGY_LOGIC" && input.kind !== "RENEW_EXISTING_AUTHORITY" && input.kind !== "RECOVER_SEALED_STATE") {
    throw new Error("GOAL_KIND_UNSUPPORTED");
  }
  if (!Object.prototype.hasOwnProperty.call(DEPLOY_APPROVAL_OPERATION_POLICY, input.operation)) {
    throw new Error("GOAL_OPERATION_UNSUPPORTED");
  }
  const kind = input.kind as GoalKind;
  const operation = input.operation as DeploymentApprovalOperation;
  const policy = DEPLOY_APPROVAL_OPERATION_POLICY[operation];
  const allowed = kind === "RECOVER_SEALED_STATE" ? REPAIRS : kind === "RENEW_EXISTING_AUTHORITY" ? RENEWALS : kind === "RESTORE_RUNNER_LIVE" ? RESTORE_OPERATIONS : SWITCH_OPERATIONS;
  if (!allowed.has(operation)) throw new Error("GOAL_OPERATION_OUT_OF_SCOPE");
  if (!SUBJECT_RE.test(input.subject)) throw new Error("GOAL_SUBJECT_INVALID");
  if (input.subject !== policy.scope) throw new Error("GOAL_SCOPE_MISMATCH");
  const strategyId = String(input.strategyId || "").trim();
  if (operation === HYPE_STOP8_GOAL_OPERATION && strategyId !== "H48_R4_RESIDENT_STOP8") {
    throw new Error("GOAL_HYPE_STOP8_STRATEGY_MISMATCH");
  }
  if ((operation === SEALED_HYPE_GOAL || kind === "RECOVER_SEALED_STATE" || kind === "RENEW_EXISTING_AUTHORITY") && !/^sealed-[0-9a-f]{64}$/.test(strategyId)) {
    throw new Error("GOAL_SEALED_STRATEGY_DIGEST_REQUIRED");
  }
  if (kind === "SWITCH_STRATEGY_LOGIC" && !STRATEGY_RE.test(strategyId)) {
    throw new Error("GOAL_STRATEGY_REQUIRED");
  }
  if (kind === "RESTORE_RUNNER_LIVE" && strategyId) {
    throw new Error("GOAL_STRATEGY_NOT_ALLOWED");
  }
  const base = {
    schema: GOAL_APPROVAL_SCHEMA,
    kind,
    operation,
    scope: policy.scope,
    subject: input.subject,
    ...(strategyId ? { strategyId } : {}),
    ordersEnabled: policy.ordersEnabled,
    target: "professional-dismanager.net" as const,
    safeguardProfile: "FAIL_CLOSED_SIGNED_ROOT_V1" as const,
  };
  const fingerprint = crypto.createHash("sha256").update(canonicalJson(base)).digest("hex");
  return { ...base, fingerprint };
}

export function assertSameOwnerGoal(goal: GoalApproval): void {
  const expected = makeOwnerGoal({
    kind: goal.kind, operation: goal.operation,
    subject: goal.subject, strategyId: goal.strategyId,
  });
  if (canonicalJson(goal) !== canonicalJson(expected)) {
    throw new Error("GOAL_IDENTITY_TAMPERED");
  }
}

export function assertOwnerGoalCandidate(input: {
  goal: GoalApproval;
  sha: string;
  planSha256: string;
  /** Optional canonical Root deployment plan digest. Must be present for trade-capable releases. */
  executionPlanSha256?: string;
  ordersEnabled: boolean;
  plan: unknown;
}): void {
  assertSameOwnerGoal(input.goal);
  if (!SHA_RE.test(input.sha) || !HASH_RE.test(input.planSha256)) {
    throw new Error("GOAL_CANDIDATE_DIGEST_INVALID");
  }
  if (input.executionPlanSha256 !== undefined &&
      !HASH_RE.test(input.executionPlanSha256)) {
    throw new Error("GOAL_EXECUTION_PLAN_DIGEST_INVALID");
  }
  if (input.ordersEnabled && !input.executionPlanSha256) {
    throw new Error("GOAL_ROOT_PLAN_REQUIRED_FOR_TRADING");
  }
  if (typeof input.ordersEnabled !== "boolean" ||
      (input.ordersEnabled && !input.goal.ordersEnabled)) {
    throw new Error("GOAL_ORDER_PERMISSION_ESCALATION");
  }
  const plan = input.plan as Record<string, unknown> | null;
  if (input.goal.kind === "RECOVER_SEALED_STATE") {
    const settlement = input.goal.operation === "SEALED_V4_SINGLE_SETTLEMENT";
    if (settlement && (plan?.settlementCount !== 1 || plan.requireFlat !== true ||
        plan.terminalStopVerifiedZero !== true || plan.preserveStops !== true ||
        plan.noCancellation !== true || plan.singleUse !== true || plan.requireStoppedOwner !== true))
      throw new Error("SEALED_RECOVERY_CONTRACT_REQUIRED");
    const writer = settlement || input.goal.operation === "SEALED_DD_REPAIR";
    if (!input.executionPlanSha256 || plan?.recoveryOnly !== true ||
        plan.maintenanceOnly !== undefined || plan.sealedRelease !== true ||
        plan.preserveAuthority !== true || plan.preserveCumulativeDd !== true ||
        plan.preserveGlobalHold !== true || plan.independentCertification !== true ||
        plan.preservePositions !== true || plan.onlyBeforeExpiry !== undefined ||
        (writer ? (plan.noRestart !== undefined || plan.noRunnerRestart !== true ||
                   plan.exclusiveWriterReplacement !== true || plan.writerRollbackRequired !== true ||
                   plan.preserveWriterHistory !== true || plan.noOrderAuthority !== true)
                : (plan.noRestart !== true || plan.exclusiveWriterReplacement !== undefined)) ||
        plan.signedBeforeAfter !== true || plan.noRiskReset !== true ||
        plan.reissueOnlyAfterExpiry !== !writer ||
        plan.maintenanceUntil !== RENEWAL_END || Date.now() >= Date.parse(RENEWAL_END) ||
        typeof plan.recoveryExecutorSha256 !== "string" || !HASH_RE.test(plan.recoveryExecutorSha256) ||
        input.ordersEnabled !== input.goal.ordersEnabled) throw new Error("SEALED_RECOVERY_CONTRACT_REQUIRED");
  } else if (plan?.recoveryOnly !== undefined) throw new Error("RECOVERY_GOAL_REQUIRED");
  const maintenance = input.goal.kind === "RENEW_EXISTING_AUTHORITY";
  if (maintenance) {
    if (Date.now() >= Date.parse(RENEWAL_END) || plan?.maintenanceUntil !== RENEWAL_END ||
        plan?.maintenanceOnly !== true || plan.sealedRelease !== true || plan.noRestart !== true ||
        plan.independentCertification !== true || plan.preserveAuthority !== true ||
        plan.preserveCumulativeDd !== true || plan.preserveGlobalHold !== true ||
        plan.onlyBeforeExpiry !== true || !input.executionPlanSha256 ||
        typeof plan.maintenanceExecutorSha256 !== "string" || !HASH_RE.test(plan.maintenanceExecutorSha256) ||
        input.ordersEnabled !== input.goal.ordersEnabled) throw new Error("MAINTENANCE_CONTRACT_REQUIRED");
  } else if (plan?.maintenanceOnly !== undefined) {
    throw new Error("MAINTENANCE_GOAL_REQUIRED");
  }
  if (input.goal.operation === SEALED_HYPE_GOAL &&
      (plan?.sealedRelease !== true || !input.executionPlanSha256 || !input.ordersEnabled ||
       plan?.preserveAuthority !== true || plan?.independentCertification !== true)) {
    throw new Error("GOAL_INDEPENDENT_SEALED_RELEASE_REQUIRED");
  }
  if (!plan || typeof plan !== "object" || Array.isArray(plan)) {
    throw new Error("GOAL_PLAN_INVALID");
  }
  if (
    plan.schema !== GOAL_RELEASE_PLAN_SCHEMA ||
    plan.goalFingerprint !== input.goal.fingerprint ||
    plan.kind !== input.goal.kind ||
    plan.operation !== input.goal.operation ||
    plan.scope !== input.goal.scope ||
    plan.subject !== input.goal.subject ||
    (plan.strategyId ?? undefined) !== input.goal.strategyId ||
    // A plan committed *inside* its own release cannot contain that final
    // commit SHA without a circular hash dependency. GitHub run.head_sha and
    // the SHA-addressed contents API independently bind it to the candidate.
    plan.sourceBinding !== "GITHUB_RUN_HEAD_SHA" ||
    (plan.executionPlanSha256 ?? undefined) !== input.executionPlanSha256 ||
    plan.ordersEnabled !== input.ordersEnabled ||
    plan.target !== input.goal.target
  ) {
    throw new Error("GOAL_PLAN_OUTSIDE_APPROVED_PURPOSE");
  }
  const safeguards = plan.safeguards as Record<string, unknown> | undefined;
  if (!safeguards ||
      safeguards.failClosed !== true ||
      safeguards.signedVenueReconciliation !== true ||
      safeguards.protectExistingStops !== true ||
      safeguards.noTestOrders !== true ||
      safeguards.enforceSharedRisk !== true ||
      safeguards.rollbackOnFailure !== true) {
    throw new Error("GOAL_REQUIRED_SAFEGUARDS_MISSING");
  }
}

export function isReusableOwnerGoal(input: {
  approvedAt?: number;
  status: string;
  goal?: GoalApproval;
  requested: GoalApproval;
}): boolean {
  return Boolean(
    input.goal &&
    input.approvedAt &&
    ["APPROVED", "DISPATCHED", "REDEEMED"].includes(input.status) &&
    canonicalJson(input.goal) === canonicalJson(input.requested)
  );
}
