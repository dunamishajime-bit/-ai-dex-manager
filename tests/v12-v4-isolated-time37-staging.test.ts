import { strict as assert } from "node:assert";
import { test } from "node:test";
import { bindV4IsolatedMonitor, assessV4ProofTick, isolatedSessionStart, waitForIsolatedAccountLock } from "../scripts/ops/root/disdex-v4-isolated-proof-monitor";

const current = "a".repeat(40), next = "b".repeat(40);
const unit = `disdex-v12-v4-monitor@${next}.service`;
const oldUnit = `disdex-v12-v4@${current}.service`;
const root = `/home/deploy/disdex-trading/releases/${next}`;
const tickRoot = `/var/lib/disdex/v12-v4/monitor/certificate-proof-${next}`;
const env = {
  DISDEX_RELEASE_SHA: next, DISDEX_RUNTIME_COMMIT_SHA: next, DISDEX_RELEASE_ROOT: root,
  V12_V4_ORDERS_ENABLED: "false", V12_V4_OPERATION_MODE: "MONITOR_ONLY",
  DISDEX_RUNNER_TICK_HEARTBEAT_ROOT: tickRoot,
  V12_V4_MONITOR_HEALTH_STATE_PATH: tickRoot + "/heartbeat.json",
};
const identity = {
  current, next, active: [oldUnit,unit], pid: "123", oldPid: "456",
  cmdline: ["/usr/bin/node", "--import", root + "/node_modules/tsx/dist/loader.mjs",
    "scripts/v12-v4-monitor-only-runner.ts", "--daemon"], env,
};

test("only the isolated read-only proof monitor can coexist with the exact active V4", () => {
  assert.equal(bindV4IsolatedMonitor(identity).root, tickRoot);
  assert.throws(() => bindV4IsolatedMonitor({...identity,active:[unit]}), /ISOLATED_PROCESS_SET/);
  assert.throws(() => bindV4IsolatedMonitor({...identity,active:[...identity.active,`disdex-v12-v4@${next}.service`]}),
    /ISOLATED_PROCESS_SET/);
  assert.throws(() => bindV4IsolatedMonitor({...identity,env:{...env,V12_V4_ORDERS_ENABLED:"true"}}), /ISOLATED_MONITOR_CONTRACT/);
  assert.throws(() => bindV4IsolatedMonitor({...identity,env:{...env,DISDEX_RUNNER_TICK_HEARTBEAT_ROOT:"/var/lib/disdex/runner-health"}}),
    /ISOLATED_MONITOR_CONTRACT/);
  assert.throws(() => bindV4IsolatedMonitor({...identity,cmdline:[
    "/usr/bin/node", root + "/node_modules/tsx/dist/cli.mjs", "scripts/v12-v4-monitor-only-runner.ts", "--daemon",
  ]}), /ISOLATED_MONITOR_CONTRACT/);
});

const approvedStoppedPairs = [
  ["63e4c01df16e127647a73c8f11e20a4729bfd39c", "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f"],
  ["4c0da1a0705660d43028fbeb7575b1e9564dae6f", "feb2a1de035ec3f504049398876c28ccef6136f4"],
  ["c46ce929d783651357a63d60422bde49a42926a9", "c2ba5e184b37fb191dda508ca64a27b815f8dd49"],
  ["c2ba5e184b37fb191dda508ca64a27b815f8dd49", "802717a8986f9207257d8b724539c55c07e499e9"],
  ["df6aee89bf0243cef89ee741a53858129a9647ec", "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"],
  ["0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d", "9a9987e6c855a942212d82c1f5715346da8efb9a"],
  ["8d871a78f3c1632678d833653d3d91b9283b8ce2", "e827bea3f1865967e3871e321a4c3c6b4e60cf37"],
  ["19a179afc7a882acf0d5fa12cf296520682a03bb", "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"],
] as const;

for (const [previous, candidate] of approvedStoppedPairs) {
  test(`the isolated proof requires the exact stopped predecessor for ${candidate.slice(0, 8)}`, () => {
    const stopped = {
      ...identity, current: previous, next: candidate, oldPid: "0", oldState: "failed", oldResult: "exit-code",
      oldExitStatus: "2", active: [`disdex-v12-v4-monitor@${candidate}.service`],
      cmdline: identity.cmdline.map(arg => arg.replace(next, candidate)),
      env: Object.fromEntries(Object.entries(identity.env).map(([key, value]) => [key, value.replace(next, candidate)])),
    };
    assert.equal(bindV4IsolatedMonitor(stopped).oldPid, "0");
    for (const change of [{oldPid:"456"},{oldState:"inactive"},{oldExitStatus:"3"},{current:"a".repeat(40)},
      {active:[...stopped.active, `disdex-v12-v4@${previous}.service`]}]) {
      assert.throws(() => bindV4IsolatedMonitor({...stopped,...change}), /ISOLATED_PROCESS_SET/);
    }
  });
}

test("certification observes fresh exact-SHA process ticks with explicit zero trading", () => {
  const anchor = bindV4IsolatedMonitor(identity);
  const tick = {
    schema:"disdex-runner-tick/v1", runnerId:"V12_V4_MONITOR", runtimeSha:next, expectedSha:next,
    serviceUnit:unit, workingDirectory:root, mainPid:123, tickStartedAt:1000, tickCompletedAt:2000,
    status:"blocked", reason:"V4_MONITOR_ENTRY_SAFETY_BLOCKED:SHARED_KILL_SWITCH_ACTIVE:STABLE4_RESEARCH_ROLLOUT:e0e4f1d8f22b62e9410188ef6e590a20e31f760f|V4_KILL_SWITCH_ACTIVE",
    newOrdersAllowed:false,
    ordersSent:0, cancelsSent:0, positionChangesSent:0,
  };
  assert.equal(assessV4ProofTick(tick,anchor,900,0,2500),2000);
  assert.equal(assessV4ProofTick(tick,anchor,900,2000,2500),null);
  assert.equal(assessV4ProofTick({...tick,mainPid:124},anchor,900,0,2500),null);
  assert.equal(assessV4ProofTick({...tick,cancelsSent:1},anchor,900,0,2500),null);
  assert.equal(assessV4ProofTick({...tick,reason:tick.reason+"|V4_MARGIN_GUARD_BLOCKED"},anchor,900,0,2500),null);
  assert.equal(assessV4ProofTick({...tick,status:"blocked",reason:"ASTER_SIGNED_GET_FAILED"},anchor,900,0,2500),null);
});

test("the isolated issuer can wait for the production account lock under the same unexpired claim", async () => {
  let now = 0;
  let attempts = 0;
  let verified = 0;
  const lease = { release: async () => {} };
  const wait = async (ms:number) => { now += ms; };
  const acquired = await waitForIsolatedAccountLock(async () => ++attempts === 2 ? lease : null,
    async () => { verified++; }, 300_000, () => now, wait);
  assert.equal(acquired, lease);
  assert.equal(verified, 2);
  assert.equal(now, 1000);
  assert.equal(await waitForIsolatedAccountLock(async () => null, async () => {}, now + 30_000,
    () => now, wait), null);
  assert.equal(now, 1000);
});

test("the first fresh tick can start after Root requests the monitor and before issuer imports finish", () => {
  assert.equal(isolatedSessionStart("10042", 10, 12000), 10042);
  assert.throws(() => isolatedSessionStart("9999", 10, 12000), /ISOLATED_SESSION_START/);
  assert.throws(() => isolatedSessionStart("12001", 10, 12000), /ISOLATED_SESSION_START/);
  assert.throws(() => isolatedSessionStart(undefined, 10, 12000), /ISOLATED_SESSION_START/);
});

test("a fresh claim waits past the observed 75 second contention without bypassing the expiry reserve", async()=>{
  let now=0;const lease={release:async()=>{}};
  const result=await waitForIsolatedAccountLock(async()=>now>=140_000?lease:null,async()=>{},
    300_000,()=>now,async ms=>{now+=ms;});
  assert.equal(result,lease);assert.equal(now,140_000);
  now=0;
  assert.equal(await waitForIsolatedAccountLock(async()=>null,async()=>{},90_000,
    ()=>now,async ms=>{now+=ms;}),null);
  assert.equal(now,30_000);
});
