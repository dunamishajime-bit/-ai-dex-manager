import { execFile } from "node:child_process";
import { lstat, readFile, readlink } from "node:fs/promises";
import { promisify } from "node:util";
import { attestH48Stop8IssuanceReceipt, H48_STOP8_ROOT_DIR } from "@/lib/hype-h48-stop8-root-authority";
import { readRunnerOrderPermit, runnerOrderPermitPath, runnerOrderPermitSha256 } from "@/lib/runner-order-permit";
import { summarizeOrderAvailability, type RunnerOrderObservation } from "@/lib/hp-order-availability";
import { loadPinnedHypeTickObservation } from "./hype-pinned-tick-observability";
import { loadReadOnlyRunnerPins } from "./read-only-runner-pin-telemetry";
import { RUNNER_PIN_PREFIX } from "./runner-pin-manifest";

import { observePinnedDisplay, type PinnedDisplayObservation } from "./pinned-runtime-display";
import { Q102_HELD_REASON } from "./pinned-native-runtime-display";

const exec = promisify(execFile);
const RELEASE_ROOT = "/home/deploy/disdex-trading/releases/";
const HOLD = "/var/lib/disdex/shared/kill-switch.json";
const TICKS = "/var/lib/disdex/runner-health/ticks/";
const HYPE = "HYPE_TREND_LONG";
export const V4_HP_TICK_MAX_AGE_MS = 180_000;
const RUNNERS = [
  ["V4", "V12_V4", "v12-v4", V4_HP_TICK_MAX_AGE_MS],
  ["V52", "V52", "v52", 300_000],
  ["PENGU", "PENGU_V8", "pengu-v8", 3_900_000],
  ["Q102", "QUALITY102_CAUSAL_V1", "quality102-causal-v1", 3_900_000],
  ["IDLE", "IDLE_PRIORITY_SHORT", "idle-priority-short", 600_000],
  ["HYPE", HYPE, "hype-trend-long", 300_000],
  ["FET", "FET_BRK48_RESIDUAL", "fet-brk48-residual", 300_000],
] as const;
const SHA = /^[0-9a-f]{40}$/;
type Json = Record<string, unknown>;

function object(raw: Buffer): Json {
  const value: unknown = JSON.parse(raw.toString("utf8"));
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("HP_ORDER_JSON_INVALID");
  return value as Json;
}

async function immutable(path: string) {
  const before = await lstat(path);
  if (!before.isFile() || before.uid !== 0 || before.gid !== 0 || (before.mode & 0o222) !== 0
    || before.size <= 0 || before.size > 65_536) throw new Error("HP_ORDER_EVIDENCE_UNTRUSTED");
  const bytes = await readFile(path);
  const after = await lstat(path);
  if (before.ino !== after.ino || before.dev !== after.dev || before.size !== after.size
    || before.mtimeMs !== after.mtimeMs) throw new Error("HP_ORDER_EVIDENCE_CHANGED");
  return bytes;
}

export function matchesHpOperation(permit: Json, bundle: Json, plan: Json, sha: string, origin?: string) {
  if (permit.operation === "HYPE_STABLE4_H48_STOP8_LIVE") return bundle.operation === permit.operation;
  return permit.operation === "SEALED_HYPE_STRATEGY_SWITCH"
    && bundle.operation === permit.operation && plan.operation === permit.operation
    && plan.schema === "disdex-h48-stop8-certificate-plan/v3" && plan.sourceSha === sha
    && plan.scope === HYPE && plan.policy === permit.policy && bundle.policy === permit.policy
    && plan.residentStopRequired === true && plan.stopReduceOnly === true
    && plan.stopTriggerPct === 8 && plan.stopOrderType === "STOP_MARKET"
    && plan.separateOrderPermitRequired === true
    && !!origin && /^[a-f0-9]{64}$/.test(origin) && plan.originPlan === origin;
}

export function installedOrigin(start: string, reload: string) {
  const key = "DISDEX_FKP_ORIGIN_PLAN_SHA256=";
  if (reload !== "no" || start.split(key).length !== 2) return undefined;
  return /\sDISDEX_FKP_ORIGIN_PLAN_SHA256=([0-9a-f]{64})\s/.exec(start)?.[1];
}

async function hypePermit(sha: string, origin: string | undefined, hold: Json, digest: string, now: number) {
  if (hold.active !== true || hold.scope !== "GLOBAL" || hold.action !== "HOLD_PROTECTED") return null;
  const mirror = H48_STOP8_ROOT_DIR + "/runtime-public-evidence";
  const [root, raw, plan, receipt] = await Promise.all([
    immutable(H48_STOP8_ROOT_DIR + "/" + sha + ".json"),
    immutable(H48_STOP8_ROOT_DIR + "/" + sha + ".order-enable.json"),
    immutable(H48_STOP8_ROOT_DIR + "/" + sha + ".plan.json"),
    immutable(mirror + "/h48-stop8-issuance/" + sha + ".json"),
  ]);
  const permit = object(raw);
  const bundle = object(root);
  const planSha256 = runnerOrderPermitSha256(plan);
  const certificateSha256 = runnerOrderPermitSha256(root);
  // This is a display readback of the exact installed Root v2 permit and
  // receipt. The native Runner remains responsible for signature and order
  // authorization, including checks repeated at the point of submission.
  if (permit.schema !== "disdex-h48-stop8-scoped-order-permit/v2"
    || permit.approvedSha !== sha || permit.planSha256 !== planSha256
    || permit.killSwitchSha256 !== digest || object(plan).killSwitchSha256 !== digest
    || permit.certificateSha256 !== certificateSha256
    || permit.scope !== HYPE || permit.policy !== "H48_R4_RESIDENT_STOP8" || permit.ordersEnabled !== true
    || !matchesHpOperation(permit, bundle, object(plan), sha, origin)
    || bundle.schema !== "disdex-h48-stop8-root-owner-bundle/v2" || bundle.scope !== HYPE
    || bundle.approvedSha !== sha || bundle.planSha256 !== planSha256 || bundle.approvalId !== permit.approvalId
    || typeof bundle.approvalId !== "string" || typeof bundle.issuedAt !== "number"
    || typeof bundle.expiresAt !== "number" || typeof permit.issuedAt !== "number" || typeof permit.expiresAt !== "number"
    || ![bundle.issuedAt, bundle.expiresAt, permit.issuedAt, permit.expiresAt].every(Number.isSafeInteger)
    || permit.issuedAt <= 0 || permit.issuedAt > now || now >= permit.expiresAt
    || bundle.issuedAt <= 0 || bundle.issuedAt > now || now >= bundle.expiresAt
    || permit.expiresAt - permit.issuedAt > 86_400_000) return null;
  attestH48Stop8IssuanceReceipt({
    receipt: object(receipt), rawBytes: receipt, certificateSha256, approvedSha: sha,
    planSha256, approvalId: bundle.approvalId, issuedAt: bundle.issuedAt,
  });
  return Math.min(bundle.expiresAt, permit.expiresAt);
}

async function runnerPermit(scope: Exclude<typeof RUNNERS[number][1], typeof HYPE>, sha: string, now: number) {
  const id = object(await immutable(runnerOrderPermitPath(sha, scope)));
  const value = await readRunnerOrderPermit({
    runtimeSha: sha, runner: scope, scope, operation: `${scope}_SCOPED_ORDER_ENABLE`,
    planSha256: String(id.planSha256 ?? ""), approvalId: String(id.approvalId ?? ""), now,
  });
  return value.expiresAt;
}

async function activeRunnerUnits() {
  const { stdout } = await exec("/usr/bin/systemctl", [
    "list-units", "--plain", "--no-legend", "--type=service",
    "--state=active,activating,reloading,deactivating",
    ...RUNNERS.map(([, scope]) => RUNNER_PIN_PREFIX[scope] + "@*.service"),
  ], { timeout: 4000, maxBuffer: 16_384 });
  return stdout.split(/\r?\n/).map(line => line.trim().split(/\s+/)[0]).filter(Boolean);
}

export function completeTick(row: RunnerOrderObservation, tick: Json | null, scope: string, unit: string,
  root: string, pids: string[], now: number, maxAge: number): RunnerOrderObservation {
  if (!tick || tick.schema !== "disdex-runner-tick/v1" || tick.runnerId !== scope
    || tick.expectedSha !== row.sourceSha || tick.runtimeSha !== row.sourceSha
    || tick.serviceUnit !== unit || tick.workingDirectory !== root
    || !Number.isSafeInteger(tick.mainPid) || !pids.includes(String(tick.mainPid))
    || tick.mode === "MONITOR_ONLY" || typeof tick.status !== "string" || tick.outcome !== tick.status) return row;
  const at = tick.tickCompletedAt;
  const started = tick.tickStartedAt;
  if (typeof at !== "number" || !Number.isSafeInteger(at) || typeof started !== "number"
    || !Number.isSafeInteger(started) || started <= 0 || at < started || at > now
    || now - at > maxAge) return { ...row, decision: "STALE" };
  const decision = tick.status === "market-closed" ? "MARKET_CLOSED"
    : tick.status === "no-signal" || [
      "NO_H48_ENTRY_CANDIDATE", "NO_NATIVE_ENTRY_CANDIDATES", "QUALITY102_CAUSAL_V4_NO_SIGNAL",
      "IDLE_GENERIC_CANDIDATE_NOT_SELECTED_ROUTE", "IDLE_NO_GENERIC_CANDIDATE",
      "PENGU V8 base Long/Short conditions are not active.",
    ].includes(String(tick.reason)) ? "NO_SIGNAL"
    : ["blocked", "blocked-local", "held", "locked", "failed", "manual-review", "HOLD_PROTECTED"].includes(tick.status) ? "BLOCKED"
    : "REPORTED";
  // Preserve the blocking decision. Only expose a fixed category, never raw diagnostic details.
  const wait = tick.newOrdersAllowed === false && typeof tick.reason === "string" && decision === "BLOCKED"
    ? scope === "V12_V4" && tick.status === "blocked" && /^V4_RATE_BUDGET_RECONCILIATION_BLOCKED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:[0-9]+$/.test(tick.reason)
      ? "API_WAIT" : scope === "IDLE_PRIORITY_SHORT" && tick.status === "locked" && tick.reason === "IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY"
      ? "ACCOUNT_WAIT" : scope === "V12_V4" && tick.status === "blocked" && tick.reason === "V4_ENTRY_ADMISSION_HOLD:MIN_LIFT_BLOCKED"
      ? "SIZE_HOLD" : undefined
    : undefined;
  const decisionReason = typeof tick.reason === "string" && /^[A-Z][A-Z0-9_]{1,100}$/.test(tick.reason)
    ? tick.reason : undefined;
  return { ...row, tickAt: at, decision, decisionReason, ...(wait ? { wait } : {}),
    runnerReportsNewOrdersAllowed: typeof tick.newOrdersAllowed === "boolean" ? tick.newOrdersAllowed : null };
}

export function classifyQ102Holding(row: RunnerOrderObservation, proof: PinnedDisplayObservation | null,
  parentPid: number): RunnerOrderObservation {
  if (row.name !== "Q102" || row.decision !== "BLOCKED" || row.process !== "RUNNING"
    || row.decisionReason !== Q102_HELD_REASON || row.runnerReportsNewOrdersAllowed !== false) return row;
  const verified = proof?.matchesCurrent && proof.processActive && !proof.monitorOnly
    && proof.mainPid === parentPid && proof.expectedSha === row.sourceSha && proof.runtimeSha === row.sourceSha
    && proof.safetyState === "POSITION_HELD" && proof.updatedAt === row.tickAt && proof.decisionReason === Q102_HELD_REASON;
  return { ...row, decision: verified ? "POSITION_HELD" : "HOLDING_UNVERIFIED" };
}

export async function loadHpRunnerOrderObservation() {
  const [pins, units, holdBytes] = await Promise.all([
    loadReadOnlyRunnerPins(), activeRunnerUnits(), readFile(HOLD),
  ]);
  const hold = object(holdBytes);
  const digest = runnerOrderPermitSha256(holdBytes);
  const origins = new Map<string, string>();
  const runners = await Promise.all(RUNNERS.map(async ([name, scope, tickName, maxAge]) => {
    let row: RunnerOrderObservation = {
      name, process: "UNKNOWN", sourceSha: null, permitExpiresAt: null, tickAt: null,
      decision: "UNKNOWN", runnerReportsNewOrdersAllowed: null,
    };
    try {
      const prefix = RUNNER_PIN_PREFIX[scope];
      const siblings = units.filter(unit => unit.startsWith(prefix + "@"));
      if (!siblings.length) return { ...row, process: "STOPPED" as const };
      if (siblings.length !== 1) return row;
      const [unit] = siblings;
      const sha = unit.slice(prefix.length + 1, -".service".length);
      if (!SHA.test(sha) || unit !== `${prefix}@${sha}.service`
        || (scope !== HYPE && unit !== pins.runners[scope].serviceUnit)) return row;
      const root = RELEASE_ROOT + sha;
      const [{ stdout }, marker] = await Promise.all([
        exec("/usr/bin/systemctl", ["show", unit, "--property=ActiveState,SubState,MainPID,ControlGroup,WorkingDirectory,NeedDaemonReload,ExecStart"],
          { timeout: 4000, maxBuffer: 16_384 }),
        readFile(root + "/.disdex-release-sha", "utf8"),
      ]);
      const values = Object.fromEntries(stdout.split(/\r?\n/).filter(line => line.includes("=")).map(line => {
        const at = line.indexOf("=");
        return [line.slice(0, at), line.slice(at + 1)];
      }));
      const origin = installedOrigin(values.ExecStart ?? "", values.NeedDaemonReload);
      const pid = values.MainPID;
      const group = values.ControlGroup;
      if (values.ActiveState !== "active" || values.SubState !== "running" || !/^[1-9]\d*$/.test(pid)
        || values.WorkingDirectory !== root || marker.trim() !== sha
        || !group?.startsWith("/system.slice/") || !group.endsWith("/" + unit) || group.split("/").includes("..")
        || await readlink("/proc/" + pid + "/cwd") !== root) return row;
      const pids = (await readFile("/sys/fs/cgroup" + group + "/cgroup.procs", "utf8")).trim().split(/\s+/);
      if (!pids.includes(pid)) return row;
      row = { ...row, process: "RUNNING", sourceSha: sha };
      const tick = await readFile(TICKS + tickName + ".json").then(object).catch(() => null);
      const now = Date.now();
      // H48 has a different pin and a separate certificate and permit. Its
      // native entrypoint and journal are checked by the existing observer.
      const proof = scope === HYPE ? await loadPinnedHypeTickObservation(sha, now).catch(() => null) : null;
      const expiry = scope === HYPE ? (proof?.matchesCurrent ? await hypePermit(sha, origin, hold, digest, now).catch(() => null) : null)
        : await runnerPermit(scope, sha, now).catch(() => null);
      let updated = completeTick(row, tick, scope, unit, root, pids, now, maxAge);
      if (scope === "QUALITY102_CAUSAL_V1" && tick?.status === "held" && updated.decisionReason === Q102_HELD_REASON) {
        const proof = await observePinnedDisplay(scope, pins.runners[scope], now).catch(() => null);
        updated = classifyQ102Holding(updated, proof, Number(pid));
      }
      if (scope === HYPE && !proof?.matchesCurrent) return row;
      if ((scope === "V12_V4" || scope === "QUALITY102_CAUSAL_V1") && updated.tickAt !== null && tick) {
        const writer = String(tick.mainPid);
        const [currentUnits, currentMembers, writerCwd] = await Promise.all([
          activeRunnerUnits(),
          readFile("/sys/fs/cgroup" + group + "/cgroup.procs", "utf8"),
          readlink("/proc/" + writer + "/cwd"),
        ]);
        const members = currentMembers.trim().split(/\s+/);
        if (writerCwd !== root || !members.includes(writer) || !members.includes(pid)
          || !currentUnits.includes(unit) || currentUnits.filter(member => member.startsWith(prefix + "@")).length !== 1) return row;
      }
      if (await readlink("/proc/" + pid + "/cwd") !== root) return { ...row, process: "UNKNOWN" as const };
      if (origin && !["UNKNOWN", "STALE"].includes(updated.decision) && (scope !== HYPE || expiry !== null)) {
        origins.set(scope, origin);
      }
      return { ...updated, permitExpiresAt: updated.decision === "UNKNOWN" ? null : expiry };
    } catch { return row; }
  }));
  const currentHold = await readFile(HOLD);
  const sameHold = runnerOrderPermitSha256(currentHold) === digest;
  return summarizeOrderAvailability(
    sameHold ? runners : runners.map(row => ({ ...row, permitExpiresAt: null, runnerReportsNewOrdersAllowed: null })),
    sameHold && typeof hold.active === "boolean" && hold.scope === "GLOBAL" ? hold.active : null,
    sameHold && origins.size === RUNNERS.length && new Set(origins.values()).size === 1,
  );
}
