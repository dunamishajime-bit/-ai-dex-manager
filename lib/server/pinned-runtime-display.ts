/**
 * Owner HP observability only. Does not issue or certify trading permission.
 * Current pin + real systemd process + fresh runner-owned state are independent
 * of the historic /current release and old supervisor heartbeat.
 */
import { readFile, readlink, lstat } from "node:fs/promises";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { loadReadOnlyRunnerPins } from "@/lib/server/read-only-runner-pin-telemetry";
import type { RunnerPin, RunnerPinId } from "@/lib/server/runner-pin-manifest";
import { nativeDisplayPaths, validateNativeDisplayEvidence, Q102_STOP_OBSERVATION, Q102_HELD_REASON } from "@/lib/server/pinned-native-runtime-display";

const exec = promisify(execFile);
type Obj = Record<string, unknown>;
const MAX_AGE = 300_000;
const SHA = /^[0-9a-f]{40}$/;
const NUMERIC = [
  "CRYPTO_GROSS_CAP","STOCK_GROSS_CAP","TOTAL_GROSS_CAP","HYPE_LONG_MAX_GROSS",
  "V12_BASE_GROSS_CAP","V12_DYNAMIC_GROSS_CAP","PENGU_GROSS_CAP",
  "PENGU_DUAL_LS_V2_MAX_GROSS","QUALITY102_CAUSAL_V1_MAX_GROSS",
  "DISDEX_V52_STOCK_GROSS_CAP","DISDEX_V52_V11_GROSS_CAP",
  "DISDEX_V52_V50_GROSS_CAP","DISDEX_SHARED_CRYPTO_MAX_DAILY_LOSS_PCT",
];
const MODE_KEYS = [
  "V12_V4_OPERATION_MODE","PENGU_DUAL_LS_V2_MODE",
  "QUALITY102_CAUSAL_V1_MONITOR_ONLY","QUALITY102_CAUSAL_V1_SELECTOR_MODE",
  "DISDEX_V52_MONITOR_ONLY","DISDEX_HYPE_ZEC_MODE","DISDEX_IDLE_PRIORITY_MODE",
  "PENGU_DUAL_LS_V2_MONITOR_TICK_PATH","FET_BRK48_SHADOW_STATE_PATH",
  "DISDEX_Q102_RUNTIME_SHA","DISDEX_HYPE_ZEC_STATE_PATH","DISDEX_IDLE_PRIORITY_STATE_PATH",
  "DISDEX_H48_MODE","DISDEX_H48_RUNTIME_SHA",
];
const ALLOW = new Set([...NUMERIC,...MODE_KEYS]);
export function displayEnvironment(raw: Buffer): Record<string,string> {
  const out: Record<string,string> = {};
  for (const part of raw.toString("utf8").split("\0")) {
    const at = part.indexOf("=");
    if (at < 1) continue;
    const key = part.slice(0,at), value = part.slice(at+1);
    if (!ALLOW.has(key)) continue;
    if (NUMERIC.includes(key) && (!/^\d+(?:\.\d+)?$/.test(value) || !Number.isFinite(Number(value)))) continue;
    out[key]=value;
  }
  return out;
}

export type PinnedDisplayObservation = {
  runtimeSha?: string; expectedSha: string; mainPid?: number; mode?: string;
  updatedAt?: number; matchesCurrent: boolean; liveEnabled: boolean;
  safetyState?: string; healthReason?: string; error?: string; decisionReason?: string;
  monitorOnly: boolean; processActive: boolean;
  env: Record<string,string>; monitorState?: Obj;
  // Internal routing only; never part of the public runtime-lineage contract.
  nativeEvidenceChecked?: boolean;
};

export function monitorEvidencePath(id: RunnerPinId, pin: RunnerPin, env: Record<string,string>): string | undefined {
  if (!SHA.test(pin.sha)) return;
  const scope = "/var/lib/disdex/stable4-dd30-monitor/" + pin.sha;
  if (id==="V12_V4" && env.V12_V4_OPERATION_MODE==="MONITOR_ONLY") return "/var/lib/disdex/runner-health/ticks/v12-v4.json";
  if (id==="QUALITY102_CAUSAL_V1" && env.QUALITY102_CAUSAL_V1_MONITOR_ONLY==="true") return "/var/lib/disdex/runner-health/ticks/quality102-causal-v1.json";
  if (id==="V52" && env.DISDEX_V52_MONITOR_ONLY==="true") return "/var/lib/disdex/runner-health/ticks/v52-monitor.json";
  if (id==="PENGU_V8" && env.PENGU_DUAL_LS_V2_MODE==="SHADOW" && env.PENGU_DUAL_LS_V2_MONITOR_TICK_PATH===scope+"/pengu/monitor-tick.json") return scope+"/pengu/monitor-tick.json";
  if (id==="FET_BRK48_RESIDUAL" && env.FET_BRK48_SHADOW_STATE_PATH===scope+"/fet/shadow.json" && env.DISDEX_Q102_RUNTIME_SHA===pin.sha) return scope+"/fet/shadow.json";
  if (id==="HYPE_TREND_LONG" && env.DISDEX_HYPE_ZEC_MODE==="SHADOW" && env.DISDEX_HYPE_ZEC_STATE_PATH===scope+"/hype/runner.json") return scope+"/hype/runner.json";
  if (id==="IDLE_PRIORITY_SHORT" && env.DISDEX_IDLE_PRIORITY_MODE==="SHADOW" && env.DISDEX_IDLE_PRIORITY_STATE_PATH===scope+"/idle/state.json") return scope+"/idle/state.json";
}

export function validateMonitorEvidence(id: RunnerPinId, pin: RunnerPin, pid: number, raw: Obj, now: number, servicePids: readonly number[] = [pid]) {
  const ts = Number(raw.updatedAt ?? raw.heartbeatAt ?? raw.tickCompletedAt);
  if (!Number.isFinite(ts) || ts > now + 10_000 || now-ts > MAX_AGE) throw new Error("PINNED_MONITOR_EVIDENCE_STALE");
  const actual = raw.runtimeSha ?? raw.runtimeCommitSha ?? raw.releaseSha;
  // FET shadow has no embedded SHA; its exact path was verified against the
  // running pin-scoped process environment before this function was called.
  if (id==="FET_BRK48_RESIDUAL") {
    if (raw.schema!=="fet-brk48-shadow/v1" || raw.mode!=="SHADOW" || (actual!==undefined && actual!==pin.sha))
      throw new Error("PINNED_FET_EVIDENCE_INVALID");
  } else if (actual!==pin.sha) throw new Error("PINNED_MONITOR_SHA_MISMATCH");
  if (raw.expectedSha!==undefined && raw.expectedSha!==pin.sha) throw new Error("PINNED_MONITOR_EXPECTED_SHA_MISMATCH");
  if (raw.serviceUnit!==undefined && raw.serviceUnit!==pin.serviceUnit) throw new Error("PINNED_MONITOR_UNIT_MISMATCH");
  if (raw.mainPid!==undefined && (!Number.isInteger(raw.mainPid) || !servicePids.includes(Number(raw.mainPid)))) throw new Error("PINNED_MONITOR_PID_MISMATCH");
  if (["V12_V4","QUALITY102_CAUSAL_V1","V52"].includes(id)) {
    const runnerId=id==="V52"?"V52_MONITOR":id;
    if(raw.schema!=="disdex-runner-tick/v1" || raw.runnerId!==runnerId || raw.expectedSha!==pin.sha ||
       raw.serviceUnit!==pin.serviceUnit || raw.workingDirectory!==pin.releaseRoot ||
       !Number.isInteger(raw.mainPid) || !servicePids.includes(Number(raw.mainPid)) ||
       raw.newOrdersAllowed!==false || raw.ordersSent!==0 || raw.cancelsSent!==0 || raw.positionChangesSent!==0)
      throw new Error("PINNED_MONITOR_TICK_INVALID");
    if(id!=="V12_V4" && (raw.mode!=="MONITOR_ONLY" || raw.status!=="observing")) throw new Error("PINNED_MONITOR_MODE_INVALID");
    if(id==="V12_V4" && raw.status!=="observing" && !(raw.status==="blocked" &&
       typeof raw.reason==="string" && raw.reason.startsWith("V4_MONITOR_ENTRY_SAFETY_BLOCKED:") &&
       raw.reason.includes("V4_KILL_SWITCH_ACTIVE"))) throw new Error("PINNED_V4_TICK_NOT_OBSERVING");
  }
  if (raw.workingDirectory!==undefined && raw.workingDirectory!==pin.releaseRoot) throw new Error("PINNED_MONITOR_CWD_MISMATCH");
  if (raw.newOrdersAllowed===true || raw.liveEnabled===true || raw.mode==="LIVE" ||
      ["ordersSent","cancelsSent","cancelSent","positionChangesSent"].some(k=>raw[k]!==undefined && raw[k]!==0 && raw[k]!==false))
    throw new Error("PINNED_MONITOR_NOT_READ_ONLY");
  return ts;
}

async function readObject(path: string): Promise<Obj> {
  const stat = await lstat(path);
  if (!stat.isFile() || stat.isSymbolicLink() || stat.size > 2_000_000) throw new Error("PINNED_DISPLAY_STATE_INVALID");
  const raw = JSON.parse(await readFile(path,"utf8"));
  if (!raw || typeof raw!=="object" || Array.isArray(raw)) throw new Error("PINNED_DISPLAY_STATE_INVALID");
  return raw;
}

type HypeSiblingReads = {
  systemctl(args: string[], maxBuffer: number): Promise<string>;
  text(path: string): Promise<string>;
  cwd(pid: number): Promise<string>;
};
const HYPE_UNIT = /^disdex-hype-long@([0-9a-f]{40})\.service$/;
const HYPE_LIST = ["list-units", "--type=service", "--state=active", "--plain", "--no-legend", "--no-pager", "disdex-hype-long@*.service"];
const HYPE_PROPS = ["Id", "ActiveState", "SubState", "MainPID", "WorkingDirectory", "ControlGroup"];
const hypeSiblingReads: HypeSiblingReads = {
  async systemctl(args, maxBuffer) {
    const result = await exec("systemctl", args, { timeout: 4000, maxBuffer });
    if (result.stderr.trim()) throw new Error("HYPE_SIBLING_SYSTEMCTL_WARNING");
    return result.stdout;
  },
  async text(path) {
    const stat = await lstat(path);
    if (!stat.isFile() || stat.isSymbolicLink() || stat.size > 16384) throw new Error("HYPE_SIBLING_FILE_INVALID");
    const value = await readFile(path, "utf8");
    if (value.length > 16384) throw new Error("HYPE_SIBLING_FILE_INVALID");
    return value;
  },
  cwd: pid => readlink("/proc/" + pid + "/cwd"),
};

function activeHypeUnits(raw: string): string[] {
  if (raw.length > 8192) throw new Error("HYPE_SIBLING_LIST_INVALID");
  if (!raw.trim()) return [];
  return raw.trim().split(/\r?\n/).map(line => {
    const fields = line.trim().split(/\s+/);
    if (!HYPE_UNIT.test(fields[0]) || fields[1] !== "loaded" || fields[2] !== "active" || fields[3] !== "running")
      throw new Error("HYPE_SIBLING_LIST_INVALID");
    return fields[0];
  });
}

function hypeUnitProperties(raw: string): Record<string, string> {
  const props: Record<string, string> = {};
  for (const line of raw.trim().split(/\r?\n/)) {
    const at = line.indexOf("="), key = line.slice(0, at);
    if (at < 1 || !HYPE_PROPS.includes(key) || Object.hasOwn(props, key)) throw new Error("HYPE_SIBLING_UNIT_INVALID");
    props[key] = line.slice(at + 1);
  }
  if (Object.keys(props).length !== HYPE_PROPS.length) throw new Error("HYPE_SIBLING_UNIT_INVALID");
  return props;
}

/** A discovery result is a pin mismatch, never a replacement pin or LIVE proof. */
export async function observeInactiveHypeSibling(pin: RunnerPin, reads: HypeSiblingReads = hypeSiblingReads): Promise<PinnedDisplayObservation> {
  const unknown: PinnedDisplayObservation = {
    expectedSha: pin.sha, matchesCurrent: false, liveEnabled: false, monitorOnly: false,
    processActive: false, mode: "UNKNOWN", safetyState: "UNKNOWN", env: {},
    nativeEvidenceChecked: true, error: "PINNED_HYPE_SIBLING_UNVERIFIED",
    healthReason: "HYPEの別SHAサービスは未照合または複数稼働のため、稼働状態を確定できません。",
  };
  try {
    if (!SHA.test(pin.sha) || pin.serviceUnit !== "disdex-hype-long@" + pin.sha + ".service" ||
        pin.releaseRoot !== "/home/deploy/disdex-trading/releases/" + pin.sha) return unknown;
    const list = () => reads.systemctl(HYPE_LIST, 8192).then(activeHypeUnits);
    const show = (unit: string) => reads.systemctl(["show", unit, "--no-pager", "--property=" + HYPE_PROPS.join(",")], 16384).then(hypeUnitProperties);
    const units = await list();
    if (!units.length) {
      // A unit that restarted after the first observation is not stopped.
      const current = await show(pin.serviceUnit);
      if (current.Id !== pin.serviceUnit || !["inactive", "failed"].includes(current.ActiveState) ||
          current.MainPID !== "0" || (await list()).length !== 0) return unknown;
      return { ...unknown, error: undefined, safetyState: "STOPPED",
        healthReason: "登録pinのHYPEは停止中。別SHAの稼働サービスは検出されませんでした。" };
    }
    if (units.length !== 1 || units[0] === pin.serviceUnit) return unknown;
    const unit = units[0], actualSha = HYPE_UNIT.exec(unit)![1];
    const root = "/home/deploy/disdex-trading/releases/" + actualSha;
    const before = await show(unit), pid = Number(before.MainPID), cg = before.ControlGroup;
    if (before.Id !== unit || before.ActiveState !== "active" || before.SubState !== "running" ||
        !/^[1-9][0-9]*$/.test(before.MainPID) || !Number.isSafeInteger(pid) ||
        before.WorkingDirectory !== root || !cg.startsWith("/system.slice/") || !cg.endsWith("/" + unit) ||
        cg.split("/").some(part => part === "." || part === "..")) return unknown;
    const [cwd, marker, members] = await Promise.all([
      reads.cwd(pid), reads.text(root + "/.disdex-release-sha"),
      reads.text("/sys/fs/cgroup" + cg + "/cgroup.procs"),
    ]);
    if (cwd !== root || marker.trim() !== actualSha || !/^[0-9]+(?:\s+[0-9]+)*\s*$/.test(members) ||
        !members.trim().split(/\s+/).includes(before.MainPID)) return unknown;
    const after = await show(unit);
    const finalUnits = await list();
    if (HYPE_PROPS.some(key => after[key] !== before[key]) || await reads.cwd(pid) !== root ||
        finalUnits.length !== 1 || finalUnits[0] !== unit) return unknown;
    return { ...unknown, runtimeSha: actualSha, mainPid: pid, processActive: true,
      safetyState: "PIN_MISMATCH", error: undefined,
      healthReason: "登録pinとは別SHAのHYPEサービス稼働を確認。pin不一致のため、運転モード・新規注文可否は未確認。" };
  } catch { return unknown; }
}

export async function observePinnedDisplay(id: RunnerPinId, pin: RunnerPin, now=Date.now()): Promise<PinnedDisplayObservation> {
  const base: PinnedDisplayObservation = {expectedSha:pin.sha, matchesCurrent:false,liveEnabled:false,monitorOnly:false,processActive:false,env:{}};
  try {
    const marker=(await readFile(pin.releaseRoot+"/.disdex-release-sha","utf8")).trim();
    if (marker!==pin.sha) throw new Error("PINNED_DISPLAY_MARKER_MISMATCH");
    const {stdout}=await exec("systemctl",["show",pin.serviceUnit,"--no-pager","--property=ActiveState,SubState,MainPID,WorkingDirectory,ControlGroup"],{timeout:4000,maxBuffer:16384});
    const props=Object.fromEntries(stdout.split(/\r?\n/).filter(v=>v.includes("=")).map(v=>[v.slice(0,v.indexOf("=")),v.slice(v.indexOf("=")+1)]));
    const pid=Number(props.MainPID);
    if(props.ActiveState!=="active" || props.SubState!=="running" || !Number.isInteger(pid) || pid<=0) {
      if (id === "HYPE_TREND_LONG") {
        if (["inactive", "failed"].includes(props.ActiveState)) return observeInactiveHypeSibling(pin);
        return { ...base, mode: "UNKNOWN", safetyState: "UNKNOWN", nativeEvidenceChecked: true,
          healthReason: "HYPEのプロセス状態を確定できません。" };
      }
      return {...base,safetyState:"STOPPED",healthReason:"Runner停止中（発注可否は未認証）"};
    }
    if(props.WorkingDirectory!==pin.releaseRoot || await readlink("/proc/"+pid+"/cwd")!==pin.releaseRoot) throw new Error("PINNED_DISPLAY_PROCESS_MISMATCH");
    const env=displayEnvironment(await readFile("/proc/"+pid+"/environ"));
    const nativePaths=nativeDisplayPaths(id);
    const processBase={...base,runtimeSha:pin.sha,mainPid:pid,processActive:true,env,
      ...(nativePaths ? {nativeEvidenceChecked:true} : {})};
    // TSX ticks name their Node child. Membership and cwd must be checked
    // against this exact running unit, rather than trusting a supplied PID.
    async function membersFor(raw: Obj) {
      if (!Number.isSafeInteger(raw.mainPid) || raw.mainPid===pid) return [pid];
      const cg=props.ControlGroup;
      if (!cg?.startsWith("/system.slice/") || !cg.endsWith("/"+pin.serviceUnit) || cg.split("/").includes("..")) throw new Error("PINNED_CGROUP_INVALID");
      const pids=(await readFile("/sys/fs/cgroup"+cg+"/cgroup.procs","utf8")).trim().split(/\s+/).map(Number);
      if (!pids.includes(pid) || !pids.includes(Number(raw.mainPid)) || await readlink("/proc/"+Number(raw.mainPid)+"/cwd")!==pin.releaseRoot) throw new Error("PINNED_CHILD_PID_MISMATCH");
      return pids;
    }
    async function requireSameProcess() {
      const after=await exec("systemctl",["show",pin.serviceUnit,"--property=MainPID","--value"],{timeout:4000,maxBuffer:1024});
      if(Number(after.stdout.trim())!==pid || await readlink("/proc/"+pid+"/cwd")!==pin.releaseRoot) throw new Error("PINNED_PID_CHANGED");
    }
    if (nativePaths) {
      let tick: Obj | undefined;
      try { tick=await readObject(nativePaths.tick); }
      catch (error) {
        // Only a genuinely absent native tick may use the explicit monitor
        // path below. Unreadable/malformed evidence is not monitor proof.
        if ((error as NodeJS.ErrnoException).code!=="ENOENT") return {...processBase,
          safetyState:"STALE",error:"PINNED_NATIVE_TICK_UNAVAILABLE",healthReason:"現行Runnerの判定証跡を照合できません。"};
      }
      if (tick && tick.mode!=="MONITOR_ONLY") {
        try {
          const members=await membersFor(tick);
          const [state,heartbeat]=await Promise.all([
            readObject(nativePaths.state).catch(()=>undefined),
            readObject(nativePaths.heartbeat).catch(()=>undefined),
          ]);
          const holding=id==="QUALITY102_CAUSAL_V1" && tick.status==="held" && tick.reason===Q102_HELD_REASON;
          const stop=holding ? await readObject(Q102_STOP_OBSERVATION) : undefined;
          const evidence=validateNativeDisplayEvidence(id,pin,pid,tick,state,heartbeat,now,members,stop);
          if (holding) {
            await membersFor(tick);
            const latest=await readObject(nativePaths.tick);
            if (JSON.stringify(latest)!==JSON.stringify(tick)) throw new Error("PINNED_NATIVE_TICK_CHANGED");
          }
          await requireSameProcess();
          return {...processBase,...evidence};
        } catch (error) {
          const code=error instanceof Error && /^PINNED_NATIVE_[A-Z_]+$/.test(error.message)
            ? error.message : "PINNED_NATIVE_EVIDENCE_UNVERIFIED";
          return {...processBase,safetyState:"STALE",error:code,
            healthReason:"現行Runnerの判定・状態・稼働時刻が未取得または不一致。"};
        }
      }
    }
    // Routing only: the H48 observer independently verifies its actual
    // entrypoint, source contract, journal and tick before reporting LIVE.
    if (id==="HYPE_TREND_LONG" && env.DISDEX_H48_MODE==="LIVE" && env.DISDEX_H48_RUNTIME_SHA===pin.sha) return processBase;
    const path=monitorEvidencePath(id,pin,env);
    if (!path) return processBase;
    try {
      const raw=await readObject(path);
      const members=await membersFor(raw);
      const updatedAt=validateMonitorEvidence(id,pin,pid,raw,now,members);
      await requireSameProcess();
      return {...processBase,monitorOnly:true,mode:"MONITOR_ONLY",matchesCurrent:true,updatedAt,
        monitorState:raw,safetyState:"MONITOR_ONLY",healthReason:"現行pin・実プロセス・監視データ一致。新規注文は未許可。"};
    } catch {
      return {...processBase,monitorOnly:true,mode:"MONITOR_ONLY",safetyState:"STALE",
        healthReason:"現行Runnerの監視証跡が未取得または不一致。新規注文は未許可。"};
    }
  } catch {
    return {...base,error:"PINNED_DISPLAY_PROCESS_UNVERIFIED",healthReason:"実Runnerプロセスを照合できません。"};
  }
}

export async function loadPinnedDisplayObservation(id: RunnerPinId, now=Date.now()) {
  const pins=await loadReadOnlyRunnerPins();
  return observePinnedDisplay(id,pins.runners[id],now);
}
