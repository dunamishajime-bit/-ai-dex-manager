import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { DEPLOY_APPROVAL_OPERATION_POLICY, H48_STOP8_APPROVAL_OPERATION, isExactH48Stop8ApprovalIdentity, type DeploymentApprovalOperation } from "../lib/deploy-approval-token";

test("GPT05 real file store: existing LIVE request TTL and certificate-only default stay independent", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "h48-gpt05-ttl-fixture-"));
  const vars = ["DISDEX_DEPLOY_APPROVAL_STORE_PATH", "KV_REST_API_URL", "KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"] as const;
  const saved = vars.map(k => [k, process.env[k]] as const);
  for (const k of vars) delete process.env[k];
  process.env.DISDEX_DEPLOY_APPROVAL_STORE_PATH = path.join(dir, "fixture.json");
  const realNow = Date.now;
  const fixedNow = realNow();
  Date.now = () => fixedNow;
  try {
    const store = await import("../lib/server/deploy-approval-store");
    const live = ["V12_V4_LIVE", "PENGU_V8_LIVE", "V12_V4_SCOPED_ORDER_ENABLE", "PENGU_V8_SCOPED_ORDER_ENABLE", "QUALITY102_CAUSAL_V1_SCOPED_ORDER_ENABLE", "V52_SCOPED_ORDER_ENABLE", "FET_BRK48_RESIDUAL_SCOPED_ORDER_ENABLE", "IDLE_PRIORITY_SHORT_SCOPED_ORDER_ENABLE", "HYPE_STABLE4_H48_TIME_ONLY_LIVE", "HYPE_TREND_LONG_SHA_RESTORE", "ALL_RUNNERS_LIVE_RESTORE", "ALL_RUNNERS_ORDER_ENABLE", "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE", "STABLE4_DD30_ALLRUNNERS_LIVE_ORDER_ENABLE"] as const;
    const create = async (operation: DeploymentApprovalOperation, n: number) => {
      const policy = DEPLOY_APPROVAL_OPERATION_POLICY[operation];
      const input = {operation, targetSha: n.toString(16).padStart(40,"0"), planSha256: "b".repeat(64), scope: policy.scope, ordersEnabled: policy.ordersEnabled, requestActor: "synthetic-test"};
      const row = await store.createPendingDeploymentApproval(input);
      assert.equal(row.status, "PENDING"); assert.equal(row.approvalToken, undefined); assert.equal(row.otpHash, undefined);
      assert.equal((await store.getDeploymentApproval(row.id))?.status,"PENDING");
      assert.equal((await store.createPendingDeploymentApproval(input)).id,row.id,operation+": identical same-millisecond request must reuse newest record");
      return row;
    };
    for (let i=0;i<live.length;i++) {const row=await create(live[i],i+1); assert.equal(row.requestExpiresAt-row.createdAt,86_400_000,live[i]);}
    const monitor=await create("ALL_RUNNERS_MONITOR_REFRESH",50); assert.equal(monitor.requestExpiresAt-monitor.createdAt,1_800_000);
    const stop=await create(H48_STOP8_APPROVAL_OPERATION,51); assert.equal(stop.requestExpiresAt-stop.createdAt,1_800_000);
    assert.equal(isExactH48Stop8ApprovalIdentity({targetSha:stop.targetSha,planSha256:stop.planSha256,actor:stop.requestActor}),false);
    assert.notEqual(stop.id,monitor.id);
    const first = (await store.getDeploymentApprovalInbox()).pending.find(r=>r.operation===live[0]);
    assert.ok(first);
    assert.equal((await store.getLatestDeploymentApproval())?.id,stop.id);
    const oldRow=await store.getDeploymentApproval(first.id); assert.ok(oldRow);
    await store.saveDeploymentApproval({...oldRow});
    assert.equal((await store.getLatestDeploymentApproval())?.id,stop.id);
    await store.mutateDeploymentApprovalAtomic(first.id,current=>{assert.ok(current);return {next:{...current},result:null};});
    assert.equal((await store.getLatestDeploymentApproval())?.id,stop.id);
    const rows=JSON.parse(await fs.readFile(process.env.DISDEX_DEPLOY_APPROVAL_STORE_PATH!,"utf8"));
    assert.equal(rows.length,16); assert.ok(rows.every((r:{status:string;approvalToken?:string})=>r.status==="PENDING"&&!r.approvalToken));
  } finally { Date.now = realNow; for(const [k,v] of saved){if(v===undefined)delete process.env[k];else process.env[k]=v;} await fs.rm(dir,{recursive:true,force:true}); }
});
