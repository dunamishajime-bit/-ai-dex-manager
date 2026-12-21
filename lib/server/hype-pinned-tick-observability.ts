import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { lstat, readFile, readlink } from "node:fs/promises";
import { dirname } from "node:path";
import { promisify } from "node:util";
import { validateH48ExecutionJournal } from "@/lib/hype-h48-execution-journal";

const execFileAsync = promisify(execFile);
const TICK_PATH = "/var/lib/disdex/runner-health/ticks/hype-trend-long.json";
const STATE_PATH = "/var/lib/disdex/hype-zec-long/runner.json";
const LEGACY_HEARTBEAT_PATH = "/var/lib/disdex/runner-health/heartbeats/hype-trend-long.json";
const MAX_TICK_AGE_MS = 35 * 60_000; // The runner makes a natural decision every ~15 min.
const FUTURE_SKEW_MS = 60_000;
const SHA = /^[a-f0-9]{40}$/;
const RELEASES = "/home/deploy/disdex-trading/releases/";
const H48_SCRIPT = "scripts/disdex-hype-h48-native-live.ts";
// Only producer bytes audited against the deployed H48 contract.
const H48_SCRIPT_BLOBS = new Set([
  "68543fb54efe6eada9d7930f5f1023ef6a17f864", // 83e0e60b
  "abb7b252c72df63bc9b84a494d1304bc57fd043e", // c5b94b99, canonical Margin Guard
  "41c3dbee12c2f12d9c7ef16c545d3ceed05043ea", // 6bce028e, H48 market-read successor
]);
const H48_TICK_AGE_MS = 5 * 60_000; // Native loop waits 15 seconds per cycle.
const H48_OUTCOMES = ["RESEARCH_RECORDED", "POSITION_PROTECTED", "ORDER_HANDOFF", "HOLD_PROTECTED"];

type Json = Record<string, unknown>;
type Service = { activeState: string; subState: string; mainPid: number; workingDirectory: string; processCwd: string;
  nativeEntrypointVerified?: boolean; producerPids?: readonly number[] };
type Observation = {
  runtimeSha?: string;
  expectedSha?: string;
  mode?: string;
  safetyState?: string;
  liveEnabled?: boolean;
  mainPid?: number;
  updatedAt?: number;
  healthReason?: string;
  matchesCurrent: boolean;
  error?: string;
  processActive?: boolean;
  monitorOnly?: boolean;
};

function record(value: unknown): Json | null {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Json : null;
}

/** Current H48 producer report, not an HP-issued trading certificate. */
export function assessPinnedHypeH48Tick(
  expectedSha: string, tick: unknown, journal: unknown, service: Service,
  releaseMarker: string, now: number,
): Observation {
  const t = record(tick);
  const root = RELEASES + expectedSha;
  const unit = "disdex-hype-long@" + expectedSha + ".service";
  const observed: Observation = { expectedSha, runtimeSha: typeof t?.runtimeSha === "string" ? t.runtimeSha : undefined,
    mainPid: service.mainPid, matchesCurrent: false, liveEnabled: false, monitorOnly: false,
    processActive: service.activeState === "active" && service.subState === "running", safetyState: "UNVERIFIED" };
  const deny = (code: string): Observation => ({ ...observed, healthReason: code, error: code });
  if (!SHA.test(expectedSha) || releaseMarker !== expectedSha) return deny("H48_PIN_RELEASE_MARKER_MISMATCH");
  if (!t || t.schema !== "disdex-runner-tick/v1" || t.runnerId !== "HYPE_TREND_LONG"
      || t.runtimeSha !== expectedSha || t.expectedSha !== expectedSha
      || t.serviceUnit !== unit || t.workingDirectory !== root) return deny("H48_PIN_TICK_IDENTITY_MISMATCH");
  let state: ReturnType<typeof validateH48ExecutionJournal>;
  try { state = validateH48ExecutionJournal(journal, expectedSha); }
  catch { return deny("H48_PIN_JOURNAL_INVALID"); }
  if (service.activeState === "inactive" && service.subState === "dead" && service.mainPid === 0
      && service.workingDirectory === root) return { ...observed, processActive: false, safetyState: "STOPPED",
    healthReason: "H48 Runner停止。journal.mode=" + state.mode + (state.reviewReason ? "; reviewReason=" + state.reviewReason : ""),
    error: "H48_PIN_SERVICE_STOPPED" };
  if (!observed.processActive || !Number.isSafeInteger(service.mainPid) || service.mainPid <= 0
      || service.workingDirectory !== root || service.processCwd !== root
      || !Number.isSafeInteger(t.mainPid) || typeof t.mainPid !== "number" || t.mainPid <= 0
      || !(service.producerPids ?? [service.mainPid]).includes(t.mainPid)) return deny("H48_PIN_PROCESS_IDENTITY_MISMATCH");
  if (service.nativeEntrypointVerified !== true) return deny("H48_PIN_ENTRYPOINT_CONTRACT_UNVERIFIED");
  const completed = finiteTimestamp(t.tickCompletedAt), started = finiteTimestamp(t.tickStartedAt);
  if (completed === null || started === null || !Number.isSafeInteger(completed) || !Number.isSafeInteger(started)
      || completed < started || completed > now + 10_000 || started > now + 10_000) return deny("H48_PIN_TICK_TIMESTAMP_INVALID");
  if (now - completed > H48_TICK_AGE_MS || now - started > H48_TICK_AGE_MS) return {
    ...deny("H48_PIN_TICK_STALE"), safetyState: "STALE", updatedAt: completed };
  if (typeof t.status !== "string" || !H48_OUTCOMES.includes(t.status) || t.outcome !== t.status
      || typeof t.newOrdersAllowed !== "boolean" || (t.mode !== undefined && t.mode !== "LIVE")) return deny("H48_PIN_TICK_OUTCOME_INVALID");
  for (const key of ["ordersSent", "cancelsSent", "positionChangesSent"]) {
    const value = t[key];
    if (value !== undefined && (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0)) return deny("H48_PIN_TICK_COUNTER_INVALID");
  }
  // This exact producer only reports true after its own Root authorization
  // read, FLAT/RESEARCH_RECORDED checks and market-data checks. HP reports the
  // bool; it neither reissues that authorization nor upgrades unknown evidence.
  const liveEnabled = state.mode === "FLAT" && state.pending === null && state.reviewReason === null
    && t.status === "RESEARCH_RECORDED" && t.newOrdersAllowed === true;
  const review = state.mode === "MANUAL_REVIEW" || state.pending !== null;
  const note = "H48 Native Runner自身の現在報告を照合。journal.mode=" + state.mode
    + "; tick.status=" + t.status + "; newOrdersAllowed=" + t.newOrdersAllowed
    + (state.reviewReason ? "; reviewReason=" + state.reviewReason : "")
    + "。HPによる注文権限の認証・発行は行っていません。";
  return { ...observed, runtimeSha: expectedSha, mode: "LIVE", matchesCurrent: true, liveEnabled,
    updatedAt: completed, safetyState: review ? "REVIEW_REQUIRED" : t.status === "HOLD_PROTECTED"
      ? "BLOCKED" : liveEnabled ? "HEALTHY" : "UNVERIFIED", healthReason: note };
}

export function matchesH48EntrypointContract(source: Buffer): boolean {
  const blob = createHash("sha1").update("blob " + source.byteLength + "\0").update(source).digest("hex");
  return H48_SCRIPT_BLOBS.has(blob);
}

export function matchesH48EntrypointArgs(args: readonly string[], releaseRoot: string): boolean {
  if (!/^\/(?:[^/]+\/)*(?:node|nodejs)$/.test(args[0] ?? "")) return false;
  let at = 1;
  const bootstrap = (value: string, file: string) =>
    value.startsWith("/") && !value.split("/").includes("..") && value.endsWith("/node_modules/tsx/dist/" + file);
  while (at < args.length && args[at].startsWith("-")) {
    const flag = args[at++];
    if (["--enable-source-maps", "--no-warnings", "--no-deprecation"].includes(flag)) continue;
    if (flag === "--require" || flag === "-r") {
      if (!bootstrap(args[at++] ?? "", "preflight.cjs")) return false;
    } else if (flag === "--import") {
      const value = args[at++] ?? "";
      if (!value.startsWith("file://") || !bootstrap(value.slice(7), "loader.mjs")) return false;
    } else return false; // In particular, node -e/-p are not a native entrypoint.
  }
  const entry = args[at];
  // A tsx launcher has exactly one positional script. Extra arguments are not
  // accepted by the native daemon, so another script cannot hide its name.
  if (entry === releaseRoot + "/node_modules/.bin/tsx" || bootstrap(entry ?? "", "cli.mjs")) at++;
  return args.length === at + 1 && [H48_SCRIPT, "./" + H48_SCRIPT, releaseRoot + "/" + H48_SCRIPT].includes(args[at]);
}

async function readH48Journal(expectedSha: string): Promise<Json> {
  const path = "/var/lib/disdex/hype-h48/live/" + expectedSha + "/journal.json";
  const parent = await lstat(dirname(path));
  if (!parent.isDirectory() || parent.isSymbolicLink() || (parent.mode & 0o022) !== 0) throw new Error("H48_PIN_JOURNAL_PARENT_UNTRUSTED");
  const before = await lstat(path);
  if (!before.isFile() || before.isSymbolicLink() || (before.mode & 0o077) !== 0
      || before.size <= 0 || before.size > 400 * 1024) throw new Error("H48_PIN_JOURNAL_FILE_UNTRUSTED");
  const raw = await readFile(path, "utf8");
  const after = await lstat(path);
  if (!after.isFile() || after.isSymbolicLink() || before.ino !== after.ino || before.dev !== after.dev
      || before.size !== after.size || before.mtimeMs !== after.mtimeMs) throw new Error("H48_PIN_JOURNAL_CHANGED_DURING_READ");
  const value = record(JSON.parse(raw));
  if (!value) throw new Error("H48_PIN_JOURNAL_INVALID");
  return value;
}
function finiteTimestamp(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

/**
 * Read-only display classification. The v1 pin/tick records are NEVER an
 * order-enable certificate. In particular, even a valid LIVE-mode process is
 * only "running / order permission unverified" until strict v2 evidence exists.
 */
export function assessPinnedHypeTick(
  expectedSha: string,
  tick: unknown,
  runner: unknown,
  service: Service,
  releaseMarker: string,
  oldHeartbeat: unknown,
  now: number,
): Observation {
  const t = record(tick), state = record(runner), hb = record(oldHeartbeat);
  const unit = "disdex-hype-long@" + expectedSha + ".service";
  const root = RELEASES + expectedSha;
  const tickAt = finiteTimestamp(t?.tickCompletedAt);
  const startAt = finiteTimestamp(t?.tickStartedAt);
  const updatedAt = finiteTimestamp(state?.updatedAt);
  const ageMs = tickAt === null ? null : now - tickAt;
  const observed: Observation = {
    runtimeSha: typeof t?.runtimeSha === "string" ? t.runtimeSha : undefined,
    expectedSha,
    mode: typeof state?.mode === "string" ? state.mode : undefined,
    safetyState: "UNVERIFIED",
    liveEnabled: false,
    mainPid: service.mainPid > 0 ? service.mainPid : undefined,
    updatedAt: tickAt ?? undefined,
    matchesCurrent: false,
  };
  const deny = (code: string): Observation => ({
    ...observed, safetyState: "UNVERIFIED", healthReason: code, error: code,
  });

  if (!SHA.test(expectedSha) || releaseMarker !== expectedSha) return deny("HYPE_PIN_RELEASE_MARKER_MISMATCH");
  if (!t || t.schema !== "disdex-runner-tick/v1") return deny("HYPE_PIN_TICK_UNAVAILABLE");
  if (t.runtimeSha !== expectedSha || t.expectedSha !== expectedSha ||
    t.serviceUnit !== unit || t.workingDirectory !== root || t.runnerId !== "HYPE_TREND_LONG") {
    return deny("HYPE_PIN_TICK_IDENTITY_MISMATCH");
  }
  if (!state || state.schema !== "disdex-hype-zec-long/v1" ||
    state.runtimeCommitSha !== expectedSha) return deny("HYPE_PIN_STATE_IDENTITY_MISMATCH");
  // A pinned service that is cleanly stopped is not "data unavailable".
  // Preserve its exact manual-review reason. Do not claim it is live, even
  // when its last tick and signed release markers match the expected SHA.
  if (service.activeState === "inactive" && service.subState === "dead" &&
    service.mainPid === 0 && service.workingDirectory === root) {
    const manualReview = typeof state.manualReview === "string" ? state.manualReview.trim() : "";
    return {
      ...observed,
      safetyState: "STOPPED",
      liveEnabled: false,
      matchesCurrent: false,
      mainPid: 0,
      healthReason: manualReview
        ? `HYPE Runner停止・手動確認: ${manualReview}。新規発注は未許可。実行SHAはpin/台帳と照合済み。`
        : "HYPE Runner停止中（systemd inactive/dead）。新規発注は未許可。",
      error: manualReview ? "HYPE_PIN_SERVICE_STOPPED_MANUAL_REVIEW" : "HYPE_PIN_SERVICE_STOPPED",
    };
  }
  if (service.activeState !== "active" || service.subState !== "running" ||
    !Number.isSafeInteger(service.mainPid) || service.mainPid <= 0 ||
    service.workingDirectory !== root || service.processCwd !== root ||
    t.mainPid !== service.mainPid) return deny("HYPE_PIN_PROCESS_IDENTITY_MISMATCH");
  if (tickAt === null || startAt === null || tickAt < startAt ||
    updatedAt === null || Math.abs(updatedAt - tickAt) > 120_000 ||
    ageMs === null || ageMs < -FUTURE_SKEW_MS) {
    return deny("HYPE_PIN_TICK_TIMESTAMP_INVALID");
  }
  if (ageMs > MAX_TICK_AGE_MS) {
    return {
      ...observed, safetyState: "STALE", healthReason: "HYPE判定tickが更新遅延しています（発注許可未確認）。",
      error: "HYPE_PIN_TICK_STALE",
    };
  }
  const legacyOtherSha = !!hb && hb.runtimeSha !== expectedSha;
  const currentBlocked = !!hb && hb.runtimeSha === expectedSha && hb.safetyState === "BLOCKED";
  const pending = !!state.pending || (typeof state.manualReview === "string" && state.manualReview.trim().length > 0);
  const note = [
    "新SHAのsystemd/PID/作業ディレクトリ・Runner state・判定tickを照合済み。",
    t.newOrdersAllowed === false ? "tick上の新規発注許可はfalse。" : "tickだけでは新規発注許可を認証できません。",
    legacyOtherSha ? "旧heartbeatは別SHAのため発注認証に利用不可。" : "",
    currentBlocked ? "現行heartbeatにBLOCKEDが記録されています。" : "",
    pending ? "Pending/手動確認が残っています。" : "",
  ].filter(Boolean).join(" ");
  return {
    ...observed,
    runtimeSha: expectedSha,
    mode: typeof state.mode === "string" ? state.mode : undefined,
    safetyState: currentBlocked ? "BLOCKED" : pending ? "REVIEW_REQUIRED" : "UNVERIFIED",
    matchesCurrent: true,
    healthReason: note,
  };
}

function properties(stdout: string): Record<string, string> {
  return Object.fromEntries(stdout.split(/\r?\n/).filter(line => line.includes("="))
    .map(line => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]));
}
async function readObject(path: string, maxBytes: number): Promise<Json> {
  const stat = await lstat(path);
  if (!stat.isFile() || stat.isSymbolicLink() || stat.size <= 0 || stat.size > maxBytes ||
    (stat.mode & 0o022) !== 0) throw new Error("HYPE_PIN_EVIDENCE_UNTRUSTED_FILE");
  const parsed = record(JSON.parse(await readFile(path, "utf8")));
  if (!parsed) throw new Error("HYPE_PIN_EVIDENCE_INVALID");
  return parsed;
}

export async function loadPinnedHypeTickObservation(expectedSha: string, now = Date.now()): Promise<Observation> {
  if (!SHA.test(expectedSha)) return { matchesCurrent: false, liveEnabled: false, error: "HYPE_PIN_SHA_INVALID" };
  const unit = "disdex-hype-long@" + expectedSha + ".service";
  const releaseRoot = RELEASES + expectedSha;
  const [tick, releaseMarker, details] = await Promise.all([
    readObject(TICK_PATH, 64 * 1024),
    readFile(releaseRoot + "/.disdex-release-sha", "utf8"),
    execFileAsync("systemctl", ["show", unit, "--no-pager",
      "--property=ActiveState,SubState,MainPID,WorkingDirectory,ControlGroup"], { timeout: 5000, maxBuffer: 8192 }),
  ]);
  const p = properties(details.stdout);
  const mainPid = Number(p.MainPID ?? 0);
  const processCwd = Number.isSafeInteger(mainPid) && mainPid > 0
    ? await readlink("/proc/" + mainPid + "/cwd").catch(() => "") : "";
  const service: Service = {
    activeState: p.ActiveState ?? "", subState: p.SubState ?? "",
    mainPid, workingDirectory: p.WorkingDirectory ?? "", processCwd,
  };
  async function nativeArg(pid: number) {
    if (!Number.isSafeInteger(pid) || pid <= 0) return false;
    const args = (await readFile("/proc/" + pid + "/cmdline", "utf8")).split("\0");
    // /proc cmdline has a trailing NUL, not an extra program argument.
    if (args.at(-1) === "") args.pop();
    return matchesH48EntrypointArgs(args, releaseRoot);
  }
  const producerPids = [mainPid];
  const cg = p.ControlGroup;
  const child = tick.mainPid;
  if (typeof child === "number" && Number.isSafeInteger(child) && child > 0 && child !== mainPid
      && cg?.startsWith("/system.slice/") && cg.endsWith("/" + unit) && !cg.split("/").includes("..")) {
    const members = (await readFile("/sys/fs/cgroup" + cg + "/cgroup.procs", "utf8").catch(() => ""))
      .trim().split(/\s+/).map(Number);
    if (members.includes(mainPid) && members.includes(child)
        && await readlink("/proc/" + child + "/cwd").catch(() => "") === releaseRoot) producerPids.push(child);
  }
  const [mainNative, producerNative] = await Promise.all([
    nativeArg(mainPid).catch(() => false),
    typeof child === "number" && producerPids.includes(child) ? nativeArg(child).catch(() => false) : false,
  ]);
  if (mainNative || producerNative) {
    try {
      const sourcePath = releaseRoot + "/" + H48_SCRIPT;
      const before = await lstat(sourcePath);
      if (!before.isFile() || before.isSymbolicLink() || (before.mode & 0o022) !== 0
          || before.size <= 0 || before.size > 128 * 1024) throw new Error("H48_PIN_SOURCE_UNTRUSTED");
      const source = await readFile(sourcePath);
      const after = await lstat(sourcePath);
      if (!after.isFile() || after.isSymbolicLink() || before.ino !== after.ino || before.dev !== after.dev
          || before.size !== after.size || before.mtimeMs !== after.mtimeMs) throw new Error("H48_PIN_SOURCE_CHANGED");
      const journal = await readH48Journal(expectedSha);
      const result = assessPinnedHypeH48Tick(expectedSha, tick, journal, {
        ...service, producerPids, nativeEntrypointVerified: producerNative && matchesH48EntrypointContract(source),
      }, releaseMarker.trim(), now);
      const current = await execFileAsync("systemctl", ["show", unit, "--property=MainPID", "--value"], { timeout: 5000, maxBuffer: 1024 });
      if (Number(current.stdout.trim()) !== mainPid || await readlink("/proc/" + mainPid + "/cwd") !== releaseRoot
          || typeof child !== "number" || await readlink("/proc/" + child + "/cwd") !== releaseRoot) throw new Error("H48_PIN_PROCESS_CHANGED");
      return result;
    } catch (error) {
      const code = error instanceof Error && /^H48_PIN_[A-Z_]+$/.test(error.message)
        ? error.message : "H48_PIN_NATIVE_EVIDENCE_UNAVAILABLE";
      return { expectedSha, runtimeSha: expectedSha, mainPid, matchesCurrent: false,
        liveEnabled: false, monitorOnly: false, processActive: service.activeState === "active" && service.subState === "running",
        safetyState: "UNVERIFIED", error: code, healthReason: code };
    }
  }
  const [state, oldHeartbeat] = await Promise.all([
    readObject(STATE_PATH, 400 * 1024),
    readObject(LEGACY_HEARTBEAT_PATH, 64 * 1024).catch(() => null),
  ]);
  return assessPinnedHypeTick(expectedSha, tick, state, service, releaseMarker.trim(), oldHeartbeat, now);
}
