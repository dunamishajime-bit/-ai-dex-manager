import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import vm from "node:vm";
import ts from "typescript";

// Exercise the checked-in routes and goal validator. Only external effects and
// persistence are replaced; no reviewed pins, signatures, or real OTPs exist.
const req = createRequire(import.meta.url);
const crypto = req("node:crypto");
const next = req("next/server");
const ADMIN_ROUTE = "app/api/admin/deploy-approval/route.ts";
const SYSTEM_ROUTE = "app/api/system/deploy-approval/route.ts";
const ID = "11111111-1111-4111-8111-111111111111";
const OPERATION = "HYPE_STABLE4_H48_STOP8_LIVE";
const OWNER = "dunamishajime-bit";
const ZERO_SHA = "0".repeat(40);
const EXACT_SHA = "a".repeat(40);
const EXACT_PLAN = "b".repeat(64);
const CHALLENGE_ID = "offline-goal-challenge";
const env = Object.freeze({
  ADMIN_CONTACT_EMAIL: "offline@example.invalid",
  DISDEX_DEPLOY_OTP_PEPPER: "offline-fixture-only",
  DISDEX_HP_APPROVAL_BRIDGE_SECRET: "offline-fixture-bridge",
  NEXT_PUBLIC_APP_URL: "http://localhost:3000",
});

const clone = value => value == null ? value : JSON.parse(JSON.stringify(value));
const forbidden = name => () => { throw Error("UNEXPECTED_SIDE_EFFECT:" + name); };

function load(file, modules) {
  const code = ts.transpileModule(readFileSync(file, "utf8"), {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
  }).outputText;
  const mod = { exports: {} };
  const safeRequire = name => {
    if (Object.hasOwn(modules, name)) return modules[name];
    throw Error("UNMOCKED_IMPORT:" + name);
  };
  vm.runInNewContext(code, {
    module: mod, exports: mod.exports, require: safeRequire,
    process: { env }, Buffer, Date, URL, console,
  }, { filename: file });
  return mod.exports;
}

const policy = load("lib/deploy-approval-token.ts", {
  crypto, fs: { readFileSync: forbidden("private key file read") },
});
const goals = load("lib/owner-goal-approval.ts", {
  "node:crypto": crypto,
  "@/lib/deploy-approval-token": policy,
});

function makeH48Goal() {
  return clone(goals.makeOwnerGoal({
    kind: "SWITCH_STRATEGY_LOGIC",
    operation: OPERATION,
    subject: "HYPE_TREND_LONG",
    strategyId: "H48_R4_RESIDENT_STOP8",
  }));
}

function fixture(status = "PENDING") {
  const now = Date.now();
  const goal = makeH48Goal();
  return {
    id: ID,
    goal,
    scope: goal.scope,
    operation: goal.operation,
    ordersEnabled: goal.ordersEnabled,
    targetSha: ZERO_SHA,
    planSha256: goal.fingerprint,
    requestActor: OWNER,
    createdAt: now - 1000,
    updatedAt: now - 1000,
    requestExpiresAt: now + 24 * 60 * 60 * 1000,
    status,
    goalClaimCount: 0,
    goalClaimHistory: [],
  };
}

const EMPTY_COUNTS = Object.freeze({
  mail: 0, challenge: 0, consume: 0, sign: 0,
  keyRead: 0, create: 0, mutation: 0,
});

function harness(initial) {
  let state = clone(initial);
  let challenge = null;
  let email = null;
  let lastConsume = null;
  let beforeMutation = null;
  const counts = { ...EMPTY_COUNTS };
  const createForbidden = () => {
    counts.create++;
    throw Error("UNEXPECTED_SIDE_EFFECT:approval creation");
  };
  const modules = {
    crypto, "node:crypto": crypto, "next/server": next,
    "@/lib/deploy-approval-token": {
      ...policy,
      issueDeploymentApprovalToken: () => {
        counts.sign++;
        throw Error("UNEXPECTED_SIDE_EFFECT:signing");
      },
      loadDeploymentApprovalPrivateKey: () => {
        counts.keyRead++;
        throw Error("UNEXPECTED_SIDE_EFFECT:key read");
      },
    },
    "@/lib/owner-goal-approval": goals,
    "@/lib/server/deploy-approval-store": {
      // Return independent snapshots: sharing an object here would hide a
      // time-of-check/time-of-use mistake in the route's CAS callback.
      getDeploymentApproval: async () => clone(state),
      mutateDeploymentApprovalAtomic: async (id, fn) => {
        assert.equal(id, ID);
        counts.mutation++;
        if (beforeMutation) {
          const change = beforeMutation;
          beforeMutation = null;
          state = clone(change(clone(state)));
        }
        const result = fn(clone(state));
        if (result.next !== undefined) state = clone(result.next);
        return result.result;
      },
      createPendingDeploymentApproval: createForbidden,
      createPendingOwnerGoal: createForbidden,
      sanitizeDeploymentApproval: clone,
    },
    "@/lib/mail-service": {
      sendEmail: async (to, title, body) => {
        assert.equal(to, "offline@example.invalid");
        counts.mail++;
        email = { title, body };
        return { success: true, simulated: false };
      },
    },
    "@/lib/server/otp-challenge-store": {
      createOtpChallenge: async input => {
        counts.challenge++;
        challenge = { ...clone(input), id: CHALLENGE_ID, used: false, remaining: 5 };
        return clone(challenge);
      },
      consumeOtpChallenge: async input => {
        counts.consume++;
        lastConsume = clone(input);
        if (!challenge || challenge.used || challenge.expiresAt < Date.now() ||
            input.id !== challenge.id || input.subject !== challenge.subject ||
            input.purpose !== challenge.purpose) {
          return { ok: false, reason: "EXPIRED" };
        }
        if (input.codeHash !== challenge.codeHash) {
          challenge.remaining--;
          if (challenge.remaining === 0) challenge.used = true;
          return { ok: false, reason: "INVALID_CODE", remainingAttempts: challenge.remaining };
        }
        challenge.used = true;
        return { ok: true };
      },
    },
    "@/lib/server/owner-session": {
      verifyRequestSession: () => ({ subject: "offline-owner-session" }),
    },
    "@/lib/server/request-security": { requireSameOriginMutation: () => {} },
    "@/lib/deploy-all-runners-task": {},
    "@/lib/stable4-runner-bundle": {},
    "@/lib/server/owner-goal-attestation": {
      verifyOwnerGoalRelease: forbidden("CI or network attestation"),
    },
  };
  return {
    counts, modules,
    state: () => clone(state),
    email: () => clone(email),
    challenge: () => clone(challenge),
    lastConsume: () => clone(lastConsume),
    beforeNextMutation: change => { beforeMutation = change; },
    changeChallengeSubject: subject => { challenge.subject = subject; },
  };
}

function form(intent, approvalCode = "123456") {
  return new next.NextRequest("http://localhost:3000/api/admin/deploy-approval", {
    method: "POST",
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      cookie: "disdex_admin_deploy_otp_challenge=" + CHALLENGE_ID,
    },
    body: new URLSearchParams({ intent, requestId: ID, approvalCode }),
  });
}

function json(body) {
  return new next.NextRequest("http://localhost:3000/api/system/deploy-approval", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      authorization: "Bearer offline-fixture-bridge",
    },
    body: JSON.stringify(body),
  });
}

function assertRedirect(response, rejected = false) {
  assert.equal(response.status, 307);
  const location = new URL(response.headers.get("location"));
  assert.equal(location.pathname, "/admin");
  if (rejected) assert.ok(location.searchParams.get("error"), "expected an error redirect");
  else assert.equal(location.searchParams.get("error"), null);
}

function assertNoSigning(h) {
  assert.equal(h.counts.sign, 0);
  assert.equal(h.counts.keyRead, 0);
  assert.equal(h.state().approvalToken, undefined);
  assert.equal(h.state().approvalTokenExpiresAt, undefined);
}

function codeFromMail(h) {
  const found = h.email()?.body.match(/承認コード: (\d{6})/);
  assert.ok(found, "OTP must come from the mock email, not a fabricated success");
  return found[1];
}

async function setupOtp() {
  const h = harness(fixture());
  const { POST } = load(ADMIN_ROUTE, h.modules);
  assertRedirect(await POST(form("request-otp")));
  assert.equal(h.state().status, "OTP_SENT");
  assertNoSigning(h);
  return { h, POST, code: codeFromMail(h) };
}

test("H48 canonical Owner goal completes OTP approval without key reads or signing", async () => {
  const { h, POST, code } = await setupOtp();
  const original = h.state();
  assert.equal(original.goal.ordersEnabled, true);
  assert.equal(original.targetSha, ZERO_SHA);
  assert.equal(original.planSha256, original.goal.fingerprint);
  assert.match(h.email().body, /対象ロジック: H48_R4_RESIDENT_STOP8/);
  assert.match(h.email().body, /注文許可上限: true/);
  assert.ok(h.email().body.includes(original.goal.fingerprint));
  assert.doesNotMatch(h.email().body, /証明書発行専用（注文許可なし）/);
  const subject = `admin-deploy:${ID}:${original.goal.fingerprint}`;
  assert.equal(h.challenge().subject, subject);
  assert.equal(h.challenge().purpose, "DEPLOY_APPROVAL");
  assert.equal(h.challenge().expiresAt - h.challenge().now, 300000);
  assert.equal(h.challenge().maxAttempts, 5);

  const wrongCode = code === "000000" ? "000001" : "000000";
  assertRedirect(await POST(form("verify-otp", wrongCode)), true);
  assert.equal(h.state().status, "OTP_SENT");
  assert.equal(h.challenge().used, false);
  assertNoSigning(h);

  assertRedirect(await POST(form("verify-otp", code)));
  const approved = h.state();
  assert.equal(approved.status, "APPROVED");
  assert.equal(typeof approved.approvedAt, "number");
  assert.deepEqual(approved.goal, original.goal);
  assert.equal(approved.targetSha, ZERO_SHA);
  assert.equal(approved.planSha256, original.goal.fingerprint);
  assert.equal(h.lastConsume().subject, subject);
  assert.equal(h.challenge().used, true);
  assertNoSigning(h);

  assertRedirect(await POST(form("verify-otp", code)), true);
  assert.deepEqual(h.state(), approved);
  assertNoSigning(h);
  assert.equal(h.counts.mail, 1);
  assert.equal(h.counts.challenge, 1);
});

const CONTEXT_TAMPERS = [
  ["malformed goal", record => { record.goal = {}; }],
  ["unapproved strategy", record => { record.goal.strategyId = "H48_TIME_ONLY"; }],
  ["goal fingerprint", record => { record.goal.fingerprint = "e".repeat(64); }],
  ["outer operation", record => { record.operation = "V12_V4_LIVE"; }],
  ["outer scope", record => { record.scope = "FULL_PROJECT"; }],
  ["outer order authority", record => { record.ordersEnabled = false; }],
  ["request actor", record => { record.requestActor = "different-owner"; }],
  ["nonzero goal SHA", record => { record.targetSha = EXACT_SHA; }],
  ["outer plan fingerprint", record => { record.planSha256 = EXACT_PLAN; }],
];

for (const [label, tamper] of CONTEXT_TAMPERS) {
  for (const [status, intent] of [["PENDING", "request-otp"], ["OTP_SENT", "verify-otp"]]) {
    test(`H48 ${label} rejects ${intent} before mail, challenge, consumption, or mutation`, async () => {
      const initial = fixture(status);
      tamper(initial);
      const h = harness(initial);
      const { POST } = load(ADMIN_ROUTE, h.modules);
      assertRedirect(await POST(form(intent)), true);
      assert.deepEqual(h.state(), initial);
      assert.deepEqual(h.counts, EMPTY_COUNTS);
      assertNoSigning(h);
    });
  }
}

function substituteDifferentCanonicalGoal(record) {
  // A broken fingerprint would already fail assertSameOwnerGoal. Use another
  // real, canonical goal and a matching envelope to detect a missing binding
  // between the initial read and the record supplied to the CAS callback.
  const goal = clone(goals.makeOwnerGoal({
    kind: "SWITCH_STRATEGY_LOGIC",
    operation: "V12_V4_LIVE",
    subject: "V12_V4",
    strategyId: "V12_V4_OFFLINE_FIXTURE",
  }));
  goals.assertSameOwnerGoal(goal);
  assert.notEqual(goal.fingerprint, record.goal.fingerprint);
  return {
    ...record, goal, operation: goal.operation, scope: goal.scope,
    ordersEnabled: goal.ordersEnabled, planSha256: goal.fingerprint,
  };
}

async function assertCasRejected(run) {
  let response;
  try {
    response = await run();
  } catch (error) {
    // The request-OTP CAS currently propagates a controlled rejection. Do not
    // count arbitrary import/type errors as a successful fail-closed result.
    assert.match(String(error?.message), /^(?:GOAL_|H48_STOP8_|APPROVAL_GOAL_)/);
    return;
  }
  assertRedirect(response, true);
}

test("request OTP cannot transition a different canonical goal introduced at CAS", async () => {
  const h = harness(fixture());
  const { POST } = load(ADMIN_ROUTE, h.modules);
  const initialFingerprint = h.state().goal.fingerprint;
  h.beforeNextMutation(substituteDifferentCanonicalGoal);
  await assertCasRejected(() => POST(form("request-otp")));
  assert.notEqual(h.state().goal.fingerprint, initialFingerprint);
  assert.equal(h.state().status, "PENDING");
  assert.equal(h.state().otpSentAt, undefined);
  assert.equal(h.state().approvedAt, undefined);
  // The concurrent change occurs after the email and challenge were made;
  // neither may turn the substituted record into an OTP-authorized request.
  assert.deepEqual(h.counts, { ...EMPTY_COUNTS, mail: 1, challenge: 1, mutation: 1 });
  assertNoSigning(h);
});

test("verify OTP cannot approve a different canonical goal introduced at CAS", async () => {
  const { h, POST, code } = await setupOtp();
  const initialFingerprint = h.state().goal.fingerprint;
  h.beforeNextMutation(substituteDifferentCanonicalGoal);
  await assertCasRejected(() => POST(form("verify-otp", code)));
  assert.notEqual(h.state().goal.fingerprint, initialFingerprint);
  assert.equal(h.state().status, "OTP_SENT");
  assert.equal(h.state().approvedAt, undefined);
  assert.equal(h.challenge().used, true);
  assert.deepEqual(h.counts, {
    ...EMPTY_COUNTS, mail: 1, challenge: 1, consume: 1, mutation: 2,
  });
  assertNoSigning(h);
});

test("a challenge for a different goal fingerprint cannot approve the current H48 goal", async () => {
  const { h, POST, code } = await setupOtp();
  const initial = h.state();
  const otherFingerprint = "e".repeat(64);
  assert.notEqual(otherFingerprint, initial.goal.fingerprint);
  h.changeChallengeSubject(`admin-deploy:${ID}:${otherFingerprint}`);
  assertRedirect(await POST(form("verify-otp", code)), true);
  assert.equal(h.lastConsume().subject, `admin-deploy:${ID}:${initial.goal.fingerprint}`);
  assert.deepEqual(h.state(), initial);
  assert.equal(h.challenge().used, false);
  assert.deepEqual(h.counts, {
    ...EMPTY_COUNTS, mail: 1, challenge: 1, consume: 1, mutation: 1,
  });
  assertNoSigning(h);
});

test("non-H48 legacy request preserves the existing OTP subject and five-minute lifetime", async () => {
  const initial = fixture();
  delete initial.goal;
  const legacy = policy.DEPLOY_APPROVAL_OPERATION_POLICY.V12_V4_LIVE;
  Object.assign(initial, {
    operation: "V12_V4_LIVE", scope: legacy.scope, ordersEnabled: legacy.ordersEnabled,
    targetSha: EXACT_SHA, planSha256: EXACT_PLAN,
  });
  const h = harness(initial);
  assertRedirect(await load(ADMIN_ROUTE, h.modules).POST(form("request-otp")));
  assert.equal(h.state().status, "OTP_SENT");
  assert.equal(h.challenge().subject, `admin-deploy:${ID}`);
  assert.equal(h.challenge().expiresAt - h.challenge().now, 300000);
  assert.equal(h.challenge().maxAttempts, 5);
  assert.deepEqual(h.counts, { ...EMPTY_COUNTS, mail: 1, challenge: 1, mutation: 1 });
  assertNoSigning(h);
});

for (const [status, intent] of [
  ["PENDING", "request-otp"], ["OTP_SENT", "verify-otp"], ["APPROVED", "verify-otp"],
]) {
  test(`goal-less H48 legacy ${status} remains blocked before side effects`, async () => {
    const initial = fixture(status);
    delete initial.goal;
    initial.targetSha = EXACT_SHA;
    initial.planSha256 = EXACT_PLAN;
    const h = harness(initial);
    const response = await load(ADMIN_ROUTE, h.modules).POST(form(intent));
    assertRedirect(response, true);
    assert.equal(new URL(response.headers.get("location")).searchParams.get("error"),
      "H48_STOP8_REVIEWED_EXACT_PLAN_REQUIRED");
    assert.deepEqual(h.state(), initial);
    assert.deepEqual(h.counts, EMPTY_COUNTS);
    assertNoSigning(h);
  });
}

for (const action of ["publish", "redeem"]) {
  test(`system legacy H48 ${action} stays unavailable after goal approval integration`, async () => {
    const initial = fixture("APPROVED");
    initial.approvedAt = Date.now();
    const h = harness(initial);
    const body = {
      action, operation: OPERATION, target_sha: EXACT_SHA, plan_sha256: EXACT_PLAN,
      ...(action === "publish"
        ? { actor: OWNER, h48_policy: "H48_R4_RESIDENT_STOP8" }
        : { approval_id: ID, run_id: "123" }),
    };
    const response = await load(SYSTEM_ROUTE, h.modules).POST(json(body));
    assert.equal(response.status, 400);
    assert.equal((await response.json()).error, action === "publish"
      ? "invalid production approval request" : "invalid redemption request");
    assert.deepEqual(h.state(), initial);
    assert.deepEqual(h.counts, EMPTY_COUNTS);
    assertNoSigning(h);
  });
}
