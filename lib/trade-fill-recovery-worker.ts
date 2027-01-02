import { createHash, randomUUID } from "node:crypto";
import { constants } from "node:fs";
import { execFile } from "node:child_process";
import { lstat, mkdir, open, readFile, readdir, rename, rm } from "node:fs/promises";
import { dirname, join, posix } from "node:path";
import { promisify } from "node:util";
import { classifyAsterRateBudgetFailure } from "./disdex-aster-rate-budget-policy";
import { collectHypeRecoveryCandidates, collectV4RecoveryCandidates, buildRecoveredTradeFillEvent,
  cancelledEntryTradeWindow, triggeredStopTradeWindow, RECOVERY_TRADE_PAGE_LIMIT,
  type RecoveryFillResult, type RecoveryOrderCandidate, type RecoveryTradeWindow } from "./trade-fill-recovery";
import { enqueueTradeFillNotification, tradeFillNotificationKey, type TradeFillNotificationEvent } from "./trade-fill-notification";
import { parseV4SystemdShow } from "./v12-v4-peer-service-attestation";

export const RECOVERY_SCHEMA = "disdex-trade-fill-recovery-state/v1";
type HypeRecoverySource = { sourceSha: string; planSha256: string; journalPath: string; stopIntentDirectory: string };
export type RecoveryConfig = {
  schema: "disdex-trade-fill-recovery-config/v1";
  baselineAt: number;
  statePath: string;
  spoolPath: string;
  maxQueriesPerCycle: number;
  pollIntervalMs: number;
  hype: HypeRecoverySource;
  hypeArchive?: HypeRecoverySource;
  hypePredecessors?: HypeRecoverySource[];
  hypeSourceBinding?: "ACTIVE_PIN";
  v4: { sourceSha: string; executionPath: string };
  v4SourceBinding?: "ACTIVE_PIN";
};
type OrderCheckpoint = { checkedAt: number; nextCheckAt: number; terminal: boolean; fingerprint: string;
  lastQueuedKey?: string; status?: string; errors?: number; reason?: string };
export type RecoveryState = { schema: typeof RECOVERY_SCHEMA; baselineAt: number; sourceIdentity: string;
  orders: Record<string, OrderCheckpoint>; updatedAt: number };
export type RecoveryInputs = { candidates: RecoveryOrderCandidate[]; issues: Array<{runner: string; reason: string}>;
  revisions: Record<string, string>; activeHypeSourceSha?: string | null; activeV4SourceSha?: string | null };
export type RecoveryDependencies = {
  now?: () => number;
  getOrder: (symbol: string, clientOrderId: string) => Promise<unknown>;
  getUserTrades?: (symbol: string, window: RecoveryTradeWindow) => Promise<unknown>;
  enqueue?: (event: TradeFillNotificationEvent) => Promise<void>;
  persist?: (state: RecoveryState) => Promise<void>;
};
const digest = (value: unknown) => createHash("sha256").update(JSON.stringify(value)).digest("hex");
function requireValue(ok: unknown, code: string): asserts ok { if (!ok) throw Error("FILL_RECOVERY_" + code); }
// Keep the established checkpoint identity across this HYPE cutover so the
// archived orders and a rollback to the prior collector reuse the same state.
function identity(config: RecoveryConfig) {
  return digest([config.hypeArchive ?? config.hype, config.v4, config.spoolPath, config.baselineAt]);
}
export function assertRecoveryReadOnlyRequest(input: Parameters<typeof fetch>[0], init?: Parameters<typeof fetch>[1]): void {
  const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
  const from = url.searchParams.get("startTime");
  const to = url.searchParams.get("endTime");
  const boundedTrades = url.pathname === "/fapi/v3/userTrades"
    && /^[A-Z0-9]+USDT$/.test(url.searchParams.get("symbol") ?? "")
    && from !== null && to !== null && /^\d{13}$/.test(from) && /^\d{13}$/.test(to)
    && Number(to) >= Number(from) && Number(to) - Number(from) <= 6 * 3_600_000 + 4_000
    && url.searchParams.get("limit") === String(RECOVERY_TRADE_PAGE_LIMIT);
  requireValue(init?.method === "GET" && init.body == null && url.origin === "https://fapi.asterdex.com" &&
    (url.pathname === "/fapi/v3/order" || boundedTrades) && !url.username && !url.password,
    "NON_READONLY_REQUEST_FORBIDDEN");
}
export function validateRecoveryConfig(value: unknown, nowMs = Date.now()): RecoveryConfig {
  const c = value as RecoveryConfig;
  requireValue(c && c.schema === "disdex-trade-fill-recovery-config/v1", "CONFIG_SCHEMA");
  requireValue(Number.isSafeInteger(c.baselineAt) && c.baselineAt > 0 && c.baselineAt <= nowMs, "CONFIG_BASELINE");
  requireValue(Number.isInteger(c.maxQueriesPerCycle) && c.maxQueriesPerCycle >= 1 && c.maxQueriesPerCycle <= 12, "CONFIG_QUERY_LIMIT");
  requireValue(Number.isInteger(c.pollIntervalMs) && c.pollIntervalMs >= 15_000 && c.pollIntervalMs <= 300_000, "CONFIG_INTERVAL");
  requireValue(c.hype && /^[a-f0-9]{40}$/.test(c.hype.sourceSha) && /^[a-f0-9]{64}$/.test(c.hype.planSha256), "CONFIG_HYPE_IDENTITY");
  requireValue(c.hypeArchive === undefined || (c.hypeArchive && c.hypeArchive.sourceSha !== c.hype.sourceSha &&
    /^[a-f0-9]{40}$/.test(c.hypeArchive.sourceSha) && /^[a-f0-9]{64}$/.test(c.hypeArchive.planSha256)),
    "CONFIG_HYPE_ARCHIVE_IDENTITY");
  requireValue(c.hypeSourceBinding === undefined || c.hypeSourceBinding === "ACTIVE_PIN", "CONFIG_HYPE_SOURCE_BINDING");
  const predecessors = c.hypePredecessors ?? [];
  requireValue(Array.isArray(predecessors) && predecessors.length <= 6, "CONFIG_HYPE_PREDECESSORS");
  const archived = [...(c.hypeArchive ? [c.hypeArchive] : []), ...predecessors];
  const sourceIds = new Set([c.hype.sourceSha]);
  for (const source of archived) {
    requireValue(source && /^[a-f0-9]{40}$/.test(source.sourceSha) && /^[a-f0-9]{64}$/.test(source.planSha256)
      && !sourceIds.has(source.sourceSha), "CONFIG_HYPE_ARCHIVE_IDENTITY");
    sourceIds.add(source.sourceSha);
    requireValue(source.journalPath === `/var/lib/disdex/hype-h48/live/${source.sourceSha}/journal.json`
      && source.stopIntentDirectory === `/var/lib/disdex/hype-h48/stop8/${source.sourceSha}`, "CONFIG_ARCHIVE_SCOPE");
  }
  requireValue(c.v4 && /^[a-f0-9]{40}$/.test(c.v4.sourceSha), "CONFIG_V4_IDENTITY");
  requireValue(c.v4SourceBinding === undefined || c.v4SourceBinding === "ACTIVE_PIN", "CONFIG_V4_SOURCE_BINDING");
  for (const p of [c.statePath, c.spoolPath, c.hype.journalPath, c.hype.stopIntentDirectory, c.v4.executionPath]) {
    requireValue(typeof p === "string" && p.startsWith("/var/lib/disdex/") && posix.resolve(p) === p, "CONFIG_PATH");
  }
  requireValue(c.statePath === "/var/lib/disdex/shared/trade-fill-notifications/recovery-state.json" &&
    c.spoolPath === "/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl", "CONFIG_WRITE_SCOPE");
  requireValue(c.hype.journalPath === `/var/lib/disdex/hype-h48/live/${c.hype.sourceSha}/journal.json` &&
    c.hype.stopIntentDirectory === `/var/lib/disdex/hype-h48/stop8/${c.hype.sourceSha}` &&
    c.v4.executionPath === "/var/lib/disdex/v12-v4/orders.json", "CONFIG_SOURCE_SCOPE");
  return c;
}
export async function readBoundedJson(path: string, maximumBytes = 32 * 1024 * 1024): Promise<unknown> {
  const metadata = await lstat(path);
  requireValue(metadata.isFile() && !metadata.isSymbolicLink() && metadata.size <= maximumBytes, "INPUT_FILE");
  const value = await readFile(path, "utf8");
  requireValue(Buffer.byteLength(value) <= maximumBytes, "INPUT_SIZE");
  return JSON.parse(value);
}
async function readHypeRecoverySource(source: HypeRecoverySource, baselineAt: number, nowMs: number) {
  const journal = await readBoundedJson(source.journalPath, 2 * 1024 * 1024);
  const stops: unknown[] = [];
  let entries: string[] = [];
  try {
    const dir = await lstat(source.stopIntentDirectory);
    requireValue(dir.isDirectory() && !dir.isSymbolicLink(), "STOP_DIRECTORY");
    entries = await readdir(source.stopIntentDirectory);
  } catch (error) { if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error; }
  requireValue(entries.length <= 1024, "STOP_FILE_LIMIT");
  for (const name of entries.sort()) {
    if (!name.endsWith(".json")) continue;
    requireValue(/^[a-f0-9]{40}\.json$/.test(name), "STOP_FILENAME");
    const item = await readBoundedJson(join(source.stopIntentDirectory, name), 128 * 1024) as Record<string, unknown>;
    requireValue(typeof item.positionId === "string" &&
      createHash("sha256").update(encodeURIComponent(item.positionId)).digest("hex").slice(0, 40) + ".json" === name,
      "STOP_FILENAME_IDENTITY");
    stops.push(item);
  }
  return { ...collectHypeRecoveryCandidates({ ...source, journal, stopIntents: stops, baselineAt, nowMs }),
    revision: String((journal as {revision?: unknown}).revision) };
}

type RunnerPin = { sha?: unknown; serviceUnit?: unknown; releaseRoot?: unknown };

export function resolvePinnedV4Sha(manifest: unknown, activeUnits: readonly string[]): string {
  const pins = manifest as { schema?: unknown; target?: unknown; runners?: Record<string, RunnerPin> } | null;
  requireValue((pins?.schema === "disdex-runner-pin-manifest/v1" || pins?.schema === "disdex-runner-pin-manifest/v2") &&
    pins.target === "professional-dismanager.net", "V4_RUNTIME_PIN_DOCUMENT");
  const v4 = pins.runners?.V12_V4;
  requireValue(v4 && typeof v4.sha === "string" && /^[a-f0-9]{40}$/.test(v4.sha), "V4_RUNTIME_PIN_IDENTITY");
  const sha = v4.sha;
  const unit = `disdex-v12-v4@${sha}.service`;
  requireValue(v4.serviceUnit === unit && v4.releaseRoot === `/home/deploy/disdex-trading/releases/${sha}` &&
    activeUnits.length === 1 && activeUnits[0] === unit, "V4_RUNTIME_PIN_MISMATCH");
  return sha;
}

async function readProtectedPin(path: string): Promise<unknown> {
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const stat = await file.stat();
    requireValue(stat.isFile() && stat.uid === 0 && (stat.mode & 0o022) === 0 &&
      stat.size > 0 && stat.size <= 128 * 1024, "V4_RUNTIME_PIN_FILE");
    const raw = await file.readFile();
    requireValue(raw.length === stat.size && (await file.stat()).mtimeMs === stat.mtimeMs, "V4_RUNTIME_PIN_CHANGED");
    return JSON.parse(raw.toString("utf8"));
  } finally { await file.close(); }
}

async function readPinnedV4Sha(): Promise<string> {
  const exec = promisify(execFile);
  const [pins, listing] = await Promise.all([
    readProtectedPin("/etc/disdex/runner-pins.json"),
    exec("/usr/bin/systemctl", ["list-units", "--no-legend", "--plain", "--no-pager",
      "--state=active,activating,reloading", "disdex-v12-v4@*.service"], { timeout: 5_000 }),
  ]);
  const units = listing.stdout.trim().split(/\r?\n/).filter(Boolean).map(line => line.trim().split(/\s+/, 1)[0]);
  const sha = resolvePinnedV4Sha(pins, units);
  const unit = `disdex-v12-v4@${sha}.service`;
  const { stdout } = await exec("/usr/bin/systemctl", ["show", unit, "--no-pager",
    "--property=Id,ActiveState,SubState,MainPID,WorkingDirectory,ExecStart"], { timeout: 5_000 });
  parseV4SystemdShow(stdout, unit, Date.now());
  return sha;
}

export function resolvePinnedHypeUnit(manifest: unknown, activeUnits: readonly string[]) {
  const pins = manifest as { schema?: unknown; target?: unknown; runners?: Record<string, RunnerPin> } | null;
  requireValue((pins?.schema === "disdex-runner-pin-manifest/v1" || pins?.schema === "disdex-runner-pin-manifest/v2") &&
    pins.target === "professional-dismanager.net", "HYPE_RUNTIME_PIN_DOCUMENT");
  const pin = pins.runners?.HYPE_TREND_LONG;
  requireValue(pin && typeof pin.sha === "string" && /^[a-f0-9]{40}$/.test(pin.sha), "HYPE_RUNTIME_PIN_IDENTITY");
  const unit = `disdex-hype-long@${pin.sha}.service`;
  const release = `/home/deploy/disdex-trading/releases/${pin.sha}`;
  requireValue(pin.serviceUnit === unit && pin.releaseRoot === release && activeUnits.length === 1
    && activeUnits[0] === unit, "HYPE_RUNTIME_PIN_MISMATCH");
  return { sourceSha: pin.sha, unit, release };
}

async function readPinnedHypeSource(): Promise<HypeRecoverySource> {
  const exec = promisify(execFile);
  const [manifest, listing] = await Promise.all([
    readProtectedPin("/etc/disdex/runner-pins.json"),
    exec("/usr/bin/systemctl", ["list-units", "--no-legend", "--plain", "--no-pager",
      "--state=active,activating,reloading", "disdex-hype-long@*.service"], { timeout: 5_000 }),
  ]);
  const units = listing.stdout.trim().split(/\r?\n/).filter(Boolean).map(line => line.trim().split(/\s+/, 1)[0]);
  const { sourceSha, unit, release } = resolvePinnedHypeUnit(manifest, units);
  const { stdout } = await exec("/usr/bin/systemctl", ["show", unit, "--no-pager",
    "--property=Id,ActiveState,SubState,MainPID,WorkingDirectory,ExecStart"], { timeout: 5_000 });
  const fields = Object.fromEntries(stdout.trim().split(/\r?\n/).map(line => {
    const index = line.indexOf("=");
    return [line.slice(0, index), line.slice(index + 1)];
  }));
  const args = fields.ExecStart?.match(/argv\[\]=([^;]+) ;/)?.[1].trim().split(/\s+/) ?? [];
  const plans = args.filter(arg => arg.startsWith("DISDEX_H48_PLAN_SHA256="));
  const planSha256 = plans[0]?.split("=")[1];
  requireValue(fields.Id === unit && fields.ActiveState === "active" && fields.SubState === "running"
    && /^[1-9][0-9]*$/.test(fields.MainPID ?? "") && fields.WorkingDirectory === release
    && args.filter(arg => arg.startsWith("DISDEX_H48_RUNTIME_SHA=")).join() === `DISDEX_H48_RUNTIME_SHA=${sourceSha}`
    && args.includes("scripts/disdex-hype-h48-native-live.ts")
    && plans.length === 1 && typeof planSha256 === "string" && /^[a-f0-9]{64}$/.test(planSha256),
    "HYPE_RUNTIME_PIN_SERVICE");
  return { sourceSha, planSha256, journalPath: `/var/lib/disdex/hype-h48/live/${sourceSha}/journal.json`,
    stopIntentDirectory: `/var/lib/disdex/hype-h48/stop8/${sourceSha}` };
}

async function readLiveHypeRecovery(config: RecoveryConfig, nowMs: number, resolvePin: () => Promise<HypeRecoverySource>) {
  if (config.hypeSourceBinding !== "ACTIVE_PIN") {
    return { ...await readHypeRecoverySource(config.hype, config.baselineAt, nowMs), sourceSha: config.hype.sourceSha };
  }
  try {
    const source = await resolvePin();
    const input = await readHypeRecoverySource(source, config.baselineAt, nowMs);
    requireValue(digest(source) === digest(await resolvePin()), "HYPE_RUNTIME_PIN_CHANGED");
    return { ...input, sourceSha: source.sourceSha };
  } catch (error) {
    const reason = error instanceof Error ? /^FILL_RECOVERY_(HYPE_RUNTIME_[A-Z_]+)$/.exec(error.message)?.[1] : undefined;
    return { candidates: [], issues: [{ runner: "HYPE", reason: reason ?? "HYPE_RUNTIME_SOURCE_UNAVAILABLE" }],
      revision: "unavailable", sourceSha: undefined };
  }
}

async function readV4RecoverySource(config: RecoveryConfig, nowMs: number, resolvePin: () => Promise<string>) {
  const followPin = config.v4SourceBinding === "ACTIVE_PIN";
  try {
    const sourceSha = followPin ? await resolvePin() : config.v4.sourceSha;
    const execution = await readBoundedJson(config.v4.executionPath);
    requireValue(!followPin || sourceSha === await resolvePin(), "V4_RUNTIME_PIN_CHANGED");
    return { ...collectV4RecoveryCandidates({ sourceSha, execution, baselineAt: config.baselineAt, nowMs }), sourceSha,
      revision: String((execution as { revision?: unknown } | null)?.revision) };
  } catch (error) {
    if (!followPin) throw error;
    const code = error instanceof Error ? /^FILL_RECOVERY_(V4_RUNTIME_PIN_[A-Z_]+)$/.exec(error.message)?.[1] : undefined;
    return { candidates: [], issues: [{ runner: "V4", reason: code ?? "V4_RUNTIME_SOURCE_UNAVAILABLE" }],
      revision: "unavailable", sourceSha: null };
  }
}

export async function readRecoveryInputs(config: RecoveryConfig, nowMs: number,
  resolveV4Pin: () => Promise<string> = readPinnedV4Sha,
  resolveHypePin: () => Promise<HypeRecoverySource> = readPinnedHypeSource): Promise<RecoveryInputs> {
  const [h, v] = await Promise.all([
    readLiveHypeRecovery(config, nowMs, resolveHypePin),
    readV4RecoverySource(config, nowMs, resolveV4Pin),
  ]);
  const sources = [config.hypeArchive, ...(config.hypePredecessors ?? []),
    ...(config.hypeSourceBinding === "ACTIVE_PIN" && h.sourceSha ? [config.hype] : [])]
    .filter((source): source is HypeRecoverySource => !!source && source.sourceSha !== h.sourceSha);
  const archives = await Promise.all(sources.map(source => readHypeRecoverySource(source, config.baselineAt, nowMs)));
  return { candidates: [...h.candidates, ...archives.flatMap(archive => archive.candidates), ...v.candidates],
    issues: [...h.issues, ...archives.flatMap(archive => archive.issues), ...v.issues],
    activeHypeSourceSha: h.sourceSha ?? null, activeV4SourceSha: v.sourceSha,
    revisions: { HYPE: h.revision, ...Object.fromEntries(archives.map((archive, index) =>
      [index === 0 ? "HYPE_ARCHIVE" : `HYPE_ARCHIVE_${index + 1}`, archive.revision])), V4: v.revision } };
}
export function initialRecoveryState(config: RecoveryConfig): RecoveryState {
  return { schema: RECOVERY_SCHEMA, baselineAt: config.baselineAt, sourceIdentity: identity(config), orders: {}, updatedAt: 0 };
}
export async function readRecoveryState(config: RecoveryConfig): Promise<RecoveryState> {
  let state: RecoveryState;
  try { state = await readBoundedJson(config.statePath) as RecoveryState; }
  catch (error) { if ((error as NodeJS.ErrnoException).code === "ENOENT") return initialRecoveryState(config); throw error; }
  requireValue(state.schema === RECOVERY_SCHEMA && state.baselineAt === config.baselineAt &&
    state.sourceIdentity === identity(config) && state.orders && typeof state.orders === "object" && !Array.isArray(state.orders), "STATE_IDENTITY");
  requireValue(Object.keys(state.orders).length <= 50_000, "STATE_LIMIT");
  for (const [key, row] of Object.entries(state.orders)) {
    requireValue(/^[a-f0-9]{64}$/.test(key) && row && Number.isFinite(row.checkedAt) && Number.isFinite(row.nextCheckAt) &&
      typeof row.terminal === "boolean" && typeof row.fingerprint === "string", "STATE_CHECKPOINT");
  }
  return state;
}
export async function persistRecoveryState(path: string, state: RecoveryState): Promise<void> {
  await mkdir(dirname(path), { recursive: true, mode: 0o700 });
  try { requireValue(!(await lstat(path)).isSymbolicLink(), "STATE_SYMLINK"); }
  catch (error) { if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error; }
  const temp = join(dirname(path), `.fill-recovery-${randomUUID()}.tmp`);
  const handle = await open(temp, "wx", 0o600);
  try { await handle.writeFile(JSON.stringify(state) + "\n", "utf8"); await handle.sync(); }
  finally { await handle.close(); }
  try {
    await rename(temp, path);
    if (process.platform !== "win32") { const dir = await open(dirname(path), "r"); try { await dir.sync(); } finally { await dir.close(); } }
  } finally { await rm(temp, { force: true }); }
}
async function durableEnqueue(config: RecoveryConfig, event: TradeFillNotificationEvent): Promise<void> {
  const result = await enqueueTradeFillNotification(event, { ...process.env, DISDEX_TRADE_FILL_NOTIFICATION_ENABLED: "true",
    DISDEX_TRADE_FILL_NOTIFICATION_MODE: "live", DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH: config.spoolPath });
  requireValue(result.queued, "ENQUEUE_REJECTED");
  const handle = await open(config.spoolPath, "r+");
  try { await handle.sync(); } finally { await handle.close(); }
}
function recoveryCheckpoint(config: RecoveryConfig, state: RecoveryState, candidate: RecoveryOrderCandidate) {
  const { symbol, clientOrderId } = candidate;
  if (candidate.runner !== "V4" || config.v4SourceBinding !== "ACTIVE_PIN") {
    const key = digest([candidate.sourceSha, symbol, clientOrderId]);
    return { key, fingerprint: digest(candidate), row: state.orders[key] };
  }
  // An already-issued client order retains its original owner through a V4
  // cutover. Adopt old checkpoints without re-enqueueing unchanged fills.
  const key = digest([candidate.identitySourceSha, symbol, clientOrderId]);
  const fingerprint = digest({ ...candidate, sourceSha: candidate.identitySourceSha });
  const legacySource = config.v4.sourceSha;
  const legacyRow = state.orders[digest([legacySource, symbol, clientOrderId])];
  const row = state.orders[key] ?? legacyRow;
  const legacyFingerprint = digest({ ...candidate, sourceSha: legacySource });
  return { key, fingerprint, row: row && row.fingerprint === legacyFingerprint ? { ...row, fingerprint } : row };
}
async function reconcileRecoveryCandidate(candidate: RecoveryOrderCandidate,
  baselineAt: number, now: () => number, deps: RecoveryDependencies): Promise<{ order?: unknown; result: RecoveryFillResult }> {
  let order: unknown;
  try {
    order = await deps.getOrder(candidate.symbol, candidate.clientOrderId);
  } catch (error) {
    const window = cancelledEntryTradeWindow(candidate, now());
    if ((error as { code?: number })?.code !== -2013 || !window || !deps.getUserTrades) throw error;
    const trades = await deps.getUserTrades(candidate.symbol, window);
    return Array.isArray(trades) && trades.length === 0
      ? { result: { kind: "skip", reason: "SIGNED_CANCELLED_ENTRY_NO_EXECUTION", terminal: true } }
      : { result: { kind: "error", reason: "SIGNED_CANCELLED_ENTRY_WINDOW_UNRESOLVED", retryable: true } };
  }
  let result = buildRecoveredTradeFillEvent(candidate, order, { baselineAt, nowMs: now() });
  if (result.kind === "error" && result.reason === "SIGNED_TRIGGERED_STOP_FILLS_REQUIRED" && deps.getUserTrades) {
    const window = triggeredStopTradeWindow(candidate, order, now());
    if (window) {
      const trades = await deps.getUserTrades(candidate.symbol, window);
      result = buildRecoveredTradeFillEvent(candidate, order, { baselineAt, nowMs: now() }, trades);
    }
  }
  return { order, result };
}

export async function runRecoveryCycle(config: RecoveryConfig, inputs: RecoveryInputs, state: RecoveryState, deps: RecoveryDependencies, cycleStartedAt?: number) {
  const now = deps.now ?? Date.now;
  const startedAt = now();
  const persist = deps.persist ?? ((s: RecoveryState) => persistRecoveryState(config.statePath, s));
  const enqueue = deps.enqueue ?? ((event: TradeFillNotificationEvent) => durableEnqueue(config, event));
  const stats = { candidates: inputs.candidates.length, queried: 0, queued: 0, skipped: 0, errors: inputs.issues.length,
    reasons: [...new Set(inputs.issues.map(x => x.reason))], pendingCandidates: 0, deferredNotVisible: 0 };
  const prepared = inputs.candidates.map(candidate => ({ candidate, ...recoveryCheckpoint(config, state, candidate) }))
    .filter(x => x.candidate.notBefore <= startedAt &&
    !(x.row?.terminal && x.row.fingerprint === x.fingerprint) &&
    (!x.row || x.row.nextCheckAt <= startedAt || x.row.fingerprint !== x.fingerprint))
    .sort((a, b) => (a.row?.checkedAt ?? 0) - (b.row?.checkedAt ?? 0) || b.candidate.notBefore - a.candidate.notBefore);
  for (const item of prepared.slice(0, config.maxQueriesPerCycle)) {
    if (now() - (cycleStartedAt ?? startedAt) >= 25_000) {
      stats.reasons.push("CYCLE_BUDGET_EXHAUSTED");
      if (!stats.queried) stats.errors += 1;
      break;
    }
    const { candidate, key, fingerprint } = item;
    const previous = state.orders[key];
    let row: OrderCheckpoint = { ...previous, checkedAt: now(), nextCheckAt: now() + config.pollIntervalMs, terminal: false, fingerprint };
    let enqueueAttempted = false;
    stats.queried += 1;
    try {
      const { order, result } = await reconcileRecoveryCandidate(candidate, config.baselineAt, now, deps);
      if (result.kind === "error") {
        row.reason = result.reason; row.errors = (previous?.errors ?? 0) + 1;
        stats.errors += 1; stats.reasons.push(result.reason);
      } else {
        row.terminal = result.terminal; row.status = String((order as {status?: unknown} | undefined)?.status ?? "");
        row.errors = 0; row.reason = result.kind === "skip" ? result.reason : undefined;
        if (result.kind === "event") {
          const event = result.event as TradeFillNotificationEvent;
          const eventKey = tradeFillNotificationKey(event);
          if (previous?.lastQueuedKey !== eventKey) {
            enqueueAttempted = true;
            await enqueue(event);
            row.lastQueuedKey = eventKey;
            stats.queued += 1;
          }
          else stats.skipped += 1;
        } else stats.skipped += 1;
      }
    } catch (error) {
      row.terminal = false;
      const e = error as {code?: unknown; status?: unknown};
      row.errors = (previous?.errors ?? 0) + 1;
      const missingOrder = !enqueueAttempted && e?.code === -2013;
      row.reason = enqueueAttempted ? "FILL_QUEUE_FAILED" : missingOrder ? "ORDER_NOT_YET_VISIBLE" : "SIGNED_READ_FAILED";
      if (missingOrder) stats.deferredNotVisible += 1;
      row.nextCheckAt = now() + Math.min(300_000, config.pollIntervalMs * Math.max(1, row.errors));
      // STOP8 can close H48 before its scheduled exit, so its derived EXIT CID
      // may never be submitted. Keep it recoverable without polling archived
      // positions every few minutes. A journal-evidenced EXIT is always urgent;
      // a change of ownership evidence bypasses this backoff on the next cycle.
      if (missingOrder && candidate.runner === "HYPE" && candidate.action === "EXIT" &&
        candidate.evidence.every(value => value === "HYPE_STOP8_INTENT")) {
        row.nextCheckAt = now() + Math.min(21_600_000, config.pollIntervalMs * 2 ** Math.min(10, row.errors - 1));
      }
      if (!enqueueAttempted && (e?.status === 418 || e?.status === 429)) row.reason = "VENUE_RATE_LIMIT_DEFERRED";
      else if (!enqueueAttempted && !missingOrder && classifyAsterRateBudgetFailure(error))
        row.reason = "LOCAL_RATE_BUDGET_DEFERRED";
      stats.errors += 1; stats.reasons.push(row.reason);
    }
    state.orders[key] = row; state.updatedAt = now();
    requireValue(Object.keys(state.orders).length <= 50_000, "STATE_LIMIT");
    await persist(state);
    if (row.reason === "VENUE_RATE_LIMIT_DEFERRED" || row.reason === "LOCAL_RATE_BUDGET_DEFERRED") break;
  }
  stats.pendingCandidates = inputs.candidates.filter(c => {
    const { row, fingerprint } = recoveryCheckpoint(config, state, c);
    return !row?.terminal || row.fingerprint !== fingerprint;
  }).length;
  stats.reasons = [...new Set(stats.reasons)].slice(0, 20);
  return stats;
}
