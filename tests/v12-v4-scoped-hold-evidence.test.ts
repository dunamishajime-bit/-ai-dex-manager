import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {
  assertV4ScopedHoldBytes,
  assertV4ScopedHoldPermit,
  validateV4ScopedHoldBinding,
} from "../lib/v12-v4-scoped-hold-evidence";
import {
  RUNNER_BUNDLE_PERMIT_SCHEMA, RUNNER_ORDER_PERMIT_HOLD_OPERATOR,
  RUNNER_ORDER_PERMIT_HOLD_REASON, RUNNER_ORDER_PERMIT_HOLD_STRATEGY,
} from "../lib/runner-order-permit";

const hold = {
  active: true, action: "HOLD_PROTECTED", scope: "GLOBAL",
  operator: RUNNER_ORDER_PERMIT_HOLD_OPERATOR,
  reason: RUNNER_ORDER_PERMIT_HOLD_REASON,
  strategyId: RUNNER_ORDER_PERMIT_HOLD_STRATEGY,
};
const bytes = Buffer.from(JSON.stringify(hold));
const hash = (value: Buffer) => createHash("sha256").update(value).digest("hex");
const binding = {
  killSwitchSha256: hash(bytes),
  bundlePlanSha256: "b".repeat(64),
  runnerPlanSha256: "c".repeat(64),
};

test("recognizes only the exact reviewed GLOBAL HOLD bytes", () => {
  assert.doesNotThrow(() => assertV4ScopedHoldBytes(bytes, binding));
  assert.throws(() => assertV4ScopedHoldBytes(Buffer.from(JSON.stringify({...hold, active: false})), binding),
    /V4_SCOPED_HOLD_DIGEST_MISMATCH/);
  for (const patch of [{active:false}, {action:"FLATTEN_MANAGED"}, {scope:"V52_REFERENCE_ONLY"},
    {operator:"unreviewed"}, {reason:"manual stop"}, {strategyId:"different"}]) {
    const unrelated = Buffer.from(JSON.stringify({...hold, ...patch}));
    assert.throws(() => assertV4ScopedHoldBytes(unrelated, {...binding, killSwitchSha256:hash(unrelated)}),
      /V4_SCOPED_HOLD_STATE_INVALID/);
  }
  assert.throws(() => validateV4ScopedHoldBinding({...binding, ordersEnabled:true}),
    /V4_SCOPED_HOLD_BINDING_INVALID/);
});

test("a reviewed HOLD does not turn an individual or different bundle permit into an entry permit", () => {
  const permit = {
    schema: RUNNER_BUNDLE_PERMIT_SCHEMA, runner:"V12_V4",
    planSha256:binding.runnerPlanSha256, bundleActivationPlanSha256:binding.bundlePlanSha256,
    killSwitchSha256:binding.killSwitchSha256,
  };
  assert.doesNotThrow(() => assertV4ScopedHoldPermit(permit, binding));
  for (const patch of [{schema:"disdex-runner-scoped-order-permit/v1"}, {runner:"PENGU_V8"},
    {planSha256:"d".repeat(64)}, {bundleActivationPlanSha256:"e".repeat(64)}, {killSwitchSha256:"f".repeat(64)}]) {
    assert.throws(() => assertV4ScopedHoldPermit({...permit, ...patch}, binding), /V4_SCOPED_BUNDLE_PERMIT_MISMATCH/);
  }
});
