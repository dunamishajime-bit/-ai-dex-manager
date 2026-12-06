import {createHash} from "node:crypto";
import {constants} from "node:fs";
import {open} from "node:fs/promises";
import {
  RUNNER_BUNDLE_PERMIT_SCHEMA,
  RUNNER_ORDER_PERMIT_HOLD_OPERATOR,
  RUNNER_ORDER_PERMIT_HOLD_REASON,
  RUNNER_ORDER_PERMIT_HOLD_STRATEGY,
  RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH,
} from "./runner-order-permit";

const HEX64 = /^[a-f0-9]{64}$/;
export type V4ScopedHoldBinding = Readonly<{
  killSwitchSha256: string;
  bundlePlanSha256: string;
  runnerPlanSha256: string;
}>;

export function validateV4ScopedHoldBinding(input: unknown): V4ScopedHoldBinding {
  const value = input as Partial<V4ScopedHoldBinding> | undefined;
  if (!value || typeof value !== "object" || Array.isArray(value)
      || Object.keys(value).sort().join("|") !== "bundlePlanSha256|killSwitchSha256|runnerPlanSha256"
      || ![value.killSwitchSha256, value.bundlePlanSha256, value.runnerPlanSha256]
        .every(digest => typeof digest === "string" && HEX64.test(digest))) {
    throw Error("V4_SCOPED_HOLD_BINDING_INVALID");
  }
  return value as V4ScopedHoldBinding;
}

export function assertV4ScopedHoldBytes(bytes: Buffer, binding: V4ScopedHoldBinding) {
  const approved = validateV4ScopedHoldBinding(binding);
  if (createHash("sha256").update(bytes).digest("hex") !== approved.killSwitchSha256) {
    throw Error("V4_SCOPED_HOLD_DIGEST_MISMATCH");
  }
  const hold = JSON.parse(bytes.toString("utf8"));
  if (!hold || hold.active !== true || hold.action !== "HOLD_PROTECTED" || hold.scope !== "GLOBAL"
      || hold.operator !== RUNNER_ORDER_PERMIT_HOLD_OPERATOR
      || hold.strategyId !== RUNNER_ORDER_PERMIT_HOLD_STRATEGY
      || hold.reason !== RUNNER_ORDER_PERMIT_HOLD_REASON) {
    throw Error("V4_SCOPED_HOLD_STATE_INVALID");
  }
}

export async function readV4ScopedHoldBytes(binding: V4ScopedHoldBinding) {
  const file = await open(RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH,
    constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const stat = await file.stat();
    if (!stat.isFile() || stat.size > 65536 || (stat.mode & 0o002) !== 0) {
      throw Error("V4_SCOPED_HOLD_FILE_UNTRUSTED");
    }
    const bytes = await file.readFile();
    assertV4ScopedHoldBytes(bytes, binding);
    return bytes;
  } finally {
    await file.close();
  }
}

/** Additional binding after the ordinary Root permit and atomic activation read. */
export function assertV4ScopedHoldPermit(permit: {
  schema: string; runner: string; planSha256: string;
  bundleActivationPlanSha256?: string; killSwitchSha256: string;
}, binding: V4ScopedHoldBinding) {
  const approved = validateV4ScopedHoldBinding(binding);
  if (permit.schema !== RUNNER_BUNDLE_PERMIT_SCHEMA || permit.runner !== "V12_V4"
      || permit.planSha256 !== approved.runnerPlanSha256
      || permit.bundleActivationPlanSha256 !== approved.bundlePlanSha256
      || permit.killSwitchSha256 !== approved.killSwitchSha256) {
    throw Error("V4_SCOPED_BUNDLE_PERMIT_MISMATCH");
  }
}
