/** Identity and freshness checks for a read-only V4 certificate rehearsal. */
const shaPattern = /^[a-f0-9]{40}$/;
const pidPattern = /^[1-9][0-9]*$/;
const fail = (reason:string):never => { throw Error(`V4_SCOPED_ROOT_PREFLIGHT_${reason}`); };

export function bindV4IsolatedMonitor(input:{
  current:string;next:string;active:readonly string[];pid:string;oldPid:string;cmdline:readonly string[];
  oldState?:string;oldResult?:string;oldExitStatus?:string;
  env:Readonly<Record<string,string|undefined>>;
}) {
  const {current,next,active,pid,oldPid,cmdline,env} = input;
  if (!shaPattern.test(current) || !shaPattern.test(next) || current === next) fail("ISOLATED_MONITOR_SHA");
  const unit = `disdex-v12-v4-monitor@${next}.service`;
  const oldUnit = `disdex-v12-v4@${current}.service`;
  const root = `/var/lib/disdex/v12-v4/monitor/certificate-proof-${next}`;
  const release = `/home/deploy/disdex-trading/releases/${next}`;
  const running = (input.oldState ?? "active") === "active" && active.length === 2
    && active.includes(oldUnit) && pidPattern.test(oldPid) && pid !== oldPid;
  const approvedStoppedPair = (current === "63e4c01df16e127647a73c8f11e20a4729bfd39c"
    && next === "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f")
    || (current === "4c0da1a0705660d43028fbeb7575b1e9564dae6f"
    && next === "feb2a1de035ec3f504049398876c28ccef6136f4")
    || (current === "c46ce929d783651357a63d60422bde49a42926a9"
    && next === "c2ba5e184b37fb191dda508ca64a27b815f8dd49")
    || (current === "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
    && next === "802717a8986f9207257d8b724539c55c07e499e9")
    || (current === "df6aee89bf0243cef89ee741a53858129a9647ec"
    && next === "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d")
    || (current === "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"
    && next === "9a9987e6c855a942212d82c1f5715346da8efb9a")
    || (current === "8d871a78f3c1632678d833653d3d91b9283b8ce2"
    && next === "e827bea3f1865967e3871e321a4c3c6b4e60cf37")
    || (current === "19a179afc7a882acf0d5fa12cf296520682a03bb"
    && next === "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572");
  const stopped = approvedStoppedPair && active.length === 1
    && oldPid === "0" && input.oldState === "failed" && input.oldResult === "exit-code" && input.oldExitStatus === "2";
  if (!active.includes(unit) || !pidPattern.test(pid) || !(running || stopped)) fail("ISOLATED_PROCESS_SET");
  if (cmdline.length !== 5 || cmdline[0] !== "/usr/bin/node" || cmdline[1] !== "--import"
      || cmdline[2] !== release+"/node_modules/tsx/dist/loader.mjs"
      || cmdline[3] !== "scripts/v12-v4-monitor-only-runner.ts" || cmdline[4] !== "--daemon"
      || env.V12_V4_ORDERS_ENABLED !== "false" || env.V12_V4_OPERATION_MODE !== "MONITOR_ONLY"
      || env.DISDEX_RELEASE_SHA !== next || env.DISDEX_RUNTIME_COMMIT_SHA !== next || env.DISDEX_RELEASE_ROOT !== release
      || env.DISDEX_RUNNER_TICK_HEARTBEAT_ROOT !== root || env.V12_V4_MONITOR_HEALTH_STATE_PATH !== root+"/heartbeat.json")
    fail("ISOLATED_MONITOR_CONTRACT");
  return {unit,oldUnit,root,release,runtimeSha:next,pid,oldPid,tickPath:root+"/ticks/v12-v4-monitor.json"};
}

export function assessV4ProofTick(raw:unknown, anchor:ReturnType<typeof bindV4IsolatedMonitor>,
  processStarted:number, previous:number, now:number):number|null {
  const tick = raw as Record<string,unknown> | null;
  if (!tick || tick.schema !== "disdex-runner-tick/v1" || tick.runnerId !== "V12_V4_MONITOR"
      || tick.runtimeSha !== anchor.runtimeSha || tick.expectedSha !== anchor.runtimeSha
      || tick.serviceUnit !== anchor.unit || tick.workingDirectory !== anchor.release || String(tick.mainPid) !== anchor.pid
      || tick.newOrdersAllowed !== false || tick.ordersSent !== 0 || tick.cancelsSent !== 0 || tick.positionChangesSent !== 0)
    return null;
  const {tickStartedAt:begin,tickCompletedAt:end} = tick;
  if (typeof begin !== "number" || typeof end !== "number" || !Number.isSafeInteger(begin) || !Number.isSafeInteger(end)
      || begin < processStarted || end < begin || end <= previous || end > now || now-end > 150_000) return null;
  if (tick.status === "observing" && tick.reason === "V4_MONITOR_ONLY_READONLY_CYCLE") return end;
  const prefix = "V4_MONITOR_ENTRY_SAFETY_BLOCKED:";
  if (tick.status !== "blocked" || typeof tick.reason !== "string" || !tick.reason.startsWith(prefix)) return null;
  const reasons = tick.reason.slice(prefix.length).split("|");
  if (!reasons.includes("V4_KILL_SWITCH_ACTIVE") || !reasons.every(reason=>
    reason === "V4_KILL_SWITCH_ACTIVE" || reason === "V4_PENDING_FRESHNESS_PROVEN_READONLY"
    || /^SHARED_KILL_SWITCH_ACTIVE:[A-Z0-9_:.a-f-]+$/.test(reason))) return null;
  return end;
}

export async function waitForIsolatedAccountLock<T>(acquire:()=>Promise<T|null>,
  verifyMonitor:()=>Promise<void>, approvalExpiresAt:number, now:()=>number = Date.now,
  delay:(ms:number)=>Promise<void> = ms => new Promise(resolve => setTimeout(resolve, ms))) {
  // Observed incumbent cycles can exceed two minutes. Keep the original
  // signature reserve and allow natural release without expiring its lease.
  const deadline = Math.min(approvalExpiresAt - 60_000, now() + 210_000);
  while (now() < deadline) {
    await verifyMonitor();
    if (now() >= deadline) break;
    const lock = await acquire();
    if (lock) return lock;
    await delay(Math.min(1_000, Math.max(0, deadline - now())));
  }
  return null;
}

export function isolatedSessionStart(raw:string|undefined, claimIssuedAtSeconds:number, now:number) {
  const started = raw && /^\d{1,16}$/.test(raw) ? Number(raw) : NaN;
  if (!Number.isSafeInteger(started) || started < claimIssuedAtSeconds * 1_000 || started > now)
    return fail("ISOLATED_SESSION_START");
  return started;
}
