import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const route = fs.readFileSync(path.join(root, "app/api/production-approval/route.ts"), "utf8");
const page = fs.readFileSync(path.join(root, "app/production-approval/page.tsx"), "utf8");

test("production approval exposes an audited cancel intent", () => {
  assert.match(route, /intent === ["']cancel["']/);
  assert.match(route, /OWNER_CANCELLED/);
  assert.match(route, /response\.cookies\.delete\(APPROVAL_OTP_COOKIE\)/);
  assert.match(route, /\["PENDING", "OTP_SENT"\]\.includes\(.*status\)/s);
  assert.doesNotMatch(route, /placeOrder|cancelOrder|Kill Switch|GLOBAL HOLD/);
});

test("production approval UI offers cancellation for both pending and OTP sent", () => {
  assert.match(page, /name="intent" value="cancel"/);
  assert.match(page, /deployApproval\.status === "PENDING"/);
  assert.match(page, /deployApproval\.status === "OTP_SENT"/);
  assert.match(page, /現在の承認申請を取消/);
});

