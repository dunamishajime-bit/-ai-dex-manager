import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { writeStable4ScopedLiveTick } from "../lib/disdex-runner-tick-heartbeat";

test("a scoped LIVE runner records a completed held tick without earning order permission", async () => {
  const dir = await mkdtemp(join(tmpdir(),"stable4-live-tick-"));
  const sha = "a".repeat(40);
  const previous = { ...process.env };
  try {
    process.env.DISDEX_RUNNER_TICK_HEARTBEAT_ROOT = dir;
    process.env.DISDEX_RUNNER_ORDER_SOURCE_SHA = sha;
    process.env.DISDEX_STABLE4_DD_PREORDER_REQUIRED = "true";
    process.env.DISDEX_STABLE4_DD_RUNNER = "PENGU";
    const unit = `disdex-pengu-dual-ls-v2@${sha}.service`;
    const tickStartedAt = Date.now();
    await writeStable4ScopedLiveTick({ runnerId:"PENGU_V8", runtimeSha:sha, serviceUnit:unit,
      tickStartedAt, result:{status:"blocked-local",message:"Shared Kill Switch",ordersSent:0} });
    const path = join(dir,"ticks","pengu-v8.json");
    const raw = await readFile(path,"utf8");
    const tick = JSON.parse(raw);
    assert.deepEqual([tick.serviceUnit,tick.runtimeSha,tick.tickStartedAt,tick.newOrdersAllowed,tick.ordersSent],
      [unit,sha,tickStartedAt,false,0]);
    assert.equal(tick.mainPid,process.pid);
    assert.ok(tick.tickCompletedAt >= tickStartedAt);
    await writeStable4ScopedLiveTick({ runnerId:"PENGU_V8",runtimeSha:"c".repeat(40),serviceUnit:unit,
      tickStartedAt,result:{status:"no-signal"} });
    assert.equal(await readFile(path,"utf8"),raw);
  } finally {
    process.env=previous;
    await rm(dir,{recursive:true,force:true});
  }
});
