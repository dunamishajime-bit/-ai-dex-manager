import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import ts from "typescript";
import "tsx/cjs";

const require = createRequire(import.meta.url);
const { NextRequest } = require("next/server");
const { makeOwnerGoal } = require("../lib/owner-goal-approval.ts");
const otp = require("../lib/server/otp-challenge-store.ts");
const realPolicy = require("../lib/deploy-approval-token.ts");
const cookie = "disdex_production_otp_challenge";
const url = "https://example.invalid/api/production-approval";
const goal = makeOwnerGoal({
  kind: "RECOVER_SEALED_STATE", operation: "SEALED_V4_SINGLE_SETTLEMENT",
  subject: "V12_V4", strategyId: "sealed-" + "a".repeat(64),
});

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "approval-resend-"));
  const old = process.env.DISDEX_OTP_CHALLENGE_STORE_PATH;
  process.env.DISDEX_OTP_CHALLENGE_STORE_PATH = path.join(dir, "test.json");
  t.after(() => {
    if (old == null) delete process.env.DISDEX_OTP_CHALLENGE_STORE_PATH;
    else process.env.DISDEX_OTP_CHALLENGE_STORE_PATH = old;
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const row = {
    id: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", goal, operation: goal.operation, scope: goal.scope,
    ordersEnabled: false, planSha256: goal.fingerprint, targetSha: "0".repeat(40),
    status: "PENDING", requestExpiresAt: Date.now() + 3600000,
  };
  const out = [];
  const controls = { subject: "owner", delivered: true, signed: 0 };
  const store = {
    getDeploymentApproval: async () => ({ ...row }),
    getDeploymentApprovalInbox: async () => ({ pending: [row], history: [] }),
    mutateDeploymentApprovalAtomic: async (_, mutate) => {
      const { result, next } = mutate({ ...row });
      if (next) Object.assign(row, next);
      return result;
    },
  };
  const modules = {
    "next/server": require("next/server"),
    "node:crypto": require("node:crypto"),
    "@/lib/server/otp-challenge-store": otp,
    "@/lib/server/deploy-approval-store": store,
    "@/lib/server/request-security": { requireSameOriginMutation() {} },
    "@/lib/server/owner-session": { verifyRequestSession: () => ({ subject: controls.subject }) },
    "@/lib/owner-goal-approval": require("../lib/owner-goal-approval.ts"),
    "@/lib/deploy-all-runners-task": {},
    "@/lib/deploy-approval-token": {
      ...realPolicy, loadDeploymentApprovalPrivateKey: () => "fixture",
      issueDeploymentApprovalToken: () => { controls.signed++; return {token:"fixture",payload:{expiresAt:1}}; },
    },
    "@/lib/mail-service": { sendEmail: async (_, __, message) => {
      out.push(message.match(/\b\d{6}\b/)[0]);
      return { success: controls.delivered, simulated: false };
    } },
  };
  const js = ts.transpileModule(fs.readFileSync("app/api/production-approval/route.ts", "utf8"),
    { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } });
  const exports = {};
  new Function("exports","require","process", js.outputText)(exports, name => {
    if (!(name in modules)) throw new Error(name);
    return modules[name];
  }, { env: { ADMIN_CONTACT_EMAIL: "test@example.invalid", DISDEX_DEPLOY_OTP_PEPPER: "test-only" } });
  async function post(intent, id = "", code = "") {
    const res = await exports.POST(new NextRequest(url, {
      method: "POST", headers: id ? { cookie: cookie + "=" + id } : {},
      body: new URLSearchParams({ intent, requestId: row.id, approvalCode: code }),
    }));
    assert.equal(res.status, 303);
    return res.cookies.get(cookie)?.value;
  }
  t.mock.timers.enable({ apis: ["Date"], now: Date.now() });
  return { row, out, controls, send: () => post("request-otp"), verify: (id, c) => post("verify-otp", id, c) };
}

test("lost response and resend retain the request and accept only the latest browser challenge", async t => {
  const { row, out, controls, send, verify } = fixture(t);
  const first = await send();
  await verify("", out[0]);
  assert.equal(otp.getActiveOtpChallenge(first, "DEPLOY_APPROVAL").attemptsRemaining, 5);
  await send();
  assert.equal(out.length, 1);
  t.mock.timers.tick(31000);
  const second = await send();
  assert.notEqual(first, second);
  await verify(first, out[0]);
  assert.equal(row.status, "OTP_SENT");
  controls.subject = "other";
  await verify(second, out[1]);
  controls.subject = "owner";
  await verify(second, "12");
  assert.equal(otp.getActiveOtpChallenge(second, "DEPLOY_APPROVAL").attemptsRemaining, 5);
  await verify(second, out[1]);
  assert.equal(row.status, "APPROVED");
  assert.equal(row.ordersEnabled, false);
  assert.equal(row.approvalToken, undefined);
  assert.equal(controls.signed, 0);
  assert.equal(otp.getActiveOtpChallenge(second, "DEPLOY_APPROVAL"), null);
  const approved = row.approvedAt;
  await verify(second, out[1]);
  assert.equal(row.approvedAt, approved);
});

test("double-click, expired challenge and five failures cannot approve", async t => {
  const { row, out, send, verify } = fixture(t);
  const ids = await Promise.all([send(), send()]);
  assert.equal(out.length, 1);
  t.mock.timers.tick(300001);
  await verify(ids.find(Boolean), out[0]);
  const id = await send();
  for (let i = 0; i < 5; i++) await verify(id, "000000");
  await verify(id, out[1]);
  assert.equal(row.status, "OTP_SENT");
  assert.equal(otp.getActiveOtpChallenge(id, "DEPLOY_APPROVAL"), null);
});

test("failed delivery and changed goal fail closed", async t => {
  const { row, controls, out, send, verify } = fixture(t);
  controls.delivered = false;
  assert.equal(await send(), undefined);
  assert.equal(row.status, "PENDING");
  controls.delivered = true;
  t.mock.timers.tick(31000);
  const id = await send();
  row.planSha256 = "0".repeat(64);
  await verify(id, out[1]);
  assert.equal(row.status, "OTP_SENT");
  assert.equal(controls.signed, 0);
});

test("the owner can resend in place even without a cookie and sees no stale code form", () => {
  const page = fs.readFileSync("app/production-approval/page.tsx", "utf8");
  assert.match(page, /status === "OTP_SENT" && !canVerify/);
  assert.match(page, /status === "OTP_SENT" && canVerify/);
  assert.match(page, /active\.createdAt === deployApproval\.otpSentAt/);
  assert.match(page, /承認コードを再送/);
});
