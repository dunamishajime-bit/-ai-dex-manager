import crypto from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { sendEmail } from "@/lib/mail-service";
import {
  getDeploymentApproval,
  mutateDeploymentApprovalAtomic,
  type DeploymentApprovalRecord,
} from "@/lib/server/deploy-approval-store";
import {
  DEPLOY_APPROVAL_OPERATION_POLICY,
  H48_STOP8_APPROVAL_OPERATION,
  isExactH48Stop8ApprovalIdentity,
  issueDeploymentApprovalToken,
  loadDeploymentApprovalPrivateKey,
  type DeploymentApprovalOperation,
} from "@/lib/deploy-approval-token";
import { verifyRequestSession } from "@/lib/server/owner-session";
import { assertSameOwnerGoal } from "@/lib/owner-goal-approval";
import { createOtpChallenge, consumeOtpChallenge } from "@/lib/server/otp-challenge-store";
import { requireSameOriginMutation } from "@/lib/server/request-security";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const DEPLOY_OTP_COOKIE = "disdex_admin_deploy_otp_challenge";
const ADMIN_2FA_RECEIVER = process.env.ADMIN_CONTACT_EMAIL || process.env.GMAIL_USER || "";
const OTP_PEPPER = process.env.DISDEX_DEPLOY_OTP_PEPPER?.trim() || "";
const OPERATOR = "dunamishajime-bit";
const UUID_RE = /^[0-9a-f-]{36}$/i;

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
  const url = new URL("/admin", base);
  for (const [key, value] of Object.entries(params)) {
    if (value) url.searchParams.set(key, value);
  }
  return url;
}

function redirectToAdmin(request: NextRequest, params: Record<string, string>) {
  return NextResponse.redirect(redirectUrl(request, params));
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
  response.cookies.set(DEPLOY_OTP_COOKIE, challengeId, {
    httpOnly: true,
    secure: true,
    sameSite: "strict",
    path: "/",
    maxAge: 5 * 60,
  });
}

function checkedH48GoalFingerprint(record: DeploymentApprovalRecord): string | undefined {
  if (record.operation !== H48_STOP8_APPROVAL_OPERATION &&
      record.goal?.operation !== H48_STOP8_APPROVAL_OPERATION) return undefined;
  if (!record.goal) {
    if (!isExactH48Stop8ApprovalIdentity({
      targetSha: record.targetSha, planSha256: record.planSha256, actor: record.requestActor,
    })) throw new Error("H48_STOP8_REVIEWED_EXACT_PLAN_REQUIRED");
    // H48 execution approval now uses a goal charter; a legacy record cannot
    // become an executable approval merely by acquiring a reviewed source pin.
    throw new Error("H48_STOP8_OWNER_GOAL_REQUIRED");
  }
  assertSameOwnerGoal(record.goal);
  if (record.goal.operation !== H48_STOP8_APPROVAL_OPERATION ||
      record.operation !== record.goal.operation || record.scope !== record.goal.scope ||
      record.ordersEnabled !== record.goal.ordersEnabled || record.requestActor !== OPERATOR ||
      record.targetSha !== "0".repeat(40) || record.planSha256 !== record.goal.fingerprint) {
    throw new Error("H48_STOP8_OWNER_GOAL_CONTEXT_INVALID");
  }
  return record.goal.fingerprint;
}

export async function POST(request: NextRequest) {
  try {
    requireSameOriginMutation(request);
    verifyRequestSession(request, ["ADMIN"]);
  } catch {
    return NextResponse.json({ ok: false, error: "Authentication required." }, { status: 403 });
  }

  const formData = await request.formData();
  const intent = String(formData.get("intent") || "");
  const requestId = String(formData.get("requestId") || "").trim();
  if (!UUID_RE.test(requestId)) {
    return redirectToAdmin(request, { error: "承認リクエストIDが不正です" });
  }

  const record = await getDeploymentApproval(requestId);
  if (!record) return redirectToAdmin(request, { error: "承認リクエストが見つかりません" });
  if (record.requestExpiresAt < Date.now() && ["PENDING", "OTP_SENT"].includes(record.status)) {
    await mutateDeploymentApprovalAtomic(record.id, (current) => {
      if (!current) throw new Error("APPROVAL_NOT_FOUND");
      return { next: { ...current, status: "EXPIRED", lastError: "request expired" }, result: null };
    });
    return redirectToAdmin(request, { error: "承認リクエストの有効期限が切れています" });
  }

  if (intent === "revoke-goal") {
    if (!record.goal || !["APPROVED", "DISPATCHED", "REDEEMED"].includes(record.status)) {
      return redirectToAdmin(request, { error: "取消可能な目的承認がありません" });
    }
    await mutateDeploymentApprovalAtomic(record.id, (current) => {
      if (!current?.goal || !["APPROVED", "DISPATCHED", "REDEEMED"].includes(current.status)) {
        throw new Error("GOAL_NOT_REVOCABLE");
      }
      return { next: { ...current, status: "FAILED", lastError: "GOAL_REVOKED_BY_OWNER" }, result: null };
    });
    return redirectToAdmin(request, { message: "目的単位の承認を取り消しました" });
  }

  let h48GoalFingerprint: string | undefined;
  try {
    h48GoalFingerprint = checkedH48GoalFingerprint(record);
  } catch (error) {
    const reason = error instanceof Error &&
      error.message === "H48_STOP8_REVIEWED_EXACT_PLAN_REQUIRED"
      ? error.message : "H48_STOP8_OWNER_GOAL_CONTEXT_INVALID";
    return redirectToAdmin(request, { error: reason });
  }
  if (intent === "request-otp") {
    if (!ADMIN_2FA_RECEIVER || !OTP_PEPPER) {
      return redirectToAdmin(request, { error: "承認OTPのserver-side設定が未完了です" });
    }
    if (!["PENDING", "OTP_SENT"].includes(record.status)) {
      return redirectToAdmin(request, { error: "このリクエストはOTP送信対象ではありません" });
    }
    if (record.otpSentAt && Date.now() - record.otpSentAt < 30_000) {
      return redirectToAdmin(request, { deployStep: "code", error: "30秒後に再送できます" });
    }

    const code = String(crypto.randomInt(100000, 1000000));
    const now = Date.now();
    const sent = await sendEmail(
      ADMIN_2FA_RECEIVER,
      "DisDex Production LIVE 承認コード",
      "承認コード: " + code + "\n有効期限: 5分\n\n" +
        (record.goal
          ? "目的: " + record.goal.kind + "\n対象: " + record.goal.subject +
            "\n対象ロジック: " + (record.goal.strategyId ?? "変更なし") +
            "\n注文許可上限: " + String(record.goal.ordersEnabled) +
            "\n目的Fingerprint: " + record.goal.fingerprint +
            "\n対象コードのSHA変更は別途CI照合・署名後に実行"
          : (record.operation === H48_STOP8_APPROVAL_OPERATION
              ? "H48 STOP8 証明書発行専用（注文許可なし）\n" : "")
            + "SHA: " + record.targetSha + "\nPlan SHA-256: " + record.planSha256),
    );
    if (!sent.success || sent.simulated) {
      return redirectToAdmin(request, { error: "実メールによる承認コード送信を確認できませんでした" });
    }

    const subject = "admin-deploy:" + record.id + (h48GoalFingerprint ? ":" + h48GoalFingerprint : "");
    const challenge = await createOtpChallenge({
      purpose: "DEPLOY_APPROVAL",
      subject,
      codeHash: otpHash(subject, code),
      now,
      expiresAt: now + 5 * 60 * 1000,
      maxAttempts: 5,
    });
    await mutateDeploymentApprovalAtomic(record.id, (current) => {
      if (!current || !["PENDING", "OTP_SENT"].includes(current.status)) {
        throw new Error("APPROVAL_NOT_OTP_ELIGIBLE");
      }
      if (checkedH48GoalFingerprint(current) !== h48GoalFingerprint) {
        throw new Error("H48_STOP8_OWNER_GOAL_CHANGED");
      }
      return {
        next: {
          ...current,
          status: "OTP_SENT",
          otpSentAt: now,
          otpHash: undefined,
          otpExpiresAt: undefined,
          otpAttemptsRemaining: undefined,
          lastError: undefined,
        },
        result: null,
      };
    });
    const response = redirectToAdmin(request, { deployStep: "code", message: "LIVE承認コードをメール送信しました" });
    setChallengeCookie(response, challenge.id);
    return response;
  }

  if (intent === "verify-otp") {
    if (!OTP_PEPPER) return redirectToAdmin(request, { error: "承認OTP秘密値が未設定です" });
    const challengeId = request.cookies.get(DEPLOY_OTP_COOKIE)?.value || "";
    const code = String(formData.get("approvalCode") || "").trim();
    if (!challengeId || !/^\d{6}$/.test(code)) {
      const response = redirectToAdmin(request, { error: "承認challengeが無効です。再送してください" });
      response.cookies.delete(DEPLOY_OTP_COOKIE);
      return response;
    }
    const subject = "admin-deploy:" + record.id + (h48GoalFingerprint ? ":" + h48GoalFingerprint : "");
    const consumed = await consumeOtpChallenge({
      id: challengeId,
      codeHash: otpHash(subject, code),
      purpose: "DEPLOY_APPROVAL",
      subject,
    });
    if (!consumed.ok) {
      const response = redirectToAdmin(request, {
        deployStep: consumed.reason === "INVALID_CODE" ? "code" : "",
        error: consumed.reason === "INVALID_CODE"
          ? "承認コードが違います。残り" + String(consumed.remainingAttempts ?? 0) + "回"
          : "承認challengeが失効または使用済みです",
      });
      if (consumed.reason !== "INVALID_CODE") response.cookies.delete(DEPLOY_OTP_COOKIE);
      return response;
    }

    try {
      await mutateDeploymentApprovalAtomic(record.id, (current) => {
        if (!current || current.status !== "OTP_SENT") throw new Error("APPROVAL_NOT_OTP_SENT");
        if (current.requestExpiresAt < Date.now()) throw new Error("APPROVAL_EXPIRED");
        const operation = (current.operation ?? "V12_V4_LIVE") as DeploymentApprovalOperation;
        const policy = DEPLOY_APPROVAL_OPERATION_POLICY[operation];
        if (!policy) throw new Error("APPROVAL_OPERATION_UNSUPPORTED");
        if (current.scope !== policy.scope || current.ordersEnabled !== policy.ordersEnabled) {
          throw new Error("APPROVAL_OPERATION_POLICY_MISMATCH");
        }
        if (checkedH48GoalFingerprint(current) !== h48GoalFingerprint) {
          throw new Error("H48_STOP8_OWNER_GOAL_CHANGED");
        }
        // The charter is not an executable release. Sign only CI-attested
        // exact candidates through claim_goal_release.
        if (current.goal) assertSameOwnerGoal(current.goal);
        const issued = current.goal ? null : issueDeploymentApprovalToken({
          targetSha: current.targetSha,
          planSha256: current.planSha256,
          operator: OPERATOR,
          privateKey: loadDeploymentApprovalPrivateKey(),
          scope: policy.scope,
          ordersEnabled: policy.ordersEnabled,
          ttlSeconds: 300,
        });
        return {
          next: {
            ...current,
            status: "APPROVED",
            approvedAt: Date.now(),
            approvalToken: issued?.token,
            approvalTokenExpiresAt: issued?.payload.expiresAt,
            approverIpHash: ipFingerprint(request),
            otpHash: undefined,
            otpExpiresAt: undefined,
            otpAttemptsRemaining: undefined,
            lastError: undefined,
          },
          result: null,
        };
      });
      const response = redirectToAdmin(request, { message: record.goal
        ? "目的を承認しました。候補SHAの実行にはCI・短期署名が必要です"
        : "本人認証が完了しました。署名済み承認証明を発行しました" });
      response.cookies.delete(DEPLOY_OTP_COOKIE);
      return response;
    } catch {
      return redirectToAdmin(request, { error: "署名済み承認証明の発行に失敗しました" });
    }
  }

  return redirectToAdmin(request, { error: "未対応の承認操作です" });
}
