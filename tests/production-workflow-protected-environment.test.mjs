import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const protectedMutators = [
  ".github/workflows/disdex-q102-qaon7-live-cutover.yml",
  ".github/workflows/disdex-stable4-v4-scoped-certification.yml",
  ".github/workflows/disdex-hp-standard-approval-ui-deploy.yml",
  ".github/workflows/disdex-hp-approval-ui-production-deploy.yml",
  ".github/workflows/disdex-fet-hp-production-deploy.yml",
  ".github/workflows/disdex-vps-control.yml",
  ".github/workflows/disdex-root-kill-owner-hotfix-20260926.yml",
  ".github/workflows/disdex-protected-retention-apply-20260926.yml",
  ".github/workflows/disdex-safe-ui-retention-apply-20260926.yml",
];

test("known Production mutation workflows are bound to disdex-production environment", () => {
  for (const file of protectedMutators) {
    const source = fs.readFileSync(file, "utf8");
    assert.match(source, /environment:\s*\n\s+name:\s*disdex-production\b/, file);
  }
});

test("workflows never synthesize or send the retired fixed auth cookie", () => {
  const root = ".github/workflows";
  for (const name of fs.readdirSync(root)) {
    if (!/\.ya?ml$/.test(name)) continue;
    const source = fs.readFileSync(root + "/" + name, "utf8");
    assert.doesNotMatch(source, /disdex_auth\s*=\s*1/, name);
  }
});

test("HP deploy verifies protected signed owner-session API gates without an auth artifact", () => {
  const source = fs.readFileSync(
    ".github/workflows/disdex-hp-standard-approval-ui-deploy.yml",
    "utf8",
  );
  // Current owner auth deliberately uses HTTP 401 on unauthenticated API
  // routes and an independent signed-session cutover, not a retired redirect
  // or fixed cookie. Keep this fail-closed protection contract explicit.
  assert.match(source, /owner_probe_code=.*owner-session-probe/);
  assert.match(source, /realtime_code=.*realtime-ranking/);
  assert.match(source, /"\$owner_probe_code" == "401"/);
  assert.match(source, /"\$realtime_code" == "401"/);
  assert.match(source, /HP_AUTH_CONTRACT_VERIFIED/);
  assert.match(source, /disdex-hp-independent-owner-probe-nginx-cutover\.sh/);
  assert.doesNotMatch(source, /Cookie:\s*disdex_auth/);
});

test("HP deployment workflow has no bare carriage return that splits a YAML block scalar", () => {
  const source = fs.readFileSync(
    ".github/workflows/disdex-hp-standard-approval-ui-deploy.yml",
    "utf8",
  );
  assert.doesNotMatch(source, /\r(?!\n)/, "bare CR makes the deployment workflow invalid YAML");
});
