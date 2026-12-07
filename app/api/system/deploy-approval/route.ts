import crypto from "crypto";
import { NextRequest, NextResponse } from "next/server";
import {
  createPendingDeploymentApproval,
  createPendingOwnerGoal,
  getDeploymentApproval,
  sanitizeDeploymentApproval,
  mutateDeploymentApprovalAtomic,
} from "@/lib/server/deploy-approval-store";
import {
  DEPLOY_APPROVAL_OPERATION_POLICY,
  HYPE_STOP8_GOAL_OPERATION,
  isExactStable4H48OwnerApprovalRequest,
  H48_STOP8_APPROVAL_OPERATION,
  isExactH48Stop8ApprovalIdentity,
  isExactH48Stop8ApprovalRequest,
  type DeploymentApprovalOperation,
  issueDeploymentApprovalToken,
  loadDeploymentApprovalPrivateKey,
} from "@/lib/deploy-approval-token";

import {
  ALL_RUNNERS_LIVE_TASK,
  ALL_RUNNERS_LIVE_PLAN_SHA256,
  ALL_RUNNER_TASK_STEPS,
  allRunnerStepPlanSha256,
  isAllRunnerTaskStep,
  validateAllRunnerTaskClaim,
} from "@/lib/deploy-all-runners-task";
import {
  STABLE4_RUNNER_BUNDLE_OPERATION,
  STABLE4_RUNNER_BUNDLE_PLAN_SHA256,
  STABLE4_RUNNER_BUNDLE_SOURCE_SHA,
} from "@/lib/stable4-runner-bundle";

import {
  makeOwnerGoal, assertSameOwnerGoal,
} from "@/lib/owner-goal-approval";
import { verifyOwnerGoalRelease } from "@/lib/server/owner-goal-attestation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const SHA_RE = /^[0-9a-f]{40}$/;
const PLAN_RE = /^[0-9a-f]{64}$/;
const RUN_ID_RE = /^[0-9]{1,20}$/;
const UUID_RE = /^[0-9a-f-]{36}$/i;
// Monitor-only repairs can require several bounded GitHub Actions attempts.
// Keep the Owner's exact immutable approval reusable for one day after it was
// approved, while leaving every order-enabled operation one-run-only.
const MONITOR_ONLY_RETRY_WINDOW_MS = 24 * 60 * 60 * 1000;

function safeEqual(a: string, b: string) {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && crypto.timingSafeEqual(left, right);
}

function authorize(request: NextRequest) {
  const expected = process.env.DISDEX_HP_APPROVAL_BRIDGE_SECRET?.trim() || "";
  if (!expected) return { ok: false as const, status: 503, error: "approval bridge is not configured" };
  const auth = request.headers.get("authorization") || "";
  const provided = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!provided || !safeEqual(provided, expected)) {
    return { ok: false as const, status: 401, error: "unauthorized" };
  }
  return { ok: true as const };
}

function resolveOperation(value: unknown, legacyScope?: unknown): DeploymentApprovalOperation | null {
  const operation = String(value || "").trim();
  if (operation === HYPE_STOP8_GOAL_OPERATION) return null;
  if (operation in DEPLOY_APPROVAL_OPERATION_POLICY) {
    return operation as DeploymentApprovalOperation;
  }
  if (!operation && String(legacyScope || "").trim() === "V12_V4") return "V12_V4_LIVE";
  return null;
}

function recordOperation(record: { operation?: DeploymentApprovalOperation; scope: string }) {
  return record.operation ?? (record.scope === "V12_V4" ? "V12_V4_LIVE" : null);
}

export async function POST(request: NextRequest) {
  const auth = authorize(request);
  if (!auth.ok) return NextResponse.json({ ok: false, error: auth.error }, { status: auth.status });

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ ok: false, error: "invalid JSON" }, { status: 400 });
  }


  // Goal-level Owner consent is independent of source SHA. A changed SHA or
  // plan requires independently verified CI and a fresh *exact* signed child
  // token, not a new HP OTP if the approved purpose/envelope is unchanged.
  if (body?.action === "publish_goal") {
    try {
      const actor = String(body.actor || "").trim();
      if (actor !== "dunamishajime-bit") throw new Error("GOAL_OWNER_INVALID");
      const goal = makeOwnerGoal({
        kind: String(body.kind || ""),
        operation: String(body.operation || ""),
        subject: String(body.subject || ""),
        strategyId: String(body.strategy_id || ""),
      });
      const record = await createPendingOwnerGoal({
        goal, actor,
        existingGoalId: body.goal_id ? String(body.goal_id) : undefined,
      });
      return NextResponse.json({ ok: true, approval: sanitizeDeploymentApproval(record) }, { status: 201 });
    } catch (error) {
      return NextResponse.json({
        ok: false, error: error instanceof Error ? error.message : "GOAL_PUBLISH_FAILED",
      }, { status: 409 });
    }
  }

  // Codex/Actions checks this first instead of publishing duplicate requests.
  if (body?.action === "get_goal_status") {
    const id = String(body.goal_id || "").trim();
    if (!UUID_RE.test(id)) {
      return NextResponse.json({ ok: false, error: "GOAL_ID_INVALID" }, { status: 400 });
    }
    const record = await getDeploymentApproval(id);
    if (!record?.goal) {
      return NextResponse.json({ ok: false, error: "GOAL_NOT_FOUND" }, { status: 404 });
    }
    return NextResponse.json({ ok: true, approval: sanitizeDeploymentApproval(record) });
  }

  if (body?.action === "claim_goal_release") {
    const id = String(body.goal_id || "").trim();
    const runId = String(body.run_id || "").trim();
    const candidateSha = String(body.target_sha || "").trim();
    const planSha256 = String(body.plan_sha256 || "").trim();
    const executionPlanSha256 = body.execution_plan_sha256 == null
      ? undefined : String(body.execution_plan_sha256).trim();
    const ciRunId = String(body.ci_run_id || "").trim();
    // Explicit child permission: false is valid under a parent that permits
    // orders; true is NOT valid under a monitor-only parent.
    const ordersEnabled = body.orders_enabled;
    if (!UUID_RE.test(id) || !RUN_ID_RE.test(runId) ||
        !RUN_ID_RE.test(ciRunId) || !SHA_RE.test(candidateSha) ||
        !PLAN_RE.test(planSha256) ||
        (executionPlanSha256 !== undefined && !PLAN_RE.test(executionPlanSha256)) ||
        (ordersEnabled === true && !executionPlanSha256) ||
        typeof ordersEnabled !== "boolean") {
      return NextResponse.json({ ok: false, error: "GOAL_CLAIM_INVALID" }, { status: 400 });
    }
    try {
      const snapshot = await getDeploymentApproval(id);
      if (!snapshot?.goal || !snapshot.approvedAt ||
          !["APPROVED", "DISPATCHED", "REDEEMED"].includes(snapshot.status)) {
        throw new Error("GOAL_NOT_APPROVED");
      }
      assertSameOwnerGoal(snapshot.goal);
      // No request-controlled exception or self-reported 'ci_passed' flag:
      // query GitHub's authenticated API and verify the plan at this SHA.
      await verifyOwnerGoalRelease({
        approvalId: id, goal: snapshot.goal, candidateSha,
        planSha256, executionPlanSha256, ordersEnabled, ciRunId,
      });
      const answer = await mutateDeploymentApprovalAtomic(id, (record) => {
        if (!record?.goal || !record.approvedAt ||
            !["APPROVED", "DISPATCHED", "REDEEMED"].includes(record.status) ||
            record.goal.fingerprint !== snapshot.goal!.fingerprint) {
          throw new Error("GOAL_CHANGED_SINCE_CI_CHECK");
        }
        assertSameOwnerGoal(record.goal);
        if (ordersEnabled && !record.goal.ordersEnabled) {
          throw new Error("GOAL_ORDER_PERMISSION_ESCALATION");
        }
        const now = Date.now();
        if (record.goalActiveClaim &&
            now - record.goalActiveClaim.claimedAt < 30 * 60 * 1000) {
          if (record.goalActiveClaim.runId !== runId) {
            throw new Error("GOAL_DIFFERENT_RUN_IN_PROGRESS");
          }
          if (record.goalActiveClaim.candidateSha !== candidateSha ||
              record.goalActiveClaim.planSha256 !== planSha256 ||
              record.goalActiveClaim.ordersEnabled !== ordersEnabled) {
            throw new Error("GOAL_ACTIVE_CANDIDATE_MISMATCH");
          }
        }
        const issued = issueDeploymentApprovalToken({
          targetSha: candidateSha,
          planSha256: executionPlanSha256 ?? planSha256,
          scope: record.goal.scope,
          ordersEnabled, operator: "dunamishajime-bit",
          privateKey: loadDeploymentApprovalPrivateKey(), ttlSeconds: 300,
        });
        const claim = {
          runId, candidateSha, planSha256, ordersEnabled,
          ciRunId, claimedAt: now,
        };
        return {
          next: {
            ...record, status: "DISPATCHED" as const,
            goalActiveClaim: claim,
            goalClaimCount: (record.goalClaimCount ?? 0) + 1,
            goalClaimHistory: [...(record.goalClaimHistory ?? []), claim].slice(-50),
          },
          result: {
            ok: true, token: issued.token,
            tokenExpiresAt: issued.payload.expiresAt,
            goalId: record.id, goalFingerprint: record.goal.fingerprint,
            candidateSha, planSha256,
            signedPlanSha256: executionPlanSha256 ?? planSha256,
            ordersEnabled, runId, ciRunId,
          },
        };
      });
      return NextResponse.json(answer);
    } catch (error) {
      return NextResponse.json({
        ok: false, error: error instanceof Error ? error.message : "GOAL_CLAIM_BLOCKED",
      }, { status: 409 });
    }
  }

  if (body?.action === "finish_goal_release") {
    const id = String(body.goal_id || "").trim();
    const runId = String(body.run_id || "").trim();
    const outcome = String(body.outcome || "").trim();
    const final = body.final === true;
    if (!UUID_RE.test(id) || !RUN_ID_RE.test(runId) ||
        !["success", "failure"].includes(outcome) ||
        (final && outcome !== "success")) {
      return NextResponse.json({ ok: false, error: "GOAL_FINISH_INVALID" }, { status: 400 });
    }
    try {
      const answer = await mutateDeploymentApprovalAtomic(id, (record) => {
        if (!record?.goal || record.status !== "DISPATCHED" ||
            record.goalActiveClaim?.runId !== runId) {
          throw new Error("GOAL_RUN_NOT_OWNER");
        }
        const now = Date.now();
        const history = (record.goalClaimHistory ?? []).map((claim) =>
          claim.runId === runId && !claim.finishedAt
            ? { ...claim, finishedAt: now, outcome: outcome as "success" | "failure" }
            : claim);
        return {
          next: {
            ...record,
            status: final ? "COMPLETED" as const : "APPROVED" as const,
            completedAt: final ? now : record.completedAt,
            goalActiveClaim: undefined,
            goalClaimHistory: history,
            lastError: outcome === "failure" ? "candidate failed; goal remains approved" : undefined,
          },
          result: { ok: true, goalId: record.id, status: final ? "COMPLETED" : "APPROVED" },
        };
      });
      return NextResponse.json(answer);
    } catch (error) {
      return NextResponse.json({
        ok: false, error: error instanceof Error ? error.message : "GOAL_FINISH_BLOCKED",
      }, { status: 409 });
    }
  }

  if (body?.action === "publish_task") {
    const targetSha = String(body.target_sha || "").trim();
    const actor = String(body.actor || "").trim();
    if (targetSha !== ALL_RUNNERS_LIVE_TASK.baselineSha || actor !== "dunamishajime-bit") {
      return NextResponse.json({ ok: false, error: "task baseline or owner mismatch" }, { status: 409 });
    }
    const record = await createPendingDeploymentApproval({
      targetSha,
      planSha256: ALL_RUNNERS_LIVE_PLAN_SHA256,
      scope: "FULL_PROJECT",
      operation: "ALL_RUNNERS_LIVE_RESTORE",
      ordersEnabled: false,
      requestActor: actor,
      requestCommentId: String(body.comment_id || "").slice(0, 32),
    });
    return NextResponse.json(
      { ok: true, approval: sanitizeDeploymentApproval(record) },
      { status: 201 },
    );
  }

  if (body?.action === "claim_task_step") {
    const id = String(body.task_id || "").trim();
    const stepName = String(body.step || "").trim();
    const targetSha = String(body.target_sha || "").trim();
    const planSha256 = isAllRunnerTaskStep(stepName)
      ? (body.plan_sha256 == null ? allRunnerStepPlanSha256(stepName) : String(body.plan_sha256).trim())
      : "";
    const runId = String(body.run_id || "").trim();
    if (!UUID_RE.test(id) || !RUN_ID_RE.test(runId) || !isAllRunnerTaskStep(stepName) ||
        !SHA_RE.test(targetSha) || !PLAN_RE.test(planSha256)) {
      return NextResponse.json({ ok: false, error: "invalid task claim" }, { status: 400 });
    }
    try {
      const response = await mutateDeploymentApprovalAtomic(id, (record) => {
        const now = Date.now();
        const step = ALL_RUNNER_TASK_STEPS[stepName];
        if (!record || !validateAllRunnerTaskClaim({
          taskOperation: record.operation,
          taskScope: record.scope,
          taskTargetSha: record.targetSha,
          taskPlanSha256: record.planSha256,
          taskOrdersEnabled: record.ordersEnabled,
          step: stepName,
          stepTargetSha: targetSha,
          stepPlanSha256: planSha256,
          stepOrdersEnabled: step.ordersEnabled,
        })) throw new Error("TASK_OR_STAGE_IDENTITY_MISMATCH");
        if (!record.approvedAt || !record.taskApprovedExpiresAt ||
            record.taskApprovedExpiresAt !== record.approvedAt + ALL_RUNNERS_LIVE_TASK.maxAgeMs ||
            now >= record.taskApprovedExpiresAt)
          throw new Error("TASK_APPROVAL_WINDOW_EXPIRED");
        if (record.status !== "APPROVED") throw new Error("TASK_NOT_AVAILABLE_FOR_NEW_STAGE");
        if (record.taskActiveClaim) throw new Error("TASK_STAGE_ALREADY_IN_PROGRESS");
        if (!Number.isSafeInteger(record.taskClaimCount) ||
            (record.taskClaimCount ?? 0) >= ALL_RUNNERS_LIVE_TASK.maxClaims ||
            record.taskMaxClaims !== ALL_RUNNERS_LIVE_TASK.maxClaims)
          throw new Error("TASK_STAGE_ATTEMPT_LIMIT_REACHED");
        const { token, payload } = issueDeploymentApprovalToken({
          targetSha: step.targetSha,
          planSha256,
          scope: step.scope,
          ordersEnabled: step.ordersEnabled,
          operator: "dunamishajime-bit",
          privateKey: loadDeploymentApprovalPrivateKey(),
          ttlSeconds: 300,
        });
        const claim = { step: stepName, runId, claimedAt: now };
        return {
          next: {
            ...record,
            status: "DISPATCHED",
            taskClaimCount: (record.taskClaimCount ?? 0) + 1,
            taskActiveClaim: claim,
            taskClaimHistory: [...(record.taskClaimHistory ?? []), claim].slice(-40),
          },
          result: { ok: true, token, tokenExpiresAt: payload.expiresAt,
                    taskId: id, step: stepName, scope: step.scope,
                    ordersEnabled: step.ordersEnabled, planSha256, runId,
                    taskExpiresAt: record.taskApprovedExpiresAt },
        };
      });
      return NextResponse.json(response);
    } catch (error) {
      return NextResponse.json({
        ok: false, error: error instanceof Error ? error.message : "task claim rejected",
      }, { status: 409 });
    }
  }

  if (body?.action === "finish_task_step") {
    const id = String(body.task_id || "").trim();
    const step = String(body.step || "").trim();
    const runId = String(body.run_id || "").trim();
    const outcome = String(body.outcome || "").trim();
    if (!UUID_RE.test(id) || !RUN_ID_RE.test(runId) || !isAllRunnerTaskStep(step) ||
        !["success", "failure"].includes(outcome)) {
      return NextResponse.json({ ok: false, error: "invalid task completion" }, { status: 400 });
    }
    try {
      const response = await mutateDeploymentApprovalAtomic(id, (record) => {
        if (!record || record.operation !== "ALL_RUNNERS_LIVE_RESTORE" ||
            record.status !== "DISPATCHED" || record.taskActiveClaim?.runId !== runId ||
            record.taskActiveClaim.step !== step) throw new Error("TASK_STAGE_NOT_OWNED_BY_RUN");
        const now = Date.now();
        const claims = (record.taskClaimHistory ?? []).map((claim) =>
          claim.runId === runId && claim.step === step && !claim.finishedAt
            ? { ...claim, finishedAt: now, outcome: outcome as "success" | "failure" }
            : claim);
        const completedSteps = new Set(
          claims.filter((claim) => claim.outcome === "success").map((claim) => claim.step));
        const isFinal = outcome === "success" && step === "FINAL_ALL_RUNNERS_AUDIT";
        if (isFinal && Object.keys(ALL_RUNNER_TASK_STEPS).some((name) => !completedSteps.has(name))) {
          throw new Error("TASK_CANNOT_COMPLETE_WITH_UNVERIFIED_RUNNERS");
        }
        return {
          next: {
            ...record,
            status: isFinal ? "COMPLETED" : "APPROVED",
            completedAt: isFinal ? now : undefined,
            taskActiveClaim: undefined,
            taskClaimHistory: claims,
            lastError: outcome === "failure" ? "stage failed; task remains bounded and retryable" : undefined,
          },
          result: { ok: true, status: isFinal ? "COMPLETED" : "APPROVED",
                    taskExpiresAt: record.taskApprovedExpiresAt, remainingClaims:
                    ALL_RUNNERS_LIVE_TASK.maxClaims - (record.taskClaimCount ?? 0) },
        };
      });
      return NextResponse.json(response);
    } catch (error) {
      return NextResponse.json({
        ok: false, error: error instanceof Error ? error.message : "task completion rejected",
      }, { status: 409 });
    }
  }

  if (body?.action === "publish") {
    const targetSha = String(body.target_sha || "").trim();
    const planSha256 = String(body.plan_sha256 || "").trim();
    const actor = String(body.actor || "").trim();
    const commentId = body.comment_id == null ? undefined : String(body.comment_id);
    const operation = resolveOperation(body.operation, body.scope);

    if (
      !operation ||
      !SHA_RE.test(targetSha) ||
      !PLAN_RE.test(planSha256) ||
      !/^[A-Za-z0-9-]{1,39}$/.test(actor)
    ) {
      return NextResponse.json({ ok: false, error: "invalid production approval request" }, { status: 400 });
    }

    const policy = DEPLOY_APPROVAL_OPERATION_POLICY[operation];
    // The no-resident-STOP H48 economic exception is never a generic HYPE restore.
    if (operation === "HYPE_STABLE4_H48_TIME_ONLY_LIVE" &&
        !isExactStable4H48OwnerApprovalRequest({
          targetSha, planSha256, h48Policy: body.h48_policy, actor,
        })) {
      return NextResponse.json({ ok: false, error: "STABLE4 H48 exact policy, SHA or plan mismatch" }, { status: 409 });
    }
    if (operation === H48_STOP8_APPROVAL_OPERATION &&
        !isExactH48Stop8ApprovalRequest({targetSha, planSha256, actor, h48Policy: body.h48_policy})) {
      return NextResponse.json({ok:false,error:"H48_STOP8_REVIEWED_EXACT_PLAN_REQUIRED"}, {status:409});
    }
    if (operation === STABLE4_RUNNER_BUNDLE_OPERATION &&
        (targetSha !== STABLE4_RUNNER_BUNDLE_SOURCE_SHA || planSha256 !== STABLE4_RUNNER_BUNDLE_PLAN_SHA256)) {
      return NextResponse.json({ ok: false, error: "STABLE4 runner bundle exact source or manifest mismatch" }, { status: 409 });
    }
    const requestedScope = body.scope == null ? policy.scope : String(body.scope).trim();
    if (body.orders_enabled != null && typeof body.orders_enabled !== "boolean") {
      return NextResponse.json({ ok: false, error: "orders_enabled must be boolean" }, { status: 400 });
    }
    const requestedOrdersEnabled =
      body.orders_enabled == null ? policy.ordersEnabled : body.orders_enabled;
    if (requestedScope !== policy.scope || requestedOrdersEnabled !== policy.ordersEnabled) {
      return NextResponse.json({ ok: false, error: "operation policy mismatch" }, { status: 409 });
    }

    const record = await createPendingDeploymentApproval({
      targetSha,
      planSha256,
      scope: policy.scope,
      operation,
      ordersEnabled: policy.ordersEnabled,
      requestActor: actor,
      requestCommentId: commentId,
    });
    return NextResponse.json(
      { ok: true, approval: sanitizeDeploymentApproval(record) },
      { status: 201 },
    );
  }

  if (body?.action === "redeem") {
    const approvalId = String(body.approval_id || "").trim();
    const targetSha = String(body.target_sha || "").trim();
    const planSha256 = String(body.plan_sha256 || "").trim();
    const runId = String(body.run_id || "").trim();
    const requestedOperation = resolveOperation(body.operation, body.scope);

    if (
      !UUID_RE.test(approvalId) ||
      !SHA_RE.test(targetSha) ||
      !PLAN_RE.test(planSha256) ||
      !RUN_ID_RE.test(runId) ||
      !requestedOperation
    ) {
      return NextResponse.json({ ok: false, error: "invalid redemption request" }, { status: 400 });
    }

    try {
      const response = await mutateDeploymentApprovalAtomic(approvalId, (record) => {
        if (!record) throw new Error("APPROVAL_NOT_FOUND");
        if (record.goal) {
          throw new Error("GOAL_MUST_USE_CI_ATTESTED_RELEASE_CLAIM");
        }
        if (record.operation === "ALL_RUNNERS_LIVE_RESTORE") {
          throw new Error("TASK_APPROVAL_MUST_USE_SCOPED_STAGE_CLAIMS");
        }

        const operation = recordOperation(record);
        const policy = DEPLOY_APPROVAL_OPERATION_POLICY[requestedOperation];
        if (
          operation !== requestedOperation ||
          record.targetSha !== targetSha ||
          record.planSha256 !== planSha256 ||
          record.scope !== policy.scope ||
          (record.ordersEnabled ?? true) !== policy.ordersEnabled
        ) {
          throw new Error("APPROVAL_IDENTITY_MISMATCH");
        }

        if (requestedOperation === H48_STOP8_APPROVAL_OPERATION &&
            !isExactH48Stop8ApprovalIdentity({targetSha,planSha256,actor:record.requestActor})) {
          throw new Error("H48_STOP8_REVIEWED_EXACT_PLAN_REQUIRED");
        }
        const issueTransportToken = () => issueDeploymentApprovalToken({
          targetSha: record.targetSha,
          planSha256: record.planSha256,
          operator: "dunamishajime-bit",
          privateKey: loadDeploymentApprovalPrivateKey(),
          scope: policy.scope,
          ordersEnabled: policy.ordersEnabled,
          ttlSeconds: 300,
        });

        if (record.status === "REDEEMED") {
          if (!record.approvedAt) throw new Error("APPROVAL_NOT_REDEEMABLE");
          // MONITOR_ONLY_APPROVAL_RETRY: an exact, orders-disabled monitor
          // refresh may retry after a failed Root preflight without asking the
          // Owner to repeat OTP approval. Order-enable and LIVE operations
          // remain bound to their original one-time GitHub run ID.
          const monitorOnlyRetry =
            requestedOperation === "ALL_RUNNERS_MONITOR_REFRESH" &&
            operation === "ALL_RUNNERS_MONITOR_REFRESH" &&
            record.ordersEnabled === false &&
            Date.now() < record.approvedAt + MONITOR_ONLY_RETRY_WINDOW_MS;
          if (record.redeemedByRunId !== runId && !monitorOnlyRetry) {
            throw new Error("APPROVAL_ALREADY_REDEEMED");
          }
          const sameRun = record.redeemedByRunId === runId;
          const nowSeconds = Math.floor(Date.now() / 1000);
          // A different allowed monitor-only run requires a fresh signed
          // transport token even when the old token has not yet expired.
          // Reusing its nonce can fail the Root one-time replay guard.
          if (sameRun && record.approvalToken && (record.approvalTokenExpiresAt ?? 0) > nowSeconds + 10) {
            return {
              result: {
                ok: true,
                token: record.approvalToken,
                approval: sanitizeDeploymentApproval(record),
                replay: true,
              },
            };
          }

          // A failed/retried GitHub attempt keeps the same run ID. The owner's
          // immutable approval remains valid; only refresh the expired transport
          // credential. A different run ID is still rejected above.
          const refreshed = issueTransportToken();
          const next = {
            ...record,
            approvalToken: refreshed.token,
            approvalTokenExpiresAt: refreshed.payload.expiresAt,
            redeemedAt: Date.now(),
            redeemedByRunId: runId,
          };
          return {
            next,
            result: {
              ok: true,
              token: refreshed.token,
              approval: sanitizeDeploymentApproval(next),
              replay: false,
            },
          };
        }

        if (!["APPROVED", "DISPATCHED"].includes(record.status) || !record.approvedAt) {
          throw new Error("APPROVAL_NOT_REDEEMABLE");
        }

        // The owner's approval is durable for this exact immutable identity.
        // The 300-second token is only a transport credential; refresh it at
        // redemption instead of forcing the owner to repeat OTP approval.
        const issued = issueTransportToken();

        const next = {
          ...record,
          status: "REDEEMED" as const,
          approvalToken: issued.token,
          approvalTokenExpiresAt: issued.payload.expiresAt,
          redeemedAt: Date.now(),
          redeemedByRunId: runId,
        };
        return {
          next,
          result: {
            ok: true,
            token: issued.token,
            approval: sanitizeDeploymentApproval(next),
            replay: false,
          },
        };
      });
      return NextResponse.json(response);
    } catch (error) {
      const message = error instanceof Error ? error.message : "approval redemption rejected";
      const status = message === "APPROVAL_NOT_FOUND" ? 404 : 409;
      return NextResponse.json({ ok: false, error: message }, { status });
    }
  }

  return NextResponse.json({ ok: false, error: "unsupported action" }, { status: 400 });
}
