import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {canonicalJson} from "../lib/deploy-approval-token";
import {assertH48ScopedHold,attestH48Stop8ScopedOrderPermit} from "../lib/hype-h48-stop8-root-authority";
import {validateH48CertificatePlan} from "../lib/hype-h48-stop8-certificate-plan";
import {RUNNER_ORDER_PERMIT_HOLD_OPERATOR,RUNNER_ORDER_PERMIT_HOLD_REASON,RUNNER_ORDER_PERMIT_HOLD_STRATEGY} from "../lib/runner-order-permit";

const sha = "a".repeat(40);
const digest = (raw:Buffer) => createHash("sha256").update(raw).digest("hex");
const bytes = (value:unknown) => Buffer.from(canonicalJson(value)+"\n");
const hold = {active:true,action:"HOLD_PROTECTED",scope:"GLOBAL",operator:RUNNER_ORDER_PERMIT_HOLD_OPERATOR,
  strategyId:RUNNER_ORDER_PERMIT_HOLD_STRATEGY,reason:RUNNER_ORDER_PERMIT_HOLD_REASON};
const holdSha = digest(bytes(hold));
const plan = {schema:"disdex-h48-stop8-certificate-plan/v2",repository:"dunamishajime-bit/-ai-dex-manager",
  deploymentTarget:"professional-dismanager.net",sourceSha:sha,operation:"HYPE_STABLE4_H48_STOP8_LIVE",scope:"HYPE_TREND_LONG",
  policy:"H48_R4_RESIDENT_STOP8",certificateOnly:true,separateOrderPermitRequired:true,residentStopRequired:true,
  residentTakeProfitRequired:false,stopTriggerPct:8,stopOrderType:"STOP_MARKET",stopReduceOnly:true,holdHours:48,entryGridHours:6,
  gross:{crypto:3,stock:4,total:4.25,hype:1.5},runnerMaximumDdPct:30,sharedDailyLossPct:7.5,maxEntryNotionalUsd:500,
  maxSlippageBps:20,certificateTtlMs:72*3600000,killSwitchSha256:holdSha,
  targetHypeGross:1.5,sizingAsset:"USDT",sizingAccount:"ASTER_FUTURES"};

test("scoped H48 uses a signed STOP8 plan with the exact active canonical HOLD", () => {
  const validated = validateH48CertificatePlan(bytes(plan),sha);
  assert.equal(validated.plan.killSwitchSha256,holdSha);
  assert.equal(validated.plan.targetHypeGross,1.5);
  for (const invalid of [{targetHypeGross:1.4},{sizingAsset:"USDF"},{sizingAccount:"ASTER_SPOT"}]) {
    assert.throws(() => validateH48CertificatePlan(bytes({...plan,...invalid}),sha),/PLAN_CONTRACT/);
  }
  assert.throws(() => validateH48CertificatePlan(bytes({...plan,certificateTtlMs:24*3600000}),sha),/COVER_H48_EXIT/);
  assert.doesNotThrow(() => assertH48ScopedHold(bytes(hold),holdSha));
  assert.throws(() => assertH48ScopedHold(bytes({...hold,reason:"different"}),holdSha),/HOLD_DIGEST/);
  const inactive = bytes({...hold,active:false});
  assert.throws(() => assertH48ScopedHold(inactive,digest(inactive)),/HOLD_STATE/);
  assert.throws(() => validateH48CertificatePlan(bytes({...plan,schema:"disdex-h48-stop8-certificate-plan/v1"}),sha));
});

test("a legacy or differently scoped H48 Root permit cannot authorize admission under HOLD", () => {
  const control = {approvedSha:sha,planSha256:digest(bytes(plan)),certificateSha256:"b".repeat(64),
    approvalId:"00000000-0000-0000-0000-000000000001"};
  const permit = {...control,schema:"disdex-h48-stop8-scoped-order-permit/v2",scope:"HYPE_TREND_LONG",
    operation:"HYPE_STABLE4_H48_STOP8_LIVE",policy:"H48_R4_RESIDENT_STOP8",ordersEnabled:true,
    issuedAt:1000,expiresAt:10000,killSwitchSha256:holdSha};
  const read = (value:unknown,expected: string|undefined=holdSha) => attestH48Stop8ScopedOrderPermit({
    ...control,permit:value,rawBytes:bytes(value),now:2000,killSwitchSha256:expected});
  assert.equal(read(permit).expiresAt,10000);
  assert.throws(() => read({...permit,scope:"STABLE4_SCOPED_RUNNERS"}),/PERMIT_INVALID/);
  assert.throws(() => read({...permit,killSwitchSha256:"c".repeat(64)}),/PERMIT_INVALID/);
  const {killSwitchSha256:_digest,...legacy}=permit;
  assert.throws(() => read({...legacy,schema:"disdex-h48-stop8-scoped-order-permit/v1"}),/PERMIT_INVALID/);
});
