import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { DEPLOY_APPROVAL_OPERATION_POLICY, H48_STOP8_APPROVAL_OPERATION, isExactH48Stop8ApprovalIdentity, type DeploymentApprovalOperation } from "../lib/deploy-approval-token";

test("GPT04 isolated real file store: same-millisecond STOP8 identity, 24h goal request and independent monitor TTL", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "h48-gpt04-store-fixture-"));
  const vars = ["DISDEX_DEPLOY_APPROVAL_STORE_PATH", "KV_REST_API_URL", "KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"] as const;
  const saved = vars.map(k => [k, process.env[k]] as const);
  const realNow = Date.now;
  let clock = 1_800_000_000_000;
  for (const k of vars) delete process.env[k];
  process.env.DISDEX_DEPLOY_APPROVAL_STORE_PATH = path.join(dir, "fixture.json");
  Date.now = () => clock;
  try {
    const store = await import("../lib/server/deploy-approval-store");
    const input = (operation: DeploymentApprovalOperation, n: number) => ({
      operation, targetSha: n.toString(16).padStart(40,"0"), planSha256: "b".repeat(64),
      scope: DEPLOY_APPROVAL_OPERATION_POLICY[operation].scope,
      ordersEnabled: DEPLOY_APPROVAL_OPERATION_POLICY[operation].ordersEnabled, requestActor: "synthetic-offline",
    });
    const a = await store.createPendingDeploymentApproval(input(H48_STOP8_APPROVAL_OPERATION,1));
    const b = await store.createPendingDeploymentApproval(input(H48_STOP8_APPROVAL_OPERATION,2));
    assert.equal(a.createdAt,b.createdAt);
    assert.notEqual(a.id,b.id);
    assert.equal((await store.getLatestDeploymentApproval())?.id,b.id,"latest distinct request must win same-ms collision");
    await store.saveDeploymentApproval({...a,lastError:"fixture-only old row update"});
    assert.equal((await store.getLatestDeploymentApproval())?.id,b.id,"updating older tied row must not reorder it");
    assert.equal((await store.createPendingDeploymentApproval(input(H48_STOP8_APPROVAL_OPERATION,2))).id,b.id,"exact pending retry must reuse latest ID");
    assert.equal(b.requestExpiresAt-b.createdAt,86_400_000);
    assert.equal(isExactH48Stop8ApprovalIdentity({targetSha:b.targetSha,planSha256:b.planSha256,actor:b.requestActor}),false);
    clock=b.requestExpiresAt-1;
    assert.equal((await store.createPendingDeploymentApproval(input(H48_STOP8_APPROVAL_OPERATION,2))).id,b.id);
    clock=b.requestExpiresAt;
    const c=await store.createPendingDeploymentApproval(input(H48_STOP8_APPROVAL_OPERATION,2));
    assert.notEqual(c.id,b.id);
    assert.equal((await store.getDeploymentApproval(b.id))?.status,"EXPIRED");
    const live = ["V12_V4_LIVE","PENGU_V8_LIVE","V12_V4_SCOPED_ORDER_ENABLE","PENGU_V8_SCOPED_ORDER_ENABLE","QUALITY102_CAUSAL_V1_SCOPED_ORDER_ENABLE","V52_SCOPED_ORDER_ENABLE","FET_BRK48_RESIDUAL_SCOPED_ORDER_ENABLE","IDLE_PRIORITY_SHORT_SCOPED_ORDER_ENABLE","HYPE_STABLE4_H48_TIME_ONLY_LIVE","HYPE_TREND_LONG_SHA_RESTORE","ALL_RUNNERS_LIVE_RESTORE","ALL_RUNNERS_ORDER_ENABLE","STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE","STABLE4_DD30_ALLRUNNERS_LIVE_ORDER_ENABLE"] as const;
    for (const [i,op] of live.entries()) {
      const payload=input(op,i+10);
      const row=await store.createPendingDeploymentApproval(payload);
      assert.equal(row.requestExpiresAt-row.createdAt,86_400_000,op);
      assert.equal((await store.createPendingDeploymentApproval(payload)).id,row.id,op);
    }
    const monitor=await store.createPendingDeploymentApproval(input("ALL_RUNNERS_MONITOR_REFRESH",50));
    assert.equal(monitor.requestExpiresAt-monitor.createdAt,1_800_000);
    const rows=JSON.parse(await fs.readFile(process.env.DISDEX_DEPLOY_APPROVAL_STORE_PATH!,"utf8"));
    assert.ok(rows.every((r:{status:string;approvalToken?:string;otpHash?:string})=>["PENDING","EXPIRED"].includes(r.status)&&!r.approvalToken&&!r.otpHash));
  } finally {
    Date.now=realNow;
    for (const [k,v] of saved) { if(v===undefined)delete process.env[k];else process.env[k]=v; }
    await fs.rm(dir,{recursive:true,force:true});
  }
});
