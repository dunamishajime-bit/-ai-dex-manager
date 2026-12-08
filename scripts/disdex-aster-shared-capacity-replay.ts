import { asterFuturesRequestWeight } from "../lib/aster-v3-client";
import { asterQueueHorizonMs, planAsterRateSlot, type AsterRatePriority } from "../lib/disdex-aster-rate-budget-policy";

type Request = {
  at: number;
  kind: "candle" | "history" | "account" | "protection";
  path: string;
  priority: AsterRatePriority;
  scope: number;
  legacyBudget: boolean;
  key?: string;
  params?: Record<string, unknown>;
};

const INTERVAL_MS = 50;
const QUEUE_MS = 5_000;
const PERIOD_MS = 300_000;
const WAVES = 12;
const FIXED_HTTP_MS = 125;

function workload(stagger: boolean): Request[] {
  const result: Request[] = [];
  for (let scope = 0; scope < WAVES; scope++) {
    const boundary = PERIOD_MS * scope;
    // Equal closed windows from three independent callers, as well as
    // unique and uncacheable near-boundary reads that all modes retain.
    for (let group = 0; group < 16; group++) {
      for (let copy = 0; copy < (group < 10 ? 3 : 1); copy++) {
        result.push({ at: boundary + group * 38 + copy * 21, kind: "candle", scope,
          legacyBudget: copy === 0 && (group % 3 === 0),
          path: "/fapi/v3/klines", priority: "MARKET_DATA", key: `${scope}/${group}`, params: { limit: group % 2 ? 120 : 500 } });
      }
    }
    for (let i = 0; i < 3; i++) {
      result.push({ at: boundary + 75 + i * 200, kind: "candle", scope, legacyBudget: i < 2,
        path: "/fapi/v3/klines", priority: "MARKET_DATA", params: { limit: 5 } });
    }
    const historyPhase = stagger ? 197_000 + (scope % 11) * 1000 : [80, 730, 1580, 4700][scope % 4];
    for (let i = 0; i < 38; i++) {
      result.push({ at: boundary + historyPhase + i * 290, kind: "history", scope, legacyBudget: false,
        path: "/fapi/v3/userTrades", priority: "RECONCILIATION" });
    }
    const accountPhase = [1_350, 2_650, 4_250, 5_550][scope % 4];
    for (const path of ["/fapi/v3/openOrders", "/fapi/v3/positionRisk", "/fapi/v3/balance"]) {
      result.push({ at: boundary + accountPhase, kind: "account", scope, path, legacyBudget: scope % 7 < 2, priority: "RECONCILIATION" });
    }
    for (const delay of [1_250, 1_650, 2_450]) {
      result.push({ at: boundary + delay, kind: "protection", scope, path: "/fapi/v3/order",
        legacyBudget: scope % 7 < 2, priority: "PROTECTIVE" });
    }
  }
  return result.sort((a, b) => a.at - b.at);
}

function p95(values: number[]): number | null {
  return values.length ? values.sort((a, b) => a - b)[Math.ceil(values.length * 0.95) - 1] : null;
}

function replay(mode: string, shared: boolean, stagger: boolean, reserved: boolean, allBound: boolean) {
  let cursor = 0, apiRequests = 0, localDeferrals = 0, coalesced = 0, protectiveDeferrals = 0;
  const completions = new Map<string, number>(), balances = new Map<number, number[]>();
  const waits: number[] = [], protectiveWaits: number[] = [];
  for (const request of workload(stagger)) {
    const completed = shared && request.key ? completions.get(request.key) : undefined;
    if (completed !== undefined) {
      coalesced++;
      waits.push(Math.max(0, completed - request.at - FIXED_HTTP_MS));
      continue;
    }
    const priority = reserved && request.kind === "history" ? "MARKET_DATA" : request.priority;
    const weight = asterFuturesRequestWeight("GET", request.path, request.params);
    const cost = weight * INTERVAL_MS;
    let slot;
    try {
      slot = allBound || reserved || request.legacyBudget
        ? planAsterRateSlot(request.at, cursor, cost, asterQueueHorizonMs(QUEUE_MS, cost, priority, reserved))
        : { permitAt: request.at, waitMs: 0, nextAllowedAt: cursor };
    } catch (error) {
      if (!(error instanceof Error) || !/^ASTER_GLOBAL_RATE_BUDGET_SATURATED:/.test(error.message)) throw error;
      localDeferrals++;
      if (request.kind === "protection") protectiveDeferrals++;
      continue;
    }
    cursor = slot.nextAllowedAt;
    apiRequests++;
    waits.push(slot.waitMs);
    const receivedAt = slot.permitAt + FIXED_HTTP_MS;
    if (shared && request.key) completions.set(request.key, receivedAt);
    if (request.kind === "protection") protectiveWaits.push(slot.waitMs);
    if (request.kind === "account") {
      const batch = balances.get(request.scope) ?? [];
      batch.push(receivedAt);
      balances.set(request.scope, batch);
    }
  }
  // Model a pre-submit validation after the final signed response. Incomplete
  // batches cannot produce a freshness sample or perform an entry.
  const validBatches = [...balances.values()].filter(batch => batch.length === 3);
  const freshness = validBatches.map(times => Math.max(...times) - Math.min(...times) + 120);
  return { mode, logicalRequests: workload(stagger).length, apiRequests, coalesced, localDeferrals, asterHttp429: 0,
    p95WaitMs: p95(waits), validAccountBatches: validBatches.length, p95PreOrderAccountAgeMs: p95(freshness),
    protectiveDeferrals, protectiveCompleted: protectiveWaits.length, p95ProtectiveWaitMs: p95(protectiveWaits) };
}

function cases(allBound: boolean) {
  return [replay("current", false, false, false, allBound), replay("shared+timer", true, true, false, allBound),
    replay("shared+reservation+timer", true, true, true, allBound)];
}

console.log(JSON.stringify({
  simulated: true, networkRequests: 0, tradingMutations: 0, waves: WAVES,
  intervalMs: INTERVAL_MS, queueMs: QUEUE_MS, httpLatencyMs: FIXED_HTTP_MS,
  allClientsBound: cases(true),
  mixedTopologyModel: cases(false),
}, null, 2));
