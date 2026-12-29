import crypto from "node:crypto";
import { ALL_RUNNERS_LIVE_TASK } from "@/lib/deploy-all-runners-task";
import { NextRequest, NextResponse } from "next/server";
import { sendEmail } from "@/lib/mail-service";
import {
  getDeploymentApproval,
  mutateDeploymentApprovalAtomic,
} from "@/lib/server/deploy-approval-store";
import {
  DEPLOY_APPROVAL_OPERATION_POLICY,
  issueDeploymentApprovalToken,
  loadDeploymentApprovalPrivateKey,
  type DeploymentApprovalOperation,
} from "@/lib/deploy-approval-token";
import { verifyRequestSession } from "@/lib/server/owner-session";
import { assertSameOwnerGoal } from "@/lib/owner-goal-approval";
import { createOtpChallenge, consumeOtpChallenge, getActiveOtpChallenge } from "@/lib/server/otp-challenge-store";
import { requireSameOriginMutation } from "@/lib/server/request-security";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const APPROVAL_OTP_COOKIE = "disdex_production_otp_challenge";
const APPROVAL_RECEIVER = process.env.ADMIN_CONTACT_EMAIL || process.env.GMAIL_USER || "";
const OTP_PEPPER = process.env.DISDEX_DEPLOY_OTP_PEPPER?.trim() || "";
const OPERATOR = "dunamishajime-bit";
const UUID_RE = /^[0-9a-f-]{36}$/i;

function resolveRecordOperation(record: { operation?: DeploymentApprovalOperation; scope: string }) {
  const operation = record.operation ?? (record.scope === "V12_V4" ? "V12_V4_LIVE" : null);
  if (!operation || !(operation in DEPLOY_APPROVAL_OPERATION_POLICY)) {
    throw new Error("unsupported approval operation");
  }
  return operation as DeploymentApprovalOperation;
}

function redirectUrl(request: NextRequest, params: Record<string, string>) {
  const forwardedHost = request.headers.get("x-forwarded-host");
  const forwardedProto = request.headers.get("x-forwarded-proto");
  const envBase = process.env.NEXT_PUBLIC_APP_URL;
  const base =
    forwardedHost && forwardedProto
      ? forwardedProto + "://" + forwardedHost
      : envBase && !/localhost|127\.0\.0\.1/.test(envBase)
        ? envBase
        : request.nextUrl.origin;
  const url = new URL("/production-approval", base);
  for (const [key, value] of Object.entries(params)) {
    if (value) url.searchParams.set(key, value);
  }
  return url;
}

function redirectToApproval(request: NextRequest, params: Record<string, string>) {
  return NextResponse.redirect(redirectUrl(request, params), 303);
}

function otpHash(subject: string, code: string) {
  if (!OTP_PEPPER) throw new Error("DISDEX_DEPLOY_OTP_PEPPER is not configured");
  return crypto.createHmac("sha256", OTP_PEPPER).update(subject + ":" + code).digest("hex");
}

function ipFingerprint(request: NextRequest) {
  if (!OTP_PEPPER) return "";
  const raw = (request.headers.get("x-forwarded-for") || request.headers.get("x-real-ip") || "")
    .split(",")[0]
    .trim();
  if (!raw) return "";
  return crypto.createHmac("sha256", OTP_PEPPER).update(raw).digest("hex");
}

function setChallengeCookie(response: NextResponse, challengeId: string) {
  response.cookies.set(APPROVAL_OTP_COOKIE, challengeId, {
    httpOnly: true,
    secure: true,
    sameSite: "strict",
    path: "/",
    maxAge: 5 * 60,
  });
}

export async function POST(request: NextRequest) {
  let session;
  try {
    requireSameOriginMutation(request);
    session = verifyRequestSession(request, ["USER", "ADMIN"]);
  } catch {
    return NextResponse.json({ ok: false, error: "Authentication required." }, { status: 403 });
  }

  const formData = await request.formData();
  const intent = String(formData.get("intent") || "");
  const requestId = String(formData.get("requestId") || "").trim();
  if (!UUID_RE.test(requestId)) {
    return redirectToApproval(request, { error: "承認リクエストIDが不正です" });
  }

  const record = await getDeploymentApproval(requestId);
  if (!record) return redirectToApproval(request, { error: "承認リクエストが見つかりません" });
  if (record.requestExpiresAt <= Date.now() && ["PENDING", "OTP_SENT"].includes(record.status)) {
    await mutateDeploymentApprovalAtomic(record.id, (current) => {
      if (!current || !["PENDING", "OTP_SENT"].includes(current.status) || current.requestExpiresAt > Date.now()) return { result: null };
      return { next: { ...current, status: "EXPIRED", lastError: "request expired" }, result: null };
    });
    return redirectToApproval(request, { error: "承認リクエストの有効期限が切れています" });
  }

  if (intent === "cancel") {
    if (!["PENDING", "OTP_SENT"].includes(record.status)) {
      return redirectToApproval(request, { error: "このリクエストは取消対象ではありません" });
    }
    try {
      await mutateDeploymentApprovalAtomic(record.id, (current) => {
        if (!current || !["PENDING", "OTP_SENT"].includes(current.status)) {
          throw new Error("APPROVAL_NOT_CANCELABLE");
        }
        return {
          next: {
            ...current,
            status: "FAILED",
            lastError: "OWNER_CANCELLED",
            otpHash: undefined,
            otpSentAt: undefined,
            otpExpiresAt: undefined,
            otpAttemptsRemaining: undefined,
          },
          result: null,
        };
      });
    } catch {
      return redirectToApproval(request, { error: "現在の承認申請は取消できません" });
    }
    const response = redirectToApproval(request, {
      message: "現在の承認申請を取り消しました。新しい申請は正式経路から発行できます",
    });
    response.cookies.delete(APPROVAL_OTP_COOKIE);
    return response;
  }

  if (intent === "request-otp") {
    if (!APPROVAL_RECEIVER || !OTP_PEPPER) {
      return redirectToApproval(request, { error: "承認OTPのserver-side設定が未完了です" });
    }
    if (!["PENDING", "OTP_SENT"].includes(record.status)) {
      return redirectToApproval(request, { error: "このリクエストはOTP送信対象ではありません" });
    }
    if (record.otpSentAt && Date.now() - record.otpSentAt < 30_000) {
      return redirectToApproval(request, { error: "30秒後に再送できます" });
    }

    const operation = resolveRecordOperation(record);
    const policy = DEPLOY_APPROVAL_OPERATION_POLICY[operation];
    if (record.scope !== policy.scope || (record.ordersEnabled ?? true) !== policy.ordersEnabled) {
      return redirectToApproval(request, { error: "承認対象の操作ポリシーが一致しません" });
    }

    const code = String(crypto.randomInt(100000, 1000000));
    const now = Date.now();
    // Serialize clicks before contacting the mailer. Abandoned sends expire after the cooldown.
    const reserved = await mutateDeploymentApprovalAtomic(record.id, (current) => {
      if (!current || !["PENDING", "OTP_SENT"].includes(current.status) ||
          current.requestExpiresAt <= Date.now() || current.otpSentAt !== record.otpSentAt ||
          current.planSha256 !== record.planSha256 || current.targetSha !== record.targetSha ||
          current.scope !== record.scope || current.operation !== record.operation ||
          current.ordersEnabled !== record.ordersEnabled ||
          now - Math.max(current.otpSentAt ?? 0, current.otpDispatchStartedAt ?? 0) < 30_000) {
        return { result: false };
      }
      return { next: { ...current, otpDispatchStartedAt: now }, result: true };
    });
    if (!reserved) return redirectToApproval(request, { error: "申請の状態を確認し、送信から30秒以上あけてください" });
    const sent = await sendEmail(
      APPROVAL_RECEIVER,
      "DisDex Production 操作承認コード",
      "承認コード: " + code
        + "\n有効期限: 5分"
        + "\n\n対象: " + policy.label
        + "\nScope: " + policy.scope
        + "\n注文権限: " + (policy.ordersEnabled ? "有効" : "無効")
        + "\nSHA: " + record.targetSha
        + "\nPlan/Context SHA-256: " + record.planSha256,
    );
    if (!sent.success || sent.simulated) {
      return redirectToApproval(request, { error: "実メールによる承認コード送信を確認できませんでした" });
    }

    const subject = "production:" + session.subject + ":" + record.id;
    const challenge = await createOtpChallenge({
      purpose: "DEPLOY_APPROVAL",
      subject,
      codeHash: otpHash(subject, code),
      now,
      expiresAt: now + 5 * 60 * 1000,
      maxAttempts: 5,
    });
    const committed = await mutateDeploymentApprovalAtomic(record.id, (current) => {
      if (!current || !["PENDING", "OTP_SENT"].includes(current.status) ||
          current.requestExpiresAt <= Date.now() || current.otpDispatchStartedAt !== now ||
          current.otpSentAt !== record.otpSentAt || challenge.expiresAt <= Date.now()) {
        return { result: false };
      }
      return {
        next: {
          ...current,
          status: "OTP_SENT",
          otpSentAt: now,
          otpDispatchStartedAt: undefined,
          otpHash: undefined,
          otpExpiresAt: undefined,
          otpAttemptsRemaining: undefined,
          lastError: undefined,
        },
        result: true,
      };
    });
    if (!committed) return redirectToApproval(request, { error: "送信中に申請が変更されました。現在の状態を確認してください" });
    const response = redirectToApproval(request, { message: "承認コードを送信しました。この画面で最新のコードを入力してください" });
    setChallengeCookie(response, challenge.id);
    return response;
  }

  if (intent === "verify-otp") {
    if (!OTP_PEPPER) return redirectToApproval(request, { error: "承認OTP秘密値が未設定です" });
    const challengeId = request.cookies.get(APPROVAL_OTP_COOKIE)?.value || "";
    const code = String(formData.get("approvalCode") || "").trim();
    if (!/^\d{6}$/.test(code)) {
      return redirectToApproval(request, { error: "半角数字6桁で入力してください" });
    }

    const subject = "production:" + session.subject + ":" + record.id;
    const active = getActiveOtpChallenge(challengeId, "DEPLOY_APPROVAL");
    if (record.status !== "OTP_SENT" || !active || active.subject !== subject ||
        active.createdAt !== record.otpSentAt) {
      return redirectToApproval(request, { error: "このブラウザで使えるコードがありません。同じ申請から再送してください" });
    }
    const consumed = await consumeOtpChallenge({
      id: challengeId,
      codeHash: otpHash(subject, code),
      purpose: "DEPLOY_APPROVAL",
      subject,
    });
    if (!consumed.ok) {
      const response = redirectToApproval(request, {
        error: consumed.reason === "INVALID_CODE"
          ? "承認コードが違います。残り" + String(consumed.remainingAttempts ?? 0) + "回"
          : "承認challengeが失効または使用済みです",
      });
      if (consumed.reason !== "INVALID_CODE") response.cookies.delete(APPROVAL_OTP_COOKIE);
      return response;
    }

    try {
      await mutateDeploymentApprovalAtomic(record.id, (current) => {
        if (!current || current.status !== "OTP_SENT") throw new Error("APPROVAL_NOT_OTP_SENT");
        if (current.requestExpiresAt <= Date.now() || consumed.challenge.expiresAt <= Date.now() ||
            current.otpSentAt !== consumed.challenge.createdAt ||
            current.planSha256 !== record.planSha256 || current.targetSha !== record.targetSha ||
            current.operation !== record.operation || current.scope !== record.scope ||
            current.ordersEnabled !== record.ordersEnabled) throw new Error("APPROVAL_CHANGED_OR_EXPIRED");
        const operation = resolveRecordOperation(current);
        const policy = DEPLOY_APPROVAL_OPERATION_POLICY[operation];
        if (current.scope !== policy.scope || (current.ordersEnabled ?? true) !== policy.ordersEnabled) {
          throw new Error("APPROVAL_OPERATION_POLICY_MISMATCH");
        }

        if (current.goal) {
          assertSameOwnerGoal(current.goal);
          if (current.goal.operation !== operation || current.goal.scope !== current.scope ||
              current.goal.ordersEnabled !== current.ordersEnabled ||
              current.goal.fingerprint !== current.planSha256 || current.targetSha !== "0".repeat(40)) {
            throw new Error("APPROVAL_GOAL_MISMATCH");
          }
        } else if (current.targetSha === "0".repeat(40)) {
          throw new Error("APPROVAL_GOAL_MISSING");
        }
        const issued = current.goal ? null : issueDeploymentApprovalToken({
          targetSha: current.targetSha,
          planSha256: current.planSha256,
          operator: OPERATOR,
          privateKey: loadDeploymentApprovalPrivateKey(),
          scope: policy.scope,
          ordersEnabled: policy.ordersEnabled,
          ttlSeconds: 300,
        });
        const approvedAt = Date.now();
        return {
          next: {
            ...current,
            status: "APPROVED",
            approvedAt,
            approvalToken: issued?.token,
            approvalTokenExpiresAt: issued?.payload.expiresAt,
            approverIpHash: ipFingerprint(request),
            otpHash: undefined,
            otpExpiresAt: undefined,
            otpAttemptsRemaining: undefined,
            ...(operation === "ALL_RUNNERS_LIVE_RESTORE" ? {
              taskApprovedExpiresAt: approvedAt + ALL_RUNNERS_LIVE_TASK.maxAgeMs,
              taskMaxClaims: ALL_RUNNERS_LIVE_TASK.maxClaims,
              taskClaimCount: 0,
              taskClaimHistory: [],
            } : {}),
            lastError: undefined,
          },
          result: null,
        };
      });
      const response = redirectToApproval(request, {
        message: record.goal ? "目的を承認しました。個別の実行にはCIと署名の照合が必要です" : resolveRecordOperation(record) === "ALL_RUNNERS_LIVE_RESTORE"
          ? "全Runner LIVE復旧作業を承認しました。登録済み工程のみ有効期間内で継続できます。"
          : "本人認証が完了しました。署名済み承認証明を発行しました",
      });
      response.cookies.delete(APPROVAL_OTP_COOKIE);
      return response;
    } catch {
      return redirectToApproval(request, { error: "承認を確定できませんでした。申請の状態を確認してください" });
    }
  }

  return redirectToApproval(request, { error: "未対応の承認操作です" });
}

