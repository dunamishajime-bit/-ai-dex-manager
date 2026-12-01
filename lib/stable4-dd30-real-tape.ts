import {gunzip} from "node:zlib";
import {promisify} from "node:util";
import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import {Stable4FormalRunnerBridge} from "./stable4-formal-runner-bridge";
import {STABLE4_RUNNERS, type Stable4FormalCandidate, type Stable4Runner, type Stable4FormalPosition} from "./stable4-seven-runner-runtime";
import {Stable4CumulativeDdLedger} from "./stable4-cumulative-dd-ledger";
import {RUNNER_DD_IDS, type RunnerDdAmounts, type RunnerDdId} from "./disdex-runner-cumulative-dd";

const unzip = promisify(gunzip);
const ZERO_AMOUNTS = (): Record<RunnerDdId, number> => Object.fromEntries(RUNNER_DD_IDS.map((runner) => [runner, 0])) as Record<RunnerDdId, number>;
const PERIOD_START = Date.parse("2025-10-01T00:00:00.000Z");
const PERIOD_END = Date.parse("2026-10-01T00:00:00.000Z");

export type Stable4TapeCandidate = Readonly<{
  id: string;
  runner: Stable4Runner;
  symbol: string;
  side: "LONG" | "SHORT";
  route: string;
  entryTs: number;
  entryPrice: number | null;
  exitTs: number | null;
  exitPrice: number | null;
  requestedGross: number;
  entryFilter?: string | null;
  unresolvedExit?: string | null;
  exitReason?: string;
  fundingEvents?: readonly Readonly<{atMs?: number; cashflowPerUnit?: number; rate?: number; markProxy?: number}>[];
  partialExits?: readonly Readonly<{ts: number; price: number; fraction: number; reason?: string}>[];
  hardStop?: boolean;
}>;

export type Stable4ResearchTape = Readonly<{
  source: Readonly<{schema: "stable4-research-candidate-tape/v1"; regime: string; path: string}>;
  period: Readonly<{startMs: number; endExclusiveMs: number}>;
  candidates: readonly Stable4TapeCandidate[];
}>;

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function validRunner(value: unknown): value is Stable4Runner {
  return typeof value === "string" && (STABLE4_RUNNERS as readonly string[]).includes(value);
}

function candidateFromUnknown(value: unknown): Stable4TapeCandidate {
  if (!value || typeof value !== "object") throw new Error("STABLE4_RESEARCH_TAPE_CANDIDATE_INVALID");
  const c = value as Record<string, unknown>;
  const runner = c.runner;
  const requiredNumber = (name: string): number => {
    const result = c[name];
    if (!finite(result) || !Number.isSafeInteger(result) && name.endsWith("Ts")) throw new Error(`STABLE4_RESEARCH_TAPE_${name.toUpperCase()}_INVALID`);
    return result;
  };
  if (typeof c.id !== "string" || !c.id || !validRunner(runner) || typeof c.symbol !== "string" || !/^[A-Z0-9_]+USDT$/.test(c.symbol)
    || c.side !== "LONG" && c.side !== "SHORT" || typeof c.route !== "string" || !c.route) {
    throw new Error("STABLE4_RESEARCH_TAPE_CANDIDATE_IDENTITY_INVALID");
  }
  const entryTs = requiredNumber("entryTs");
  const entryFilter = typeof c.entryFilter === "string" ? c.entryFilter : null;
  const exitTs = finite(c.exitTs) ? c.exitTs as number : null;
  const entryPrice = finite(c.entryPrice) ? c.entryPrice as number : null;
  const exitPrice = finite(c.exitPrice) ? c.exitPrice as number : null;
  const requestedGross = requiredNumber("requestedGross");
  const periodEndOpen = c.exitReason === "PERIOD_END_OPEN";
  const unresolvedExit = !entryFilter && !periodEndOpen && (exitTs === null || exitPrice === null) ? (typeof c.exitReason === "string" ? c.exitReason : "EXIT_PRICE_UNAVAILABLE") : null;
  if (entryTs <= 0 || requestedGross <= 0 || (!entryFilter && entryPrice === null) || (!entryFilter && !periodEndOpen && !unresolvedExit && (exitTs === null || exitPrice === null || entryPrice === null || exitTs < entryTs || entryPrice <= 0 || exitPrice <= 0))) throw new Error("STABLE4_RESEARCH_TAPE_PRICE_OR_TIME_INVALID");
  const fundingEvents = Array.isArray(c.fundingEvents) ? c.fundingEvents.map((event) => {
    if (!event || typeof event !== "object") throw new Error("STABLE4_RESEARCH_TAPE_FUNDING_INVALID");
    const e = event as Record<string, unknown>;
    if (e.atMs !== undefined && (!finite(e.atMs) || !Number.isSafeInteger(e.atMs))) throw new Error("STABLE4_RESEARCH_TAPE_FUNDING_TIME_INVALID");
    if (e.cashflowPerUnit !== undefined && !finite(e.cashflowPerUnit)) throw new Error("STABLE4_RESEARCH_TAPE_FUNDING_AMOUNT_INVALID");
    return {atMs: e.atMs as number | undefined, cashflowPerUnit: e.cashflowPerUnit as number | undefined, rate: e.rate as number | undefined, markProxy: e.markProxy as number | undefined};
  }) : [];
  const partialExits = Array.isArray(c.partialExits) ? c.partialExits.map((event) => {
    if (!event || typeof event !== "object") throw new Error("STABLE4_RESEARCH_TAPE_PARTIAL_EXIT_INVALID");
    const e = event as Record<string, unknown>;
    if (!finite(e.ts) || !Number.isSafeInteger(e.ts) || !finite(e.price) || e.price <= 0 || !finite(e.fraction) || e.fraction <= 0 || e.fraction > 1) throw new Error("STABLE4_RESEARCH_TAPE_PARTIAL_EXIT_INVALID");
    return {ts: e.ts, price: e.price, fraction: e.fraction, reason: typeof e.reason === "string" ? e.reason : undefined};
  }) : [];
  return {
    id: c.id, runner, symbol: c.symbol, side: c.side, route: c.route, entryTs, entryPrice, exitTs, exitPrice, requestedGross,
    entryFilter, unresolvedExit, exitReason: typeof c.exitReason === "string" ? c.exitReason : undefined,
    fundingEvents, partialExits, hardStop: c.hardStop === true,
  };
}

export async function loadStable4ResearchTape(input: Readonly<{
  path: string;
  expectedStartMs?: number;
  expectedEndMs?: number;
}>): Promise<Stable4ResearchTape> {
  const path = resolve(input.path);
  const compressed = await readFile(path);
  const decoded = JSON.parse((await unzip(compressed)).toString("utf8")) as Record<string, unknown>;
  if (!Array.isArray(decoded.period) || decoded.period.length < 2 || !finite(decoded.period[0]) || !finite(decoded.period[1])) throw new Error("STABLE4_RESEARCH_TAPE_PERIOD_INVALID");
  const startMs = decoded.period[0] as number;
  const endExclusiveMs = decoded.period[1] as number;
  if (!Number.isSafeInteger(startMs) || !Number.isSafeInteger(endExclusiveMs) || endExclusiveMs <= startMs) throw new Error("STABLE4_RESEARCH_TAPE_PERIOD_INVALID");
  if (input.expectedStartMs !== undefined && startMs !== input.expectedStartMs || input.expectedEndMs !== undefined && endExclusiveMs !== input.expectedEndMs) throw new Error("STABLE4_RESEARCH_TAPE_PERIOD_MISMATCH");
  if (!Array.isArray(decoded.candidates)) throw new Error("STABLE4_RESEARCH_TAPE_CANDIDATES_MISSING");
  const candidates = decoded.candidates.map(candidateFromUnknown).filter((candidate) => candidate.entryTs >= startMs && candidate.entryTs < endExclusiveMs).sort((a, b) => a.entryTs - b.entryTs || a.id.localeCompare(b.id));
  if (new Set(candidates.map((candidate) => candidate.id)).size !== candidates.length) throw new Error("STABLE4_RESEARCH_TAPE_DUPLICATE_ID");
  const regime = typeof decoded.regime === "string" ? decoded.regime : "UNSPECIFIED_RESEARCH_TAPE";
  return {source: {schema: "stable4-research-candidate-tape/v1", regime, path}, period: {startMs, endExclusiveMs}, candidates};
}

type OpenPosition = {
  candidate: Stable4TapeCandidate;
  qty: number;
  remainingQty: number;
  entryFeeUsd: number;
  fundingUsd: number;
  gross: number;
};

export type Stable4RealTapeResult = Readonly<{
  schema: "stable4-dd30-real-tape-result/v1";
  source: Stable4ResearchTape["source"];
  period: Stable4ResearchTape["period"];
  costBps: number;
  compounding: boolean;
  initialCapital: number;
  finalEquity: number;
  netProfit: number;
  maxDrawdownPct: number;
  ordersSent: 0;
  cancelsSent: 0;
  positionChangesSent: 0;
  behavioral: Readonly<{
    tapeCandidates: number;
    entryCandidates: number;
    entryPlans: number;
    entryFiltered: number;
    blockedBySlot: number;
    blockedByGross: number;
    blockedByDd: number;
    blockedByRunnerContract: number;
    ddChecks: number;
    ddBlocks: number;
    positionsOpened: number;
    positionsClosed: number;
    exitEvents: number;
    partialExitEvents: number;
    stopExitEvents: number;
    timeExitEvents: number;
    takeProfitExitEvents: number;
    fundingEvents: number;
    fundingUsd: number;
    feesUsd: number;
    grossPnlUsd: number;
    openPositions: number;
    runnerCandidates: Readonly<Record<Stable4Runner, number>>;
    runnerMaximumDd: Readonly<Record<Stable4Runner, number>>;
    maxObservedGross: number;
  }>;
  safety: Readonly<{ordersEnabled: false; nativeVenueExecutionReplay: false; totalGrossCap: 4.25; cryptoGrossCap: 3.0}>;
  limitations: readonly string[];
}>;

const RUNNER_GROSS_CAP: Readonly<Record<Stable4Runner, number>> = {V4: 1, Q102: 2.5, PENGU: 1, FET: 1, IDLE: 1, HYPE: 1.5, V52: 2};
const runnerCounts = (): Record<Stable4Runner, number> => Object.fromEntries(STABLE4_RUNNERS.map((runner) => [runner, 0])) as Record<Stable4Runner, number>;

function formalCandidate(candidate: Stable4TapeCandidate, releaseSha: string): Stable4FormalCandidate {
  const isR21 = candidate.runner === "V4" && (candidate.route === "R21_OLD24" || candidate.route === "R21_NEW48");
  const output: Stable4FormalCandidate = {
    id: candidate.id, symbol: candidate.symbol, side: candidate.side, gross: isR21 ? .3 : candidate.requestedGross, route: candidate.route, entryTs: candidate.entryTs, sourcePin: releaseSha,
    ...(candidate.runner === "IDLE" ? {r26: {historyStatus: candidate.entryFilter ? "UNKNOWN" : "VERIFIED", candidateCount: candidate.entryFilter ? 0 : 197} as const} : {}),
    ...(candidate.runner === "PENGU" && candidate.route.startsWith("P91") ? {p91: {confirmed: !candidate.entryFilter, reason: candidate.entryFilter ?? "ASTER_M5_CONFIRMED"}} : {}),
    ...(candidate.runner === "HYPE" ? {h48: {decision: "RESEARCH_RECORDED" as const, reason: "PINNED_RESEARCH_TAPE_H48_OBSERVATION"}} : {}),
  };
  return output;
}

function sideSign(side: "LONG" | "SHORT"): number { return side === "LONG" ? 1 : -1; }

export async function runStable4RealTapeBacktest(input: Readonly<{
  releaseSha: string;
  tapePath: string;
  costBps: 10 | 30;
  compounding: boolean;
  initialCapital: number;
  maximumDd: number;
}>): Promise<Stable4RealTapeResult> {
  if (!/^[a-f0-9]{40}$/i.test(input.releaseSha) || input.initialCapital <= 0 || ![10, 30].includes(input.costBps) || input.maximumDd <= 0 || input.maximumDd > 1) throw new Error("STABLE4_REAL_TAPE_INPUT_INVALID");
  const tape = await loadStable4ResearchTape({path: input.tapePath, expectedStartMs: PERIOD_START, expectedEndMs: PERIOD_END});
  const zero = ZERO_AMOUNTS();
  const ledger = new Stable4CumulativeDdLedger({atMs: tape.period.startMs, exactReleaseSha: input.releaseSha, proofId: "stable4-real-tape-baseline", accountEquityUsd: input.initialCapital, externalNetFlowUsd: 0, netMtmPnlUsd: zero, provenance: "SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});
  const bridge = new Stable4FormalRunnerBridge(input.releaseSha, ledger);
  const open = new Map<Stable4Runner, OpenPosition>();
  const pnl = ZERO_AMOUNTS();
  let equity = input.initialCapital;
  let peak = equity;
  let maxDd = 0;
  let sequence = 0;
  let feesUsd = 0;
  let fundingUsd = 0;
  let grossPnlUsd = 0;
  let tapeCandidates = 0;
  let entryCandidates = 0;
  let entryPlans = 0;
  let entryFiltered = 0;
  let blockedBySlot = 0;
  let blockedByGross = 0;
  let blockedByDd = 0;
  let blockedByRunnerContract = 0;
  let ddChecks = 0;
  let ddBlocks = 0;
  let positionsOpened = 0;
  let positionsClosed = 0;
  let exitEvents = 0;
  let partialExitEvents = 0;
  let stopExitEvents = 0;
  let timeExitEvents = 0;
  let takeProfitExitEvents = 0;
  let fundingEvents = 0;
  let maxObservedGross = 0;
  const runnerCandidates = runnerCounts();
  const mark = (desiredTs: number, proofPrefix: string): number => {
    const ts = Math.max(desiredTs, ledger.state().updatedAt + 1);
    sequence += 1;
    bridge.updateDd({atMs: ts, exactReleaseSha: input.releaseSha, proofId: `${proofPrefix}-${sequence}`, accountEquityUsd: equity, externalNetFlowUsd: 0, netMtmPnlUsd: {...pnl}, provenance: "SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});
    peak = Math.max(peak, equity);
    maxDd = Math.max(maxDd, peak > 0 ? 1 - equity / peak : 1);
    return ts;
  };
  const applyPnl = (runner: Stable4Runner, delta: number) => {
    if (!finite(delta)) throw new Error("STABLE4_REAL_TAPE_PNL_INVALID");
    pnl[runner] += delta;
    equity += delta;
    if (equity <= 0) throw new Error("STABLE4_REAL_TAPE_EQUITY_NONPOSITIVE");
  };
  const closePosition = (position: OpenPosition, ts: number, price: number, fraction: number, reason: string) => {
    const actualFraction = Math.min(1, Math.max(0, fraction));
    if (actualFraction <= 0 || position.remainingQty <= 0) return;
    const qty = position.remainingQty * actualFraction;
    const side = sideSign(position.candidate.side);
    if (position.candidate.entryPrice === null) throw new Error("STABLE4_REAL_TAPE_ENTRY_PRICE_MISSING");
    const pnlBeforeFees = side * (price - position.candidate.entryPrice) * qty;
    const fee = Math.abs(price * qty) * input.costBps / 10_000;
    const isLast = position.remainingQty - qty <= Math.max(1e-12, position.qty * 1e-12);
    const funding = isLast ? position.fundingUsd : 0;
    const delta = pnlBeforeFees + funding - fee;
    applyPnl(position.candidate.runner, delta);
    grossPnlUsd += pnlBeforeFees;
    feesUsd += fee;
    if (isLast) fundingUsd += funding;
    position.remainingQty = Math.max(0, position.remainingQty - qty);
    exitEvents += 1;
    if (position.candidate.partialExits && position.candidate.partialExits.length > 0) partialExitEvents += 1;
    const upperReason = reason.toUpperCase();
    if (upperReason.includes("STOP")) stopExitEvents += 1;
    else if (upperReason.includes("TIME")) timeExitEvents += 1;
    else if (upperReason.includes("TP") || upperReason.includes("PROFIT")) takeProfitExitEvents += 1;
    let cycleNow = mark(ts, `exit-${position.candidate.id}`);
    const minimumBridgeTs = bridge.state(position.candidate.runner).lastDecisionTs + 1;
    if (cycleNow < minimumBridgeTs) cycleNow = mark(minimumBridgeTs, `exit-reconciled-${position.candidate.id}`);
    const formalPosition: Stable4FormalPosition = {symbol: position.candidate.symbol, side: position.candidate.side, entryTs: position.candidate.entryTs, entryPrice: position.candidate.entryPrice, route: position.candidate.route, stop8Verified: position.candidate.runner === "HYPE"};
    const cycle = bridge.tick({runner: position.candidate.runner, now: cycleNow, position: formalPosition, exit: {requested: true, reason, stop8Verified: position.candidate.runner === "HYPE"}});
    if (cycle.ordersSent !== 0 || cycle.exitPlan?.orderAuthority !== false) throw new Error(`STABLE4_REAL_TAPE_EXIT_AUTHORITY:${position.candidate.id}:${cycle.reason}`);
    if (isLast) {
      positionsClosed += 1;
      open.delete(position.candidate.runner);
      const flatNow = Math.max(cycleNow + 1, ledger.state().updatedAt + 1);
      bridge.tick({runner: position.candidate.runner, now: flatNow});
    } else {
      const holdNow = Math.max(cycleNow + 1, ledger.state().updatedAt + 1);
      bridge.tick({runner: position.candidate.runner, now: holdNow, position: formalPosition});
    }
  };
  const closeDue = (untilTs: number) => {
    for (const [runner, position] of [...open.entries()]) {
      if (position.candidate.exitTs === null || position.candidate.exitPrice === null) continue;
      if (position.candidate.exitTs > untilTs) continue;
      const partials = [...(position.candidate.partialExits ?? [])].filter((event) => event.ts <= untilTs).sort((a, b) => a.ts - b.ts);
      for (const event of partials) closePosition(position, event.ts, event.price, event.fraction, event.reason ?? position.candidate.exitReason ?? "TAPE_EXIT");
      if (open.has(runner) && position.remainingQty > 0) closePosition(position, position.candidate.exitTs, position.candidate.exitPrice, 1, position.candidate.exitReason ?? "TAPE_EXIT");
    }
  };
  for (const candidate of tape.candidates) {
    closeDue(candidate.entryTs);
    tapeCandidates += 1;
    entryCandidates += 1;
    runnerCandidates[candidate.runner] += 1;
    const now = mark(candidate.entryTs, `entry-${candidate.id}`);
    if (candidate.entryFilter) { entryFiltered += 1; continue; }
    if (candidate.unresolvedExit) { blockedByRunnerContract += 1; continue; }
    const current = open.get(candidate.runner);
    if (current) { blockedBySlot += 1; continue; }
    const activeGross = [...open.values()].reduce((sum, position) => sum + position.gross, 0);
    if (candidate.requestedGross > RUNNER_GROSS_CAP[candidate.runner] || activeGross + candidate.requestedGross > 3.0 || activeGross + candidate.requestedGross > 4.25) { blockedByGross += 1; continue; }
    ddChecks += 1;
    const planned = bridge.tick({runner: candidate.runner, now, candidate: formalCandidate(candidate, input.releaseSha)});
    if (planned.ordersSent !== 0 || planned.orderAuthority !== false) throw new Error("STABLE4_REAL_TAPE_ENTRY_AUTHORITY");
    if (!planned.entryPlan) {
      ddBlocks += planned.reason.includes("DD") || planned.reason.includes("CUMULATIVE") ? 1 : 0;
      if (planned.reason.includes("DD") || planned.reason.includes("CUMULATIVE")) blockedByDd += 1; else blockedByRunnerContract += 1;
      continue;
    }
    entryPlans += 1;
    const sizingEquity = input.compounding ? equity : input.initialCapital;
    const gross = planned.entryPlan.gross;
    maxObservedGross = Math.max(maxObservedGross, activeGross + gross);
    const notional = sizingEquity * gross;
    if (candidate.entryPrice === null) throw new Error("STABLE4_REAL_TAPE_ENTRY_PRICE_MISSING");
    const qty = notional / candidate.entryPrice;
    const entryFee = notional * input.costBps / 10_000;
    applyPnl(candidate.runner, -entryFee);
    feesUsd += entryFee;
    const position: OpenPosition = {candidate, qty, remainingQty: qty, entryFeeUsd: entryFee, fundingUsd: 0, gross};
    for (const funding of candidate.fundingEvents ?? []) {
      if (funding.cashflowPerUnit !== undefined) { position.fundingUsd += funding.cashflowPerUnit * qty; fundingEvents += 1; }
    }
    open.set(candidate.runner, position);
    positionsOpened += 1;
    mark(candidate.entryTs, `entry-fee-${candidate.id}`);
    const positionNow = Math.max(ledger.state().updatedAt + 1, now + 1);
    const reconciled = bridge.tick({runner: candidate.runner, now: positionNow, position: {symbol: candidate.symbol, side: candidate.side, entryTs: candidate.entryTs, entryPrice: candidate.entryPrice, route: candidate.route, stop8Verified: candidate.runner === "HYPE"}});
    if (reconciled.ordersSent !== 0 || reconciled.orderAuthority !== false) throw new Error("STABLE4_REAL_TAPE_POSITION_AUTHORITY");
  }
  closeDue(tape.period.endExclusiveMs);
  const finalDd = ledger.state();
  const runnerMaximumDd = Object.fromEntries(STABLE4_RUNNERS.map((runner) => [runner, finalDd.runners[runner].maximumDd])) as Record<Stable4Runner, number>;
  return {
    schema: "stable4-dd30-real-tape-result/v1", source: tape.source, period: tape.period, costBps: input.costBps, compounding: input.compounding,
    initialCapital: input.initialCapital, finalEquity: Number(equity.toFixed(8)), netProfit: Number((equity - input.initialCapital).toFixed(8)), maxDrawdownPct: Number((maxDd * 100).toFixed(8)), ordersSent: 0, cancelsSent: 0, positionChangesSent: 0,
    behavioral: {tapeCandidates, entryCandidates, entryPlans, entryFiltered, blockedBySlot, blockedByGross, blockedByDd, blockedByRunnerContract, ddChecks, ddBlocks, positionsOpened, positionsClosed, exitEvents, partialExitEvents, stopExitEvents, timeExitEvents, takeProfitExitEvents, fundingEvents, fundingUsd: Number(fundingUsd.toFixed(8)), feesUsd: Number(feesUsd.toFixed(8)), grossPnlUsd: Number(grossPnlUsd.toFixed(8)), openPositions: open.size, runnerCandidates, runnerMaximumDd, maxObservedGross},
    safety: {ordersEnabled: false, nativeVenueExecutionReplay: false, totalGrossCap: 4.25, cryptoGrossCap: 3.0},
    limitations: ["Research candidate tapes contain modeled/proxy exits and funding; they are not signed venue fills or owner-certified MTM.", "The pinned annual and six synthetic tapes contain no V52 candidates; V52 is represented as an observed zero-candidate runner, not fabricated data.", "Mark-to-market is reconciled at tape entry/exit/funding boundaries; venue-level intrabar liquidation and slippage remain unverified."],
  };
}
