/**
 * HP display only. These observations neither issue nor certify an order
 * permission. Native producer evidence wins over a supervisor's legacy mode.
 */
import type { RunnerPin, RunnerPinId } from "@/lib/server/runner-pin-manifest";

type Obj = Record<string, unknown>;
const MINUTE = 60_000;
const LIVENESS_AGE = 5 * MINUTE;
const FUTURE_GRACE = 10_000;
export const IDLE_NATIVE_DISPLAY_MAX_AGE = 10 * MINUTE;

// Canonical producer outputs (also listed by disdex_runner_pin_render.py).
// v1 pins do not carry trusted evidence paths: these paths only locate real
// files, whose complete identities are independently verified below.
const NATIVE = {
  PENGU_V8: { file: "pengu-v8.json", state: "/var/lib/disdex/pengu-dual-ls-v2/runner-live.json", maxAge: 65 * MINUTE, positive: ["no-change", "completed"] },
  QUALITY102_CAUSAL_V1: { file: "quality102-causal-v1.json", state: "/var/lib/disdex/quality102-causal-v1/state.json", maxAge: 65 * MINUTE, positive: ["no-change", "completed"] },
  FET_BRK48_RESIDUAL: { file: "fet-brk48-residual.json", state: "/var/lib/disdex/fet-brk48-residual/state.json", maxAge: LIVENESS_AGE, positive: ["no-signal", "entered", "exited", "preempted"] },
  V52: { file: "v52.json", state: "/var/lib/disdex/v52-aster-only/runner-live.json", maxAge: LIVENESS_AGE, positive: [] },
  IDLE_PRIORITY_SHORT: { file: "idle-priority-short.json", state: "/var/lib/disdex/idle-priority/state.json", maxAge: IDLE_NATIVE_DISPLAY_MAX_AGE, positive: [] },
} satisfies Partial<Record<RunnerPinId, {file: string; state: string; maxAge: number; positive: string[]}>>;
type NativeId = keyof typeof NATIVE;

function nativeId(id: RunnerPinId): id is NativeId {
  return Object.prototype.hasOwnProperty.call(NATIVE, id);
}

export function nativeDisplayPaths(id: RunnerPinId) {
  if (!nativeId(id)) return;
  const config = NATIVE[id];
  return {
    tick: "/var/lib/disdex/runner-health/ticks/" + config.file,
    heartbeat: "/var/lib/disdex/runner-health/heartbeats/" + config.file,
    state: config.state,
  };
}

function fail(reason: string): never { throw new Error("PINNED_NATIVE_" + reason); }
function object(value: unknown): value is Obj {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function timestamp(value: unknown, now: number, maxAge: number, label: string): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value <= 0
      || value > now + FUTURE_GRACE || now - value > maxAge) fail(label + "_TIME_INVALID");
  return value;
}

function identity(raw: Obj, id: NativeId, pin: RunnerPin, pids: readonly number[], schema: string) {
  if (raw.schema !== schema || raw.runnerId !== id) fail("IDENTITY_INVALID");
  if (raw.runtimeSha !== pin.sha || raw.expectedSha !== pin.sha) fail("SHA_MISMATCH");
  if (raw.serviceUnit !== pin.serviceUnit || raw.workingDirectory !== pin.releaseRoot) fail("UNIT_OR_CWD_MISMATCH");
  if (typeof raw.mainPid !== "number" || !Number.isSafeInteger(raw.mainPid) || raw.mainPid <= 0
      || !pids.includes(raw.mainPid)) fail("PID_MISMATCH");
}

function stateIdentity(id: NativeId, pin: RunnerPin, state: Obj) {
  // Exact schemas/IDs are checked here, rather than inferring an owner from a
  // filename. FET and IDLE intentionally have no persisted `mode` field.
  switch (id) {
    case "PENGU_V8":
      if (state.version !== 2 || state.strategyId !== "PENGU_DUAL_LS_V2_FINAL"
          || state.runtimeCommitSha !== pin.sha || state.mode !== "LIVE") fail("STATE_IDENTITY_INVALID");
      break;
    case "QUALITY102_CAUSAL_V1":
      if (state.version !== 1 || state.strategyId !== id
          || state.runtimeCommitSha !== pin.sha || state.mode !== "LIVE") fail("STATE_IDENTITY_INVALID");
      break;
    case "FET_BRK48_RESIDUAL":
      if (state.schema !== "fet-brk48-residual-state/v1" || state.strategyId !== id
          || state.runtimeCommitSha !== pin.sha || (state.mode !== undefined && state.mode !== "LIVE")) fail("STATE_IDENTITY_INVALID");
      break;
    case "IDLE_PRIORITY_SHORT":
      if (state.schema !== "disdex-idle-priority-state/v2" || state.runtimeSha !== pin.sha) fail("STATE_IDENTITY_INVALID");
      break;
    case "V52":
      if (state.schemaVersion !== 3 || state.strategyId !== "DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96"
          || state.runtimeCommitSha !== pin.sha || (state.mode !== undefined && state.mode !== "LIVE")) fail("STATE_IDENTITY_INVALID");
  }
  for (const key of ["runtimeSha", "runtimeCommitSha", "releaseSha", "expectedSha"]) {
    if (state[key] !== undefined && state[key] !== pin.sha) fail("STATE_SHA_MISMATCH");
  }
}

function stateBlocked(state: Obj): boolean {
  if (state.manualReview !== undefined && state.manualReview !== null && state.manualReview !== "") return true;
  // No unresolved or unknown pending phase is positive display evidence.
  if (state.pending !== undefined && state.pending !== null) return true;
  if (state.position !== undefined && state.position !== null) {
    if (!object(state.position)) return true;
    const recovery = state.position.recoveryV8;
    if (recovery !== undefined && recovery !== null
        && (!object(recovery) || recovery.protectionLifecycle === "MANUAL_REVIEW")) return true;
  }
  // An explicit negative or malformed flag can never be overridden by a tick.
  return ["liveEnabled", "orderEnabled", "ordersAllowed", "newOrdersAllowed"]
    .some(key => state[key] !== undefined && state[key] !== true);
}

export const Q102_STOP_OBSERVATION = "/var/lib/disdex/shared/resident-stop-observation.json";
export const Q102_HELD_REASON = "QUALITY102_CAUSAL_V1_POSITION_HELD";
const positive = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && v > 0;

// The ledger's updatedAt can still be the entry time. Bind the STOP readback
// inside this decision to an independent, more recent venue snapshot.
export function confirmedQ102Holding(state: Obj, snapshot: Obj | undefined, sha: string,
  started: number, completed: number, now: number) {
  const p = state.position;
  if (state.version !== 1 || state.strategyId !== "QUALITY102_CAUSAL_V1" || state.mode !== "LIVE"
    || state.runtimeCommitSha !== sha || stateBlocked(state) || !object(p) || !object(p.residentStop)
    || !positive(state.updatedAt) || state.updatedAt > completed || !positive(p.entryTs) || p.entryTs > completed
    || typeof p.symbol !== "string" || !/^[A-Z0-9]{2,24}USDT$/.test(p.symbol)
    || (p.side !== 1 && p.side !== -1) || !positive(p.quantity) || !positive(p.entryPrice)) return;
  const s = p.residentStop;
  const close = p.side === -1 ? "BUY" : "SELL";
  const side = p.side === -1 ? "SHORT" : "LONG";
  if (s.protected !== true || s.readBackStatus !== "VERIFIED" || s.symbol !== p.symbol
    || s.side !== close || !positive(s.stopPrice) || s.quantity !== p.quantity
    || !positive(s.lastReconciledAt) || s.lastReconciledAt < started || s.lastReconciledAt > completed
    || !(positive(s.orderId) && Number.isSafeInteger(s.orderId) || typeof s.orderId === "string" && /^[1-9]\d*$/.test(s.orderId))
    || typeof s.clientOrderId !== "string" || !s.clientOrderId.trim()) return;
  if (!snapshot || snapshot.schema !== "resident-stop-observation/v1" || snapshot.ok !== true
    || snapshot.readOnly !== true || snapshot.ordersSent !== 0 || snapshot.cancelsSent !== 0
    || !object(snapshot.ownerShaByStrategy) || snapshot.ownerShaByStrategy.Q102 !== sha
    || !positive(snapshot.checkedAt) || snapshot.checkedAt < completed || snapshot.checkedAt > now
    || now - snapshot.checkedAt > LIVENESS_AGE || !Array.isArray(snapshot.positions)
    || !snapshot.positions.every(object) || !Array.isArray(snapshot.orphanStops)
    || snapshot.orphanStops.some(o => !object(o) || o.symbol === p.symbol || o.clientOrderId === s.clientOrderId)) return;
  const rows = snapshot.positions.filter(r => r.strategy === "Q102" || r.symbol === p.symbol);
  const [v] = rows;
  if (rows.length !== 1 || v.strategy !== "Q102" || v.symbol !== p.symbol || v.positionSide !== side
    || v.quantity !== p.quantity || v.protected !== true || v.readBackStatus !== "VERIFIED"
    || v.lastReconciledAt !== snapshot.checkedAt || !Array.isArray(v.orders) || v.orders.length !== 1) return;
  const [order] = v.orders;
  if (!object(order) || order.orderId !== s.orderId || order.clientOrderId !== s.clientOrderId
    || order.reduceOnly !== true || order.side !== close || order.status !== "NEW"
    || order.quantity !== p.quantity || order.stopPrice !== s.stopPrice) return;
  return { symbol: p.symbol, side, quantity: p.quantity, entryPrice: p.entryPrice, entryTs: p.entryTs,
    gross: positive(p.acceptedEntryGross) ? p.acceptedEntryGross : undefined,
    stateUpdatedAt: state.updatedAt, stopCheckedAt: snapshot.checkedAt };
}

export function validateNativeDisplayEvidence(
  id: RunnerPinId, pin: RunnerPin, pid: number, tick: Obj,
  state: Obj | undefined, heartbeat: Obj | undefined, now: number,
  servicePids: readonly number[] = [pid], stopSnapshot?: Obj,
) {
  if (!nativeId(id) || !Number.isSafeInteger(pid) || pid <= 0) fail("RUNNER_UNSUPPORTED");
  const config = NATIVE[id];
  identity(tick, id, pin, servicePids, "disdex-runner-tick/v1");
  // PENGU/Q102 normally wait for the next H1 boundary (+1..30 seconds).
  // 65 minutes allows one decision period plus the existing 5 minute grace;
  // it never relaxes the separate 5 minute process-liveness requirement.
  // FET defaults to 30 second polls; IDLE to 5 minutes; V52 to <=15 seconds.
  const completed = timestamp(tick.tickCompletedAt, now, config.maxAge, "TICK");
  const started = timestamp(tick.tickStartedAt, now, config.maxAge, "TICK_START");
  if (completed < started || typeof tick.status !== "string" || !tick.status
      || tick.outcome !== tick.status || typeof tick.newOrdersAllowed !== "boolean"
      || (tick.mode !== undefined && tick.mode !== "LIVE")) fail("TICK_INVALID");
  for (const key of ["ordersSent", "cancelsSent", "positionChangesSent"]) {
    const value = tick[key];
    if (value !== undefined && (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0)) fail("COUNTER_INVALID");
  }

  // This is evidence of an exit evaluation only. Never infer entry authority
  // or heartbeat freshness from a STOP observation or from an old supervisor.
  if (id === "QUALITY102_CAUSAL_V1" && tick.status === "held" && tick.reason === Q102_HELD_REASON) {
    if (!state || completed > now || tick.newOrdersAllowed !== false || tick.ordersSent !== 0
      || [tick.cancelsSent, tick.positionChangesSent].some(v => v !== undefined && v !== 0)) fail("HELD_TICK_INVALID");
    stateIdentity(id, pin, state);
    const holding = confirmedQ102Holding(state, stopSnapshot, pin.sha, started, completed, now);
    if (!holding) fail("HELD_PROTECTION_UNVERIFIED");
    return { runtimeSha: pin.sha, expectedSha: pin.sha, mainPid: pid, updatedAt: completed,
      matchesCurrent: true, processActive: true, monitorOnly: false, liveEnabled: false,
      decisionReason: Q102_HELD_REASON, safetyState: "POSITION_HELD", mode: "LIVE",
      monitorState: holding, healthReason: "保有継続・決済判定済み。保護STOPを照合済み。新規枠は使用中です。" };
  }

  let updatedAt = completed;
  // IDLE runs every five minutes plus execution time. Its verified native
  // tick supplies its own display liveness for one cycle plus grace.
  if (id !== "IDLE_PRIORITY_SHORT" && now - completed > LIVENESS_AGE) {
    if (!heartbeat) fail("LIVENESS_UNAVAILABLE");
    // The supervisor's mode/liveEnabled/safetyState may be derived from an
    // obsolete monitorOnly pin. Only its fresh current-process identity counts.
    identity(heartbeat, id, pin, [pid], "disdex-runner-heartbeat/v1");
    updatedAt = timestamp(heartbeat.heartbeatAt, now, LIVENESS_AGE, "LIVENESS");
  }
  const observed = { runtimeSha: pin.sha, expectedSha: pin.sha, mainPid: pid,
    updatedAt, matchesCurrent: true, processActive: true, monitorOnly: false,
    liveEnabled: false,
    decisionReason: id === "IDLE_PRIORITY_SHORT" && typeof tick.reason === "string" && /^[A-Z][A-Z0-9_]{1,100}$/.test(tick.reason)
      ? tick.reason : undefined };
  const status = tick.status;
  if (status === "manual-review") return { ...observed, mode: "BLOCKED", safetyState: "MANUAL_REVIEW",
    healthReason: "現行Runnerの判定は手動確認待ちです。" };
  if (["blocked", "blocked-local", "held", "locked", "failed", "disabled"].includes(status)) return {
    ...observed, mode: "BLOCKED", safetyState: "BLOCKED", healthReason: "現行Runnerの判定は停止条件または再確認待ちです。" };

  if (!state) fail("STATE_UNAVAILABLE");
  stateIdentity(id, pin, state);
  const stateAt = timestamp(state.updatedAt, now, config.maxAge, "STATE");
  // A positive tick must not be paired with state from an older decision cycle.
  if (stateAt < started - LIVENESS_AGE || stateAt > completed + FUTURE_GRACE) fail("STATE_TICK_TIME_MISMATCH");
  if (stateBlocked(state)) return { ...observed, mode: "BLOCKED", safetyState: "MANUAL_REVIEW",
    healthReason: "現行Runner状態に未完了処理、手動確認または停止フラグがあります。" };

  // V52/IDLE markers deliberately report newOrdersAllowed=false. They are
  // useful observations, but do not independently prove a positive LIVE state.
  if (id === "V52" && status === "market-closed") return { ...observed,
    mode: state.mode === "LIVE" ? "LIVE" : "UNKNOWN", safetyState: "MARKET_CLOSED",
    healthReason: "現行Runnerは市場時間外です。注文可能状態は表示認証していません。" };
  if (!(config.positive as readonly string[]).includes(status) || tick.newOrdersAllowed !== true) return {
    ...observed, mode: "UNKNOWN", safetyState: "UNKNOWN", healthReason: "現行Runnerの判定は確認できましたが、LIVE表示条件は未成立です。" };
  return { ...observed, mode: "LIVE", safetyState: "HEALTHY", liveEnabled: true,
    healthReason: "現行pin・実プロセス・完了判定・状態を照合済み（表示専用。現在の発注権限は未認証）。" };
}
