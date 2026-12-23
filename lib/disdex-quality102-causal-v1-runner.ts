import { quality102GrossForFamily } from "../config/integratedProductionRiskPolicy";
import { appendStopIntent, reconcileStopLedger, retireStopLedger } from "./resident-stop-ledger";
import { residentStopPlan, verifyResidentStopPartial, retireResidentStop, ensureResidentStop, type ResidentStopGateway } from "./venue-resident-stop";
import { createHash, randomUUID } from "node:crypto";
import { selectQaon7Entry } from "./disdex-q102-qaon7-entry";
import { QAON7_H, QAON7_M5, QAON7_POLICY, qaon7ClosedM5Exit, qaon7DeadlineOpen, type QaonBar, type QaonOpen } from "./disdex-q102-qaon7-observation";
import type { Qaon7HistoryObservation } from "./disdex-q102-qaon7-runtime-path";
import type { Qaon7LifecycleStore } from "./disdex-q102-qaon7-state";

import {
    QUALITY102_CAUSAL_V1,
    type Quality102CausalV1Mode,
} from "@/config/disdexQuality102CausalV1Runtime";
import {
    QUALITY102_HIGH_VOL_MAX_HOLD_HOURS,
    QUALITY102_HIGH_VOL_TRAIL_DISTANCE,
    QUALITY102_HIGH_VOL_TRAIL_TRIGGER,
} from "@/lib/disdex-quality102-causal-pipeline";
import {
    buildQuality102CausalV1Signal,
    type Quality102CausalV1History,
    type Quality102CausalV1Signal,
} from "@/lib/disdex-quality102-causal-v1-signal";
import {
    type Quality102CausalV1PendingOrder,
    type Quality102CausalV1State,
    type Quality102CausalV1StateStore,
} from "@/lib/disdex-quality102-causal-v1-state";
import {
    markToMarketReducePosition,
    planStrictPortfolio,
    type StrictPortfolioPosition,
    type StrictPortfolioPlan,
    type StrictPortfolioIntent,
} from "@/lib/disdex-strict-portfolio-planner";
import type { AccountLockHandle } from "@/lib/disdex-account-order-lock";
import { FreshMarginGuardPreOrderRejection } from "@/lib/direct-trade-executor";
import {
    readDisDexV96KillSwitch,
} from "@/lib/disdex-v96-live-risk-controls";
import {
    readSharedCryptoDailyRisk,
    readSharedCryptoDailyRiskWithRolloverRetry,
} from "@/lib/disdex-shared-crypto-daily-risk";
import { isAsterDepositRequirementError } from "@/lib/aster-v3-client";
import { classifyAsterRateBudgetFailure } from "@/lib/disdex-aster-rate-budget-policy";
import { quality102GovernorGross, readPortfolioDdGovernor } from "@/lib/disdex-portfolio-dd-governor";
import { aggregatePendingExposure, readPendingExposureRegistry, type PendingExposureIdentity } from "@/lib/disdex-pending-exposure-registry";
import type { Q102EntryIssuanceJournal } from "./disdex-q102-entry-issuance";
import { classifyAsterSymbol } from "@/lib/disdex-aster-portfolio-classifier";
import { findManagedIdlePriorityShortProtectiveOrders, findManagedOrdinaryResidentStops, findManagedFetBrk48ProtectiveOrders, findManagedHypeZecProtectiveOrders, findManagedPenguRecoveryV8ProtectiveOrders, findManagedV12ProtectiveOrders, findManagedV12V4ProtectiveOrders } from "@/lib/disdex-managed-protective-orders";
import { reduceV12DynamicResidualForCoreConflict } from "@/lib/v12-dynamic-residual-live-reduction";
import { reduceFetBrk48ForCoreConflict } from "@/lib/fet-brk48-live-reduction";
import { isHypeZecSoleSharedCapacityCause, releaseHypeZecCapacityForPriorityEntry } from "@/lib/hype-zec-priority-capacity";
import { releaseIdleResidualLongForFormalEntry } from "@/lib/idle-residual-long-preemption";
import { applyQ102ProfitFloorBar, moreProtectiveStop, type ConfirmedFiveMinuteBar } from "@/lib/disdex-exit-overlay-contract";
import {
    advanceQ102HighVolShortProfitFloor,
    evaluateQ102HighVolLongH1Loss,
    evaluateQ102PbLongInitialAdverse,
    favorableGainPct,
    type Q102AdoptedExitReason,
} from "@/lib/disdex-quality102-adopted-exit-policy";
import type { Quality102Candle } from "@/lib/disdex-quality102-causal-pipeline";
import type { V12AsterLiveAdapter } from "@/lib/v12-aster-live-adapter";
import type {
    DirectAccountSnapshot,
    DirectMarketQuote,
    DirectOpenOrder,
    DirectPosition,
    DirectTradeCommand,
    DirectTradeExecutor,
    DirectTradeResult,
} from "@/lib/direct-trade-executor";
import type {
    LiveRunnerLock,
    LiveRunnerLockHandle,
} from "@/lib/live-runner-state";

const STRATEGY_ID = QUALITY102_CAUSAL_V1.strategyId;
const HOUR_MS = 3_600_000;
const MAX_DATA_AGE_MS = 5 * 60_000;
const EPSILON = 1e-9;

export type Quality102CausalV1TickStatus =
    | "disabled"
    | "locked"
    | "shadow"
    | "held"
    | "no-change"
    | "planned"
    | "completed"
    | "blocked-local"
    | "manual-review";

export interface Quality102CausalV1TickResult {
    status: Quality102CausalV1TickStatus;
    message: string;
    signal?: Quality102CausalV1Signal;
    idempotencyKey?: string;
    exitReason?: "hard_stop" | "profit_floor_0p5" | "profit_floor_1p0" | "trail_5pct_after_12pct" | "72h_time" | "time" | "qaon7_tp3" | "shared_risk_flatten" | Q102AdoptedExitReason;
    ordersSent?: number;
}

export interface Quality102CausalV1RunnerConfig {
    residentStopRequired?: boolean;
    profitFloorEnabled?: boolean;
    adoptedExitPoliciesEnabled?: boolean;
    qaon7EntryEnabled?: boolean;
    mode: Quality102CausalV1Mode;
    enabled: boolean;
    liveTradingEnabled: boolean;
    liveExecutionEnabled: boolean;
    operatorArmed: boolean;
    runtimeCommitSha: string;
    expectedRuntimeCommitSha: string;
    symbols: readonly string[];
    maximumGross: number;
    cryptoGrossCap: number;
    totalGrossCap: number;
    maximumPositions: number;
    maxSlippageBps: number;
    minimumOrderNotionalUsd: number;
    maximumEntryDelayMs: number;
    maximumDailyLossPct: number;
    maxDataAgeMs?: number;
    killSwitchPath?: string;
    sharedDailyRiskPath?: string;
    portfolioDdGovernorPath?: string;
    accountScope?: string;
    /**
     * Optional shared V12 adapter/state path. When present, Q102 may reclaim
     * only lower-priority V12 Dynamic residual capacity before a Core entry.
     */
    v12DynamicAdapter?: V12AsterLiveAdapter;
    v12StatePath?: string;
}

export interface Quality102CausalV1Logger {
    info(message: string, payload?: Record<string, unknown>): void;
    warn(message: string, payload?: Record<string, unknown>): void;
    error(message: string, payload?: Record<string, unknown>): void;
}

export interface Quality102CausalV1ReservationInput {
    strategyId: string;
    symbol: string;
    side: "LONG" | "SHORT" | "FLAT";
    gross: number;
    notionalUsd: number;
}

export interface Quality102CausalV1LockHandle extends LiveRunnerLockHandle {
    document?(): Promise<Awaited<ReturnType<AccountLockHandle["document"]>>>;
    reserve?(input: Quality102CausalV1ReservationInput): Promise<{ reservationId: string }>;
    releaseReservation?(reservationId: string, expected?: PendingExposureIdentity): Promise<void>;
}

export interface Quality102CausalV1AccountLock extends LiveRunnerLock {
    acquire(ownerId: string, accountScope?: string): Promise<Quality102CausalV1LockHandle | null>;
}

export interface Quality102CausalV1RunnerDependencies {
    residentStopGateway?: ResidentStopGateway;
    marketData: {
        load(force?: boolean): Promise<Quality102CausalV1History>;
        loadFiveMinute?(symbol: string): Promise<ConfirmedFiveMinuteBar>;
        loadQaon7ExitEvidence?(firstTs: number, closedBeforeTs: number, deadlineTs: number): Promise<{
            bars: readonly QaonBar[];
            deadlineOpen?: QaonOpen;
        }>;
    };
    executor: DirectTradeExecutor;
    stateStore: Quality102CausalV1StateStore;
    lock: Quality102CausalV1AccountLock;
    config: Quality102CausalV1RunnerConfig;
    logger?: Quality102CausalV1Logger;
    now?: () => number;
    riskReader?: () => Promise<string | undefined>;
    signalBuilder?: (input: {
        history: Quality102CausalV1History;
        decisionTs: number;
        sleeveOccupancy: { activePosition: boolean; unresolvedPendingEntry: boolean; basePositionActive?: boolean };
    }) => Quality102CausalV1Signal;
    decisionObserver?: (input: { history: Quality102CausalV1History; decisionTs: number }) => Promise<void>;
    qaon7Observer?: (input: { history: Quality102CausalV1History; decisionTs: number }) => Promise<Qaon7HistoryObservation | void>;
    qaon7Lifecycle?: Qaon7LifecycleStore;
    entryIssuance?: Q102EntryIssuanceJournal;
}

function defaultLogger(): Quality102CausalV1Logger {
    return {
        info: (message, payload) => console.log(JSON.stringify({ level: "info", strategyId: STRATEGY_ID, message, ...(payload || {}) })),
        warn: (message, payload) => console.warn(JSON.stringify({ level: "warn", strategyId: STRATEGY_ID, message, ...(payload || {}) })),
        error: (message, payload) => console.error(JSON.stringify({ level: "error", strategyId: STRATEGY_ID, message, ...(payload || {}) })),
    };
}

/**
 * A risk-blocked tick still completed the account/state read boundary. Keep
 * the durable document fresh so dependent portfolio readers do not confuse a
 * safety hold with a dead Q102 runner. This never changes pending/position
 * state and never enables an order.
 */
export function refreshQ102StateAfterRiskBlock(
    state: Quality102CausalV1State,
    now: number,
): Quality102CausalV1State {
    const timestamp = positive(now, "Q102 risk-block timestamp");
    state.updatedAt = timestamp;
    state.lastReconciledAt = timestamp;
    return state;
}

/**
 * Refresh the cross-runner state age only after fresh exchange account,
 * positions and open orders have been reconciled under the shared lock.
 * Never repair a stale document on an error path or while ownership is
 * ambiguous; the V52 reader must continue to block on such states.
 */
export function refreshQ102FlatStateAfterVerifiedReconciliation(
    state: Quality102CausalV1State,
    now: number,
): Quality102CausalV1State {
    if (state.position || state.pending) {
        throw new Error("Q102_FRESHNESS_REQUIRES_VERIFIED_FLAT_STATE");
    }
    const timestamp = positive(now, "Q102 verified flat reconciliation timestamp");
    state.updatedAt = timestamp;
    state.lastReconciledAt = timestamp;
    return state;
}

function positive(value: unknown, name: string): number {
    const parsed = Number(value);
    if (!Number.isFinite(parsed) || parsed <= 0) throw new Error(`${name} must be positive.`);
    return parsed;
}

function finite(value: unknown, fallback = 0): number {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
}

function isSharedCapacityBlock(reason: unknown) {
    const value = String(reason || "");
    return /^(CAPACITY_BLOCKED|CRYPTO_GROSS_CAP|TOTAL_GROSS_CAP|CRYPTO_ENTRY_GROSS_CAP|TOTAL_ENTRY_GROSS_CAP|PENDING_CRYPTO_GROSS|PENDING_TOTAL_GROSS|CRYPTO_GROSS_HARD_CAP|TOTAL_GROSS_HARD_CAP|.*_CAPACITY_BLOCKED)/.test(value);
}

function finiteSigned(value: unknown, name: string): number {
    const parsed = Number(value);
    if (!Number.isFinite(parsed)) throw new Error(`${name} must be finite.`);
    return parsed;
}

function nonZero(position: DirectPosition): boolean {
    return Number.isFinite(position.quantity) && Math.abs(position.quantity) > EPSILON;
}

function actualSide(position: DirectPosition): -1 | 1 {
    if (position.positionSide === "SHORT") return -1;
    if (position.positionSide === "LONG") return 1;
    return position.quantity < 0 ? -1 : 1;
}

function orderFilled(result: DirectTradeResult): boolean {
    return result.status === "FILLED" && result.executedQuantity > EPSILON;
}

function terminalWithoutExposure(result: DirectTradeResult): boolean {
    return ["REJECTED", "CANCELED", "EXPIRED"].includes(result.status) && result.executedQuantity <= EPSILON;
}

function qaon7VerifiedPartial(result: DirectTradeResult): boolean {
    return result.reconciled === true && result.executedQuantity > EPSILON
        && ["PARTIALLY_FILLED", "CANCELED", "EXPIRED"].includes(result.status);
}

function normalizedSymbols(symbols: readonly string[]): string[] {
    const values = symbols.map((symbol) => String(symbol || "").trim().toUpperCase()).filter(Boolean);
    if (!values.length) throw new Error("QUALITY102_CAUSAL_V1_SYMBOLS_REQUIRED");
    return [...new Set(values)].sort();
}

function q102Idempotency(signal: Quality102CausalV1Signal, gross: number): string {
    return createHash("sha256")
        .update([STRATEGY_ID, signal.referenceTs, signal.symbol || "", signal.side, gross.toFixed(12)].join("|"))
        .digest("hex");
}

function clientOrderId(idempotencyKey: string, reduceOnly: boolean): string {
    return `q102v1-${reduceOnly ? "exit" : "entry"}-${idempotencyKey}`.slice(0, 36);
}

function isKnownBasePosition(symbol: string): boolean {
    return classifyAsterSymbol(symbol).tradable;
}

function isKnownBaseOrder(order: DirectOpenOrder): boolean {
    if (isKnownBasePosition(order.symbol)) return true;
    return /^(v12-|dualls2-|v52-|v96-|win80-|ultra90-)/i.test(String(order.clientOrderId || ""));
}

function managedProtectiveOrders(
    openOrders: readonly DirectOpenOrder[],
    positions: readonly DirectPosition[],
): DirectOpenOrder[] {
    const managed = new Set<DirectOpenOrder>([
        ...findManagedHypeZecProtectiveOrders(openOrders, positions),
        ...findManagedOrdinaryResidentStops(openOrders, positions),
        ...findManagedPenguRecoveryV8ProtectiveOrders(openOrders, positions),
        ...findManagedV12ProtectiveOrders(openOrders, positions),
        ...findManagedV12V4ProtectiveOrders(openOrders, positions),
        ...findManagedFetBrk48ProtectiveOrders(openOrders, positions),
        ...findManagedIdlePriorityShortProtectiveOrders(openOrders, positions),
    ]);
    return openOrders.filter((order) => managed.has(order));
}

function protectedPeerExposure(positions: readonly DirectPosition[], openOrders: readonly DirectOpenOrder[]): boolean {
    const active = positions.filter(nonZero);
    const managed = managedProtectiveOrders(openOrders, active);
    if (new Set(active.map(position => position.symbol.toUpperCase())).size !== active.length) return false;
    return active.every(position => {
        const orders = managed.filter(order => order.symbol.toUpperCase() === position.symbol.toUpperCase()
            && /^STOP(?:_|$)/i.test(String(order.type)) && order.reduceOnly === true
            && order.side === (actualSide(position) > 0 ? "SELL" : "BUY")
            && !order.clientOrderId.startsWith("q102v1-"));
        const protectedQuantity = orders.reduce((sum, order) => sum + order.quantity - order.executedQuantity, 0);
        return Math.abs(protectedQuantity - Math.abs(position.quantity)) <= Math.max(1e-8, Math.abs(position.quantity) * 0.01);
    });
}

function grossForPosition(position: DirectPosition, equity: number): number {
    const notional = Number(position.notionalUsd);
    return equity > 0 && Number.isFinite(notional) && notional > 0 ? notional / equity : 0;
}

function requiredDynamicTrimGross(
    positions: readonly DirectPosition[],
    equity: number,
    requestedGross: number,
    cryptoCap: number,
    totalCap: number,
): number {
    const cryptoGross = positions.filter(nonZero).reduce((sum, position) => {
        const classification = classifyAsterSymbol(position.symbol);
        return classification.assetClass === "CRYPTO"
            ? sum + grossForPosition(position, equity)
            : sum;
    }, 0);
    const totalGross = positions.filter(nonZero).reduce((sum, position) => sum + grossForPosition(position, equity), 0);
    return Math.max(
        0,
        cryptoGross + Math.max(0, requestedGross) - cryptoCap,
        totalGross + Math.max(0, requestedGross) - totalCap,
    );
}

function validQuote(quote: DirectMarketQuote, expectedSymbol: string, now: number, maxAgeMs: number): boolean {
    return quote.symbol.trim().toUpperCase() === expectedSymbol.trim().toUpperCase()
        && Number.isFinite(quote.bidPrice)
        && Number.isFinite(quote.askPrice)
        && quote.bidPrice > 0
        && quote.askPrice > 0
        && quote.askPrice >= quote.bidPrice
        && Number.isFinite(quote.midPrice)
        && quote.midPrice > 0
        && Number.isFinite(quote.spreadBps)
        && quote.spreadBps >= 0
        // A zero-sized book side is not executable liquidity. Treat it as
        // stale/invalid so a live entry or reduction cannot be submitted
        // against a quote that has no quantity behind it.
        && Number.isFinite(quote.bidQuantity)
        && quote.bidQuantity > 0
        && Number.isFinite(quote.askQuantity)
        && quote.askQuantity > 0
        && Number.isFinite(quote.updatedAt)
        && quote.updatedAt > 0
        && quote.updatedAt <= now
        && now - quote.updatedAt <= maxAgeMs;
}

function strictBasePosition(position: DirectPosition, now: number): StrictPortfolioPosition {
    const classification = classifyAsterSymbol(position.symbol);
    if (!classification.tradable) throw new Error(`UNKNOWN_POSITION_OWNERSHIP:${position.symbol}`);
    const strategy = classification.sleeve === "V12"
        ? "V12"
        : classification.sleeve === "PENGU_DUAL_LS_V2"
            ? "PENGU_DUAL_LS_V2"
            : classification.sleeve === "FET_RESIDUAL"
                ? "FET_RESIDUAL"
                : classification.sleeve === "HYPE_LONG"
                    ? "HYPE_LONG"
                    : classification.sleeve === "ZEC_LONG"
                        ? "ZEC_LONG"
                    : classification.sleeve === "IDLE_PRIORITY_SHORT"
                        ? "IDLE_PRIORITY_SHORT"
                : "V52";
    const updatedAt = positive(position.updatedAt, "base position updatedAt");
    if (updatedAt > now) throw new Error(`BASE_POSITION_TIMESTAMP_IN_FUTURE:${position.symbol}`);
    const markPrice = positive(position.markPrice, "base position markPrice");
    return {
        id: `aster:${position.symbol.toUpperCase()}:${position.positionSide}`,
        strategy,
        symbol: position.symbol.toUpperCase(),
        side: actualSide(position) > 0 ? "LONG" : "SHORT",
        quantity: positive(Math.abs(position.quantity), "base position quantity"),
        entryPrice: positive(position.entryPrice, "base position entryPrice"),
        markPrice,
        entryTs: updatedAt,
        updatedAt,
        markSource: strategy === "FET_RESIDUAL" ? "LIVE_MARKET_QUOTE" : undefined,
        markSourceEvidence: strategy === "FET_RESIDUAL"
            ? { source: "LIVE_MARKET_QUOTE", timestamp: updatedAt, price: markPrice, crossChecked: true }
            : undefined,
    };
}

function strictCausalPosition(
    actual: DirectPosition,
    statePosition: NonNullable<Quality102CausalV1State["position"]>,
    quote: DirectMarketQuote,
): StrictPortfolioPosition {
    const markTs = positive(quote.updatedAt, "causal quote updatedAt");
    return {
        id: `aster:q102:${actual.symbol.toUpperCase()}`,
        strategy: STRATEGY_ID,
        symbol: actual.symbol.toUpperCase(),
        side: statePosition.side > 0 ? "LONG" : "SHORT",
        quantity: positive(Math.abs(actual.quantity), "causal position quantity"),
        entryPrice: positive(statePosition.entryPrice, "causal position entryPrice"),
        markPrice: positive(quote.midPrice, "causal quote midPrice"),
        entryTs: positive(statePosition.entryTs, "causal position entryTs"),
        updatedAt: markTs,
        feeBpsPerSide: 0,
        fundingPerDay: 0,
        markSource: "LIVE_MARKET_QUOTE",
        markSourceEvidence: {
            source: "LIVE_MARKET_QUOTE",
            timestamp: markTs,
            price: quote.midPrice,
            crossChecked: true,
        },
    };
}

function q102ActualPositions(positions: readonly DirectPosition[], statePosition?: Quality102CausalV1State["position"]): DirectPosition[] {
    if (!statePosition) return [];
    return positions.filter((position) => position.symbol.toUpperCase() === statePosition.symbol.toUpperCase() && nonZero(position));
}

function positionMatchesState(actual: DirectPosition, statePosition: NonNullable<Quality102CausalV1State["position"]>): boolean {
    return actual.symbol.toUpperCase() === statePosition.symbol.toUpperCase()
        && actualSide(actual) === statePosition.side
        && Math.abs(Math.abs(actual.quantity) - statePosition.quantity) <= Math.max(1e-8, statePosition.quantity * 0.01);
}

function exposurePositions(positions: readonly DirectPosition[], statePosition?: Quality102CausalV1State["position"]): DirectPosition[] {
    const q102 = q102ActualPositions(positions, statePosition);
    if (statePosition && (q102.length !== 1 || !positionMatchesState(q102[0], statePosition))) {
        throw new Error("Q102_STATE_POSITION_MISMATCH");
    }
    for (const position of positions.filter(nonZero)) {
        if (statePosition && positionMatchesState(position, statePosition)) continue;
        if (!isKnownBasePosition(position.symbol)) throw new Error(`UNKNOWN_POSITION_OWNERSHIP:${position.symbol}`);
    }
    return q102;
}

function accountEquity(account: DirectAccountSnapshot, positions: readonly DirectPosition[]): number {
    const equity = account.walletBalance + positions.reduce((sum, position) => sum + finiteSigned(position.unrealizedPnl, `${position.symbol} unrealizedPnl`), 0);
    return positive(equity, "account equity");
}

function validatePositionSnapshot(position: DirectPosition, now: number, maxAgeMs: number): void {
    const symbol = String(position.symbol || "").trim().toUpperCase();
    if (!symbol) throw new Error("Q102_POSITION_SYMBOL_INVALID");
    if (!Number.isFinite(position.quantity) || !Number.isFinite(position.notionalUsd) || !Number.isFinite(position.unrealizedPnl) || !Number.isFinite(position.pnlPct)) {
        throw new Error(`Q102_POSITION_NUMERIC_FIELD_INVALID:${symbol}`);
    }
    if (!Number.isFinite(position.updatedAt) || position.updatedAt <= 0 || position.updatedAt > now || now - position.updatedAt > maxAgeMs) {
        throw new Error(`Q102_POSITION_STALE_OR_INVALID:${symbol}`);
    }
    if (nonZero(position)) {
        if (!(position.entryPrice > 0) || !(position.markPrice > 0) || !(position.notionalUsd > 0) || !(position.leverage > 0)) {
            throw new Error(`Q102_POSITION_EXPOSURE_INVALID:${symbol}`);
        }
    }
    if (position.positionSide !== "BOTH" && position.positionSide !== "LONG" && position.positionSide !== "SHORT") {
        throw new Error(`Q102_POSITION_SIDE_INVALID:${symbol}`);
    }
}

function activePositionOrUndefined(state: Quality102CausalV1State, positions: readonly DirectPosition[]): DirectPosition | undefined {
    if (!state.position) return undefined;
    const actual = q102ActualPositions(positions, state.position);
    if (actual.length !== 1 || !positionMatchesState(actual[0], state.position)) throw new Error("Q102_STATE_POSITION_MISMATCH");
    return actual[0];
}

export function quality102ExitReasonForState(
    statePosition: NonNullable<Quality102CausalV1State["position"]>,
    markPrice: number,
    now: number,
): "hard_stop" | "profit_floor_0p5" | "profit_floor_1p0" | "trail_5pct_after_12pct" | "72h_time" | "time" | undefined {
    const hardStop = statePosition.hardStop;
    if (!(hardStop && Number.isFinite(markPrice) && markPrice > 0 && Number.isFinite(now) && now >= statePosition.entryTs)) return undefined;
    const long = statePosition.side > 0;
    if (statePosition.profitFloorArmed && statePosition.profitFloorStopPrice && ((long && markPrice <= statePosition.profitFloorStopPrice) || (!long && markPrice >= statePosition.profitFloorStopPrice))) {
        return statePosition.profitFloorStage === 2 ? "profit_floor_1p0" : "profit_floor_0p5";
    }
    const stopPrice = long ? statePosition.entryPrice * (1 - hardStop) : statePosition.entryPrice * (1 + hardStop);
    if ((long && markPrice <= stopPrice) || (!long && markPrice >= stopPrice)) return "hard_stop";
    if (statePosition.variant === QAON7_POLICY.route) return undefined;

    if (statePosition.exitPolicy === "FIXED_HOLD_STOP") {
        const maxHoldHours = statePosition.maxHoldHours;
        if (!(maxHoldHours && Number.isFinite(maxHoldHours) && maxHoldHours > 0)) return undefined;
        return now - statePosition.entryTs >= maxHoldHours * HOUR_MS ? "time" : undefined;
    }

    const bestPrice = statePosition.bestPrice;
    if (!(bestPrice && Number.isFinite(bestPrice) && bestPrice > 0)) return undefined;
    const trailActive = statePosition.trailActive === true
        || (long ? bestPrice / statePosition.entryPrice - 1 : 1 - bestPrice / statePosition.entryPrice) >= QUALITY102_HIGH_VOL_TRAIL_TRIGGER - 1e-15;
    if (trailActive) {
        const trailPrice = long ? bestPrice * (1 - QUALITY102_HIGH_VOL_TRAIL_DISTANCE) : bestPrice * (1 + QUALITY102_HIGH_VOL_TRAIL_DISTANCE);
        if ((long && markPrice <= trailPrice) || (!long && markPrice >= trailPrice)) return "trail_5pct_after_12pct";
    }
    const maxHoldHours = statePosition.maxHoldHours || QUALITY102_HIGH_VOL_MAX_HOLD_HOURS;
    if (now - statePosition.entryTs >= maxHoldHours * HOUR_MS) return "72h_time";
    return undefined;
}

/**
 * Evaluate only the explicitly adopted Q102 exit overlays.  This helper is
 * deliberately separate from the historical/base exit function so enabling
 * the overlays cannot change another Q102 family, side, or exit policy.
 */
export function quality102AdoptedExitReasonForState(
    statePosition: NonNullable<Quality102CausalV1State["position"]>,
    markPrice: number,
    now: number,
    candles: readonly Quality102Candle[],
    enabled: boolean,
): {
    reason?: Q102AdoptedExitReason;
    maxFavorablePct: number;
    h1LossConsecutive: number;
    h1LastConfirmedCloseTs?: number;
} {
    const side = statePosition.side > 0 ? "LONG" : "SHORT";
    const bestPrice = statePosition.bestPrice && Number.isFinite(statePosition.bestPrice)
        ? statePosition.bestPrice
        : statePosition.entryPrice;
    const observedMfe = favorableGainPct(side, statePosition.entryPrice, bestPrice);
    const maxFavorablePct = Math.max(
        Number.isFinite(statePosition.initialAdverseBestGainPct)
            ? statePosition.initialAdverseBestGainPct || 0
            : 0,
        observedMfe,
    );
    if (!enabled) return { maxFavorablePct, h1LossConsecutive: statePosition.h1LossConsecutive || 0, ...(statePosition.h1LastConfirmedCloseTs === undefined ? {} : { h1LastConfirmedCloseTs: statePosition.h1LastConfirmedCloseTs }) };

    const pbReason = evaluateQ102PbLongInitialAdverse({
        family: statePosition.family,
        side,
        entryPrice: statePosition.entryPrice,
        entryTs: statePosition.entryTs,
        now,
        markPrice,
        maxFavorablePct,
    });
    if (pbReason) return { reason: pbReason, maxFavorablePct, h1LossConsecutive: statePosition.h1LossConsecutive || 0, ...(statePosition.h1LastConfirmedCloseTs === undefined ? {} : { h1LastConfirmedCloseTs: statePosition.h1LastConfirmedCloseTs }) };

    const h1 = evaluateQ102HighVolLongH1Loss({
        family: statePosition.family,
        side,
        entryPrice: statePosition.entryPrice,
        entryTs: statePosition.entryTs,
        now,
        candles,
    });
    return {
        ...(h1.reason === undefined ? {} : { reason: h1.reason }),
        maxFavorablePct,
        h1LossConsecutive: h1.consecutiveLossCloses,
        ...(h1.lastConfirmedCloseTs === undefined ? {} : { h1LastConfirmedCloseTs: h1.lastConfirmedCloseTs }),
    };
}

export class Quality102CausalV1Runner {
    private readonly log: Quality102CausalV1Logger;
    private readonly now: () => number;
    private readonly symbols: string[];
    private readonly symbolSet: ReadonlySet<string>;

    constructor(private readonly dependencies: Quality102CausalV1RunnerDependencies) {
        this.log = dependencies.logger || defaultLogger();
        this.now = dependencies.now || Date.now;
        this.symbols = normalizedSymbols(dependencies.config.symbols);
        this.symbolSet = new Set(this.symbols);
        if (Math.abs(dependencies.config.maximumGross - QUALITY102_CAUSAL_V1.maximumGross) > EPSILON
            || Math.abs(dependencies.config.cryptoGrossCap - QUALITY102_CAUSAL_V1.cryptoGrossCap) > EPSILON
            || Math.abs(dependencies.config.totalGrossCap - QUALITY102_CAUSAL_V1.totalGrossCap) > EPSILON
            || dependencies.config.maximumPositions !== QUALITY102_CAUSAL_V1.maximumPositions) {
            throw new Error("QUALITY102_CAUSAL_V1_GROSS_CONFIG_MISMATCH");
        }
    }

    private ensureLiveGate() {
        const config = this.dependencies.config;
        if (config.mode !== "LIVE") return;
        if (!config.enabled) throw new Error("QUALITY102_CAUSAL_V1_DISABLED");
        if (!config.liveTradingEnabled) throw new Error("QUALITY102_CAUSAL_V1_LIVE_TRADING_GATE_REQUIRED");
        if (!config.liveExecutionEnabled) throw new Error("QUALITY102_CAUSAL_V1_LIVE_EXECUTION_GATE_REQUIRED");
        if (!config.operatorArmed) throw new Error("OPERATOR_ARM_REQUIRED");
        if (config.qaon7EntryEnabled && (!config.residentStopRequired || !this.dependencies.residentStopGateway || !this.dependencies.qaon7Lifecycle)) {
            throw new Error("QAON7_LIFECYCLE_AND_RESIDENT_STOP_REQUIRED");
        }
        if (!/^[0-9a-f]{40}$/i.test(config.runtimeCommitSha) || config.runtimeCommitSha.toLowerCase() !== config.expectedRuntimeCommitSha.toLowerCase()) {
            throw new Error("QUALITY102_CAUSAL_V1_RUNTIME_SHA_MISMATCH");
        }
    }

    private async preemptFetForCoreEntry(causeIdempotencyKey: string): Promise<boolean> {
        const adapter = this.dependencies.config.v12DynamicAdapter;
        if (!adapter) throw new Error("QUALITY102_FET_PREEMPT_ADAPTER_REQUIRED");
        const result = await reduceFetBrk48ForCoreConflict({
            executor: this.dependencies.executor,
            adapter,
            causeIdempotencyKey,
            statePath: process.env.FET_BRK48_STATE_PATH,
            maxSlippageBps: this.dependencies.config.maxSlippageBps,
            expectedRuntimeSha: process.env.DISDEX_RUNTIME_COMMIT_SHA,
            now: this.now,
        });
        if (result.status === "blocked") throw new Error(`QUALITY102_FET_PREEMPT_BLOCKED:${result.message}`);
        return result.status === "reduced";
    }

    private async trimDynamicForCoreEntry(
        positions: readonly DirectPosition[],
        equity: number,
        requestedGross: number,
        causeIdempotencyKey: string,
    ): Promise<boolean> {
        const adapter = this.dependencies.config.v12DynamicAdapter;
        const statePath = String(this.dependencies.config.v12StatePath || "").trim();
        if (!adapter || !statePath) return false;
        const requiredGross = requiredDynamicTrimGross(
            positions,
            equity,
            requestedGross,
            this.dependencies.config.cryptoGrossCap,
            this.dependencies.config.totalGrossCap,
        );
        if (!(requiredGross > EPSILON)) return false;
        const trim = await reduceV12DynamicResidualForCoreConflict({
            adapter,
            requiredGross,
            equity,
            causeIdempotencyKey,
            statePath,
            maxDataAgeMs: this.dependencies.config.maxDataAgeMs,
            now: this.now,
        });
        if (trim.status === "blocked") throw new Error("QUALITY102_V12_DYNAMIC_REDUCTION_BLOCKED:" + trim.message);
        return trim.status === "reduced" && trim.trimmedGross > EPSILON;
    }

    private async preemptHypeZecForCoreEntry(
        lock: Quality102CausalV1LockHandle,
        signal: Quality102CausalV1Signal,
        positions: DirectPosition[],
        equity: number,
        targetGross: number,
        pendingCryptoGross: number,
        pendingTotalGross: number,
    ) {
        if (!/^(1|true|yes|on)$/i.test(String(process.env.DISDEX_HYPE_ZEC_PREEMPTION_ENABLED || "").trim())) return undefined;
        const adapter = this.dependencies.config.v12DynamicAdapter;
        if (!adapter || typeof lock.document !== "function") return { status: "blocked" as const, message: "QUALITY102_HYPE_ZEC_PREEMPTION_LOCK_OR_ADAPTER_REQUIRED" };
        const candidateSymbol = String(signal.symbol || "").trim().toUpperCase();
        if (!candidateSymbol) return { status: "blocked" as const, message: "QUALITY102_HYPE_ZEC_PREEMPTION_SYMBOL_REQUIRED" };
        const candidate: StrictPortfolioIntent = {
            idempotencyKey: `${STRATEGY_ID}|${signal.referenceTs}|${signal.symbol}|${signal.side}|ENTRY`,
            strategy: STRATEGY_ID,
            symbol: candidateSymbol,
            side: signal.side > 0 ? "LONG" : "SHORT",
            gross: targetGross,
            requestedGross: targetGross,
            notionalUsd: targetGross * equity,
            signalTs: signal.referenceTs,
        };
        return releaseHypeZecCapacityForPriorityEntry({
            adapter,
            executor: this.dependencies.executor,
            lock: lock as unknown as AccountLockHandle,
            positions,
            equityUsd: equity,
            candidate,
            pendingCryptoGross,
            pendingTotalGross,
            cryptoEntryCap: this.dependencies.config.cryptoGrossCap,
            totalEntryCap: this.dependencies.config.totalGrossCap,
            causeIdempotencyKey: candidate.idempotencyKey,
            expectedRuntimeSha: this.dependencies.config.runtimeCommitSha,
            enabled: true,
            statePath: process.env.DISDEX_HYPE_ZEC_PREEMPTION_STATE_PATH,
            maxSlippageBps: this.dependencies.config.maxSlippageBps,
            now: this.now,
        });
    }

    private async integratedGrossContext(now: number, account: DirectAccountSnapshot, symbol: string, excludeCurrentQ102Pending = false) {
        const riskPath = String(this.dependencies.config.sharedDailyRiskPath || "").trim();
        const risk = riskPath
            ? await readSharedCryptoDailyRisk(riskPath, now).catch(() => ({ ok: false as const }))
            : { ok: false as const };
        const ddPath = String(this.dependencies.config.portfolioDdGovernorPath || "").trim();
        const portfolioDdGovernor = ddPath
            ? await readPortfolioDdGovernor(ddPath).catch(() => undefined)
            : undefined;
        const journal = this.dependencies.entryIssuance;
        const registry = journal ? await journal.readFreshRegistry(now) : await readPendingExposureRegistry();
        if (journal && registry.entries.some(row => row.status !== "RELEASED"
            && (row.symbol === symbol.toUpperCase() || row.strategyId.toUpperCase() === STRATEGY_ID))) {
            throw new Error("Q102_SHARED_SLOT_OR_SYMBOL_RESERVED");
        }
        return {
            availableBalanceUsd: account.availableBalance,
            sharedDailyRisk: risk.ok ? risk.state : undefined,
            portfolioDdGovernor,
            pendingExposure: aggregatePendingExposure(
                registry,
                !journal && excludeCurrentQ102Pending ? { excludeStrategyIds: [STRATEGY_ID] } : undefined,
            ),
        };
    }

    private async sharedRiskStatus(): Promise<{ reason: string; flattenExisting: boolean } | undefined> {
        if (this.dependencies.config.mode !== "LIVE") return undefined;
        if (this.dependencies.riskReader) {
            const reason = await this.dependencies.riskReader();
            return reason ? { reason, flattenExisting: false } : undefined;
        }
        const killPath = String(this.dependencies.config.killSwitchPath || "").trim();
        const riskPath = String(this.dependencies.config.sharedDailyRiskPath || "").trim();
        if (!killPath) return { reason: "QUALITY102_CAUSAL_V1_KILL_SWITCH_PATH_REQUIRED", flattenExisting: false };
        if (!riskPath) return { reason: "QUALITY102_CAUSAL_V1_DAILY_RISK_PATH_REQUIRED", flattenExisting: false };
        const kill = await readDisDexV96KillSwitch(killPath, { acceptStable4GlobalHold: true });
        if (kill) {
            return {
                reason: `SHARED_KILL_SWITCH:${kill.reason}`,
                flattenExisting: kill.action === "FLATTEN_MANAGED",
            };
        }
        const risk = await readSharedCryptoDailyRisk(riskPath, this.now());
        if (!risk.ok) {
            return {
                reason: `SHARED_CRYPTO_DAILY_RISK:${risk.reason}`,
                flattenExisting: risk.reason === "DAILY_LOSS_TRIPPED" || risk.state?.tripped === true,
            };
        }
        if (risk.state?.tripped) {
            return {
                reason: "SHARED_CRYPTO_DAILY_LOSS:TRIPPED",
                flattenExisting: true,
            };
        }
        return undefined;
    }

    private buildSignal(history: Quality102CausalV1History, decisionTs: number, activePosition: boolean, unresolvedPendingEntry: boolean, basePositionActive = false) {
        const input = { history, decisionTs, sleeveOccupancy: { activePosition, unresolvedPendingEntry, basePositionActive } } as const;
        return this.dependencies.signalBuilder
            ? this.dependencies.signalBuilder(input)
            : buildQuality102CausalV1Signal(input);
    }

    private recordFailure(state: Quality102CausalV1State, error: unknown, idempotencyKey?: string): string {
        const message = error instanceof Error ? error.message : String(error);
        state.failures = [...state.failures, { occurredAt: this.now(), message, idempotencyKey }].slice(-100);
        return message;
    }

    private async manualReview(state: Quality102CausalV1State, message: string, idempotencyKey?: string): Promise<Quality102CausalV1TickResult> {
        if (state.pending) {
            state.pending.phase = "manual_review";
            state.pending.lastError = message;
            state.pending.updatedAt = this.now();
        }
        this.recordFailure(state, message, idempotencyKey);
        await this.dependencies.stateStore.save(state);
        this.log.error("Q102 causal v1 manual review", { message, idempotencyKey });
        return { status: "manual-review", message, idempotencyKey, ordersSent: 0 };
    }

    private async recordUnknownSubmission(state: Quality102CausalV1State, pending: Quality102CausalV1PendingOrder, message: string): Promise<Quality102CausalV1TickResult> {
        // Keep submitted durable so the next cycle can only query the same ID.
        pending.lastError = message;
        pending.updatedAt = this.now();
        this.recordFailure(state, message, pending.idempotencyKey);
        await this.dependencies.stateStore.save(state);
        return { status: "manual-review", message, idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
    }

    private initialDaemonReconciliationRequired(state: Quality102CausalV1State): boolean {
        if (this.dependencies.config.mode !== "LIVE") return false;
        return state.initialDaemonReconciliation?.runtimeCommitSha.toLowerCase()
            !== this.dependencies.config.runtimeCommitSha.toLowerCase();
    }

    private async reconcileStopFill(state: Quality102CausalV1State): Promise<Quality102CausalV1TickResult | undefined> {
        const p=state.position;if(!p||!p.hardStop)return;
        const actual=q102ActualPositions(await this.dependencies.executor.getPositions(),p)[0];const remaining=actual?Math.abs(actual.quantity):0;
        if(actual && (remaining>p.quantity+1e-8 || actualSide(actual)!==p.side))return this.manualReview(state,"Q102_RESIDENT_STOP_POSITION_MISMATCH");
        if(actual&&Math.abs(remaining-p.quantity)<=1e-8)return;
        const g=this.dependencies.residentStopGateway!;
        const baseStop = p.side > 0 ? p.entryPrice * (1 - p.hardStop!) : p.entryPrice * (1 + p.hardStop!);
        const plan=residentStopPlan({strategy:"Q102",symbol:p.symbol,side:p.side,entryTs:p.entryTs,entryPrice:p.entryPrice,quantity:p.quantity,stopFraction:p.hardStop!,stopPriceOverride:moreProtectiveStop(p.side > 0 ? "LONG" : "SHORT", baseStop, p.profitFloorStopPrice)});
        p.stopLedger=p.stopLedger??appendStopIntent(undefined,plan,p.quantity,(p.acceptedEntryGross ?? quality102GrossForFamily(p.family,p.side)));
        try{
            const proof=await reconcileStopLedger(p.stopLedger,remaining,id=>this.dependencies.executor.reconcileOrder(p.symbol,id),state.pending);
            await this.dependencies.stateStore.save(state);
            if(remaining>0){
                const active=await g.openOrders(p.symbol);
                const owned=active.filter(o=>p.stopLedger!.plans.some(a=>a.clientOrderId===o.clientOrderId)&&o.symbol===p.symbol&&o.side===(p.side>0?"SELL":"BUY")&&o.reduceOnly&&Math.abs(o.quantity-o.executedQuantity-remaining)<=1e-8);
                if(owned.length!==1)return this.manualReview(state,"Q102_RESIDENT_STOP_REMAINING_PROTECTION_AMBIGUOUS");
                const o=owned[0];
                for(const old of active.filter(a=>a.clientOrderId!==o.clientOrderId&&p.stopLedger!.plans.some(plan=>plan.clientOrderId===a.clientOrderId))){
                    if(old.symbol!==o.symbol||old.side!==o.side||!old.reduceOnly)throw Error("STOP_REPLACEMENT_OLD_IDENTITY");
                    await g.cancel(old.symbol,old.clientOrderId);const check=await g.getOrder(old.symbol,old.clientOrderId);if(!["CANCELED","FILLED","EXPIRED"].includes(check.status))throw Error("STOP_REPLACEMENT_CANCEL_UNVERIFIED");
                }
                const current=await g.getOrder(o.symbol,o.clientOrderId);if(!["NEW","PARTIALLY_FILLED"].includes(current.status)||Math.abs(current.quantity-current.executedQuantity-remaining)>1e-8)throw Error("STOP_REPLACEMENT_CHANGED_DURING_RECONCILIATION");
                p.residentStop={protected:true,clientOrderId:o.clientOrderId,orderId:o.orderId,symbol:o.symbol,side:o.side,quantity:remaining,originalQuantity:o.quantity,stopPrice:o.stopPrice,readBackStatus:"VERIFIED",lastReconciledAt:this.now()};
                if(state.pending?.phase==="planned"&&state.pending.reduceOnly)state.pending.quantity=remaining;
                p.quantity=remaining;
                await this.dependencies.stateStore.save(state);
                return this.protectPosition(state);
            }
            const ts=proof.updatedAt||this.now();const pending:Quality102CausalV1PendingOrder={idempotencyKey:plan.clientOrderId,clientOrderId:plan.clientOrderId,phase:"submitted",side:plan.side,quantity:p.stopLedger.originalQuantity,reduceOnly:true,referenceTs:ts,createdAt:ts,updatedAt:ts,symbol:p.symbol,reason:"hard_stop"};
            const fill:any={symbol:p.symbol,clientOrderId:pending.clientOrderId,side:plan.side,status:"FILLED",executedQuantity:p.stopLedger.originalQuantity,averagePrice:proof.averagePrice,residentLedgerAggregated:true,reduceOnly:true,executionUnknown:false,updatedAt:ts};
            return this.applyFilledExit(state,pending,fill);
        }catch(error){return this.manualReview(state,"Q102_RESIDENT_STOP_FILL_RECONCILIATION:"+(error instanceof Error?error.message:String(error)));}
    }

    private async updateProfitFloorState(state: Quality102CausalV1State): Promise<"profit_floor_0p5" | "profit_floor_1p0" | "manual_review" | undefined> {
        const position = state.position;
        if (position?.variant === QAON7_POLICY.route) return undefined;
        const adoptedHighVolShort = position?.family === "HIGH_VOL"
            && position.side < 0
            && this.dependencies.config.adoptedExitPoliciesEnabled === true;
        if (!position || (this.dependencies.config.profitFloorEnabled !== true && !adoptedHighVolShort)) return undefined;
        const loader = this.dependencies.marketData.loadFiveMinute;
        if (!loader) {
            await this.manualReview(state, "Q102_PROFIT_FLOOR_5M_SOURCE_UNAVAILABLE");
            return "manual_review";
        }
        try {
            const bar = await loader(position.symbol);
            const transition = adoptedHighVolShort
                ? advanceQ102HighVolShortProfitFloor({
                    family: position.family,
                    side: "SHORT",
                    entryPrice: position.entryPrice,
                    state: {
                        armed: position.profitFloorArmed === true,
                        stage: position.profitFloorStage ?? (position.profitFloorArmed ? 1 : 0),
                        stopPrice: position.profitFloorStopPrice,
                        bestGainPct: position.profitFloorBestGainPct ?? 0,
                        lastConfirmedBarTs: position.profitFloorLastConfirmed5mTs,
                    },
                    bar,
                })
                : applyQ102ProfitFloorBar({
                    side: position.side > 0 ? "LONG" : "SHORT",
                    entryPrice: position.entryPrice,
                    state: {
                        armed: position.profitFloorArmed === true,
                        stopPrice: position.profitFloorStopPrice,
                        bestGainPct: position.profitFloorBestGainPct ?? 0,
                        lastConfirmedBarTs: position.profitFloorLastConfirmed5mTs,
                    },
                    bar,
                });
            position.profitFloorArmed = transition.state.armed;
            position.profitFloorStopPrice = transition.state.stopPrice;
            position.profitFloorBestGainPct = transition.state.bestGainPct;
            position.profitFloorLastConfirmed5mTs = transition.state.lastConfirmedBarTs;
            if ("stage" in transition.state) position.profitFloorStage = transition.state.stage;
            await this.dependencies.stateStore.save(state);
            return transition.stopHit
                ? ("stage" in transition.state && transition.state.stage === 2 ? "profit_floor_1p0" : "profit_floor_0p5")
                : undefined;
        } catch (error) {
            await this.manualReview(state, `Q102_PROFIT_FLOOR_5M_REVIEW:${error instanceof Error ? error.message : String(error)}`);
            return "manual_review";
        }
    }

    async qaon7ExitMonitoringRequired(): Promise<boolean> {
        const state = await this.dependencies.stateStore.load();
        return state.position?.variant === QAON7_POLICY.route || state.pending?.variant === QAON7_POLICY.route;
    }

    private async qaon7ExitReason(state: Quality102CausalV1State): Promise<"hard_stop" | "qaon7_tp3" | "time" | undefined> {
        const position = state.position!;
        const now = this.now();
        const store = this.dependencies.qaon7Lifecycle;
        const lifecycle = await store?.load();
        if (!store || !lifecycle || lifecycle.filledAt !== position.entryTs
            || position.symbol !== QAON7_POLICY.symbol || position.hardStop !== QAON7_POLICY.stop
            || position.maxHoldHours !== QAON7_POLICY.holdHours) throw new Error("QAON7_EXIT_LIFECYCLE_MISMATCH");
        const referenceTs = lifecycle.referenceTs;
        const deadline = referenceTs + QAON7_POLICY.holdHours * QAON7_H;
        const beforeTs = Math.min(deadline, Math.floor(now / QAON7_M5) * QAON7_M5);
        // A candle that started before the actual fill cannot prove a post-fill touch.
        const firstTs = lifecycle.lastConfirmed5mTs === undefined
            ? Math.ceil(position.entryTs / QAON7_M5) * QAON7_M5
            : lifecycle.lastConfirmed5mTs + QAON7_M5;
        if (now < deadline && firstTs >= beforeTs) return undefined;
        const source = this.dependencies.marketData;
        if (!source.loadQaon7ExitEvidence) throw new Error("QAON7_EXIT_EVIDENCE_SOURCE_UNAVAILABLE");
        const start = Math.min(firstTs, deadline);
        const evidence = await source.loadQaon7ExitEvidence(start, beforeTs, deadline);
        if (evidence.bars.length !== (beforeTs - start) / QAON7_M5) throw new Error("QAON7_EXIT_CONFIRMED_BAR_UNAVAILABLE");
        const modelPosition = { side: position.side > 0 ? "LONG" as const : "SHORT" as const, entryPrice: position.entryPrice, entryTs: referenceTs };
        for (const [index, bar] of evidence.bars.entries()) {
            const decision = qaon7ClosedM5Exit(modelPosition, bar, start + index * QAON7_M5, now);
            if (decision) return decision.reason === "STOP5" ? "hard_stop" : "qaon7_tp3";
        }
        const last = evidence.bars.at(-1);
        if (last) await store.save({ ...lifecycle, lastConfirmed5mTs: last.ts });
        if (now >= deadline) {
            if (!evidence.deadlineOpen) throw new Error("QAON7_DEADLINE_OPEN_UNAVAILABLE");
            qaon7DeadlineOpen(modelPosition, evidence.deadlineOpen, now);
            return "time";
        }
        return undefined;
    }

    private async protectPosition(state: Quality102CausalV1State): Promise<Quality102CausalV1TickResult | undefined> {
        const p = state.position;
        if (!p || !this.dependencies.config.residentStopRequired) return;
        const g = this.dependencies.residentStopGateway;
        if (!g) return this.manualReview(state, "Q102_RESIDENT_STOP_GATEWAY_UNAVAILABLE");
        try {
            const baseStop = p.side > 0 ? p.entryPrice * (1 - p.hardStop!) : p.entryPrice * (1 + p.hardStop!);
            const effectiveStop = moreProtectiveStop(p.side > 0 ? "LONG" : "SHORT", baseStop, p.profitFloorStopPrice);
            p.residentStop = await ensureResidentStop(g, { strategy: "Q102", symbol: p.symbol, side: p.side, entryTs: p.entryTs, entryPrice: p.entryPrice, quantity: p.quantity, stopFraction: p.hardStop!, stopPriceOverride: effectiveStop }, p.residentStop, this.now(), async plan=>{ p.stopLedger=appendStopIntent(p.stopLedger,plan,p.quantity,(p.acceptedEntryGross ?? quality102GrossForFamily(p.family,p.side)));await this.dependencies.stateStore.save(state); });
            await this.dependencies.stateStore.save(state);
        } catch (error) { if(p.residentStop)p.residentStop={...p.residentStop,protected:false,readBackStatus:"UNVERIFIED"}; return this.manualReview(state, `Q102_RESIDENT_STOP_UNVERIFIED:${error instanceof Error ? error.message : String(error)}`); }
    }

    private async applyFilledEntry(state: Quality102CausalV1State, pending: Quality102CausalV1PendingOrder, result: DirectTradeResult, settled = true): Promise<Quality102CausalV1TickResult> {
        const positions = await this.dependencies.executor.getPositions();
        const q102Positions = positions.filter((position) => position.symbol.toUpperCase() === pending.symbol.toUpperCase() && nonZero(position));
        const actual = q102Positions.length === 1 ? q102Positions[0] : undefined;
        const qaon7 = pending.variant === QAON7_POLICY.route;
        const prior = qaon7 ? state.position : undefined;
        const unmatchedQty = actual ? Math.abs(Math.abs(actual.quantity) - result.executedQuantity) : Infinity;
        if (!actual || actualSide(actual) !== (pending.side === "BUY" ? 1 : -1)
            || (!prior && unmatchedQty > Math.max(1e-8, result.executedQuantity * (qaon7 ? 1e-9 : 0.02)))) {
            return this.manualReview(state, "Q102_ENTRY_FILL_POSITION_MISMATCH", pending.idempotencyKey);
        }
        const entryPrice = positive(actual.entryPrice || result.averagePrice, "Q102 entry price");
        const hardStop = positive(pending.hardStop, "Q102 hard stop");
        const entryTs = positive(prior?.entryTs || actual.updatedAt || (qaon7 ? result.updatedAt || this.now() : pending.referenceTs), "Q102 entry timestamp");
        if (prior?.stopLedger) {
            const priorLedger = { ...prior.stopLedger, originalQuantity: result.executedQuantity };
            if (result.executedQuantity < prior.stopLedger.originalQuantity - EPSILON) {
                return this.manualReview(state, "QAON7_ENTRY_EXECUTED_QUANTITY_REGRESSED", pending.idempotencyKey);
            }
            try {
                await reconcileStopLedger(priorLedger, Math.abs(actual.quantity), id => this.dependencies.executor.reconcileOrder(actual.symbol, id));
            } catch {
                return this.manualReview(state, "QAON7_PARTIAL_ENTRY_AND_STOP_NOT_RECONCILED", pending.idempotencyKey);
            }
            prior.stopLedger = priorLedger;
        } else if (prior && unmatchedQty > EPSILON) {
            return this.manualReview(state, "QAON7_PARTIAL_ENTRY_QUANTITY_NOT_RECONCILED", pending.idempotencyKey);
        }
        state.position = {
            ...prior,
            symbol: pending.symbol,
            side: pending.side === "BUY" ? 1 : -1,
            quantity: Math.abs(actual.quantity),
            entryPrice,
            entryTs,
            hardStop,
            bestPrice: entryPrice,
            trailActive: false,
            profitFloorArmed: false,
            profitFloorBestGainPct: 0,
            profitFloorStage: 0,
            initialAdverseBestGainPct: 0,
            h1LossConsecutive: 0,
            acceptedEntryGross: pending.targetGross,
            family: pending.family,
            variant: pending.variant,
            layer: pending.layer,
            exitPolicy: pending.exitPolicy,
            maxHoldHours: pending.maxHoldHours,
        };
        if (settled) state.lastCompletedIdempotencyKey = pending.idempotencyKey;
        state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, pending.referenceTs);
        state.pending = settled ? undefined : { ...pending, phase: "submitted", updatedAt: this.now() };
        state.lastReconciledAt = this.now();
        await this.dependencies.stateStore.save(state);
        const protectionBlocked = await this.protectPosition(state);
        if (protectionBlocked) return protectionBlocked;
        if (qaon7) {
            const lifecycle = this.dependencies.qaon7Lifecycle;
            if (!lifecycle) return this.manualReview(state, "QAON7_ENTRY_LIFECYCLE_UNAVAILABLE", pending.idempotencyKey);
            await lifecycle.save({ clientOrderId: pending.clientOrderId, referenceTs: pending.referenceTs, filledAt: entryTs });
        }
        if (!settled) return { status: "held", message: "QAON7_PARTIAL_ENTRY_PROTECTED_SAME_ORDER_PENDING", idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
        return { status: "completed", message: "QUALITY102_CAUSAL_V1_ENTRY_FILLED", idempotencyKey: pending.idempotencyKey, ordersSent: 1 };
    }

    private async applyQaon7PartialExit(state: Quality102CausalV1State, pending: Quality102CausalV1PendingOrder, result: DirectTradeResult): Promise<Quality102CausalV1TickResult> {
        const position = state.position;
        if (!position?.stopLedger) return this.manualReview(state, "QAON7_PARTIAL_EXIT_STOP_LEDGER_REQUIRED", pending.idempotencyKey);
        const owned = q102ActualPositions(await this.dependencies.executor.getPositions(), position);
        if (owned.length > 1 || (owned[0] && actualSide(owned[0]) !== position.side) || result.reduceOnly !== true) {
            return this.manualReview(state, "QAON7_PARTIAL_EXIT_POSITION_MISMATCH", pending.idempotencyKey);
        }
        if (!owned.length) {
            if (result.status === "PARTIALLY_FILLED") return this.manualReview(state, "QAON7_REDUCE_ONLY_REMAINDER_UNRESOLVED", pending.idempotencyKey);
            return this.applyFilledExit(state, pending, result);
        }
        const remaining = Math.abs(owned[0].quantity);
        try {
            await reconcileStopLedger(position.stopLedger, remaining, id => this.dependencies.executor.reconcileOrder(position.symbol, id), pending, result);
        } catch {
            return this.manualReview(state, "QAON7_PARTIAL_EXIT_FILL_NOT_RECONCILED", pending.idempotencyKey);
        }
        position.quantity = remaining;
        const settled = result.status !== "PARTIALLY_FILLED";
        if (settled) {
            state.pending = undefined;
            state.lastCompletedIdempotencyKey = pending.idempotencyKey;
        }
        await this.dependencies.stateStore.save(state);
        const blocked = await this.protectPosition(state);
        return blocked ?? { status: "held", message: "QAON7_PARTIAL_EXIT_REMAINDER_PROTECTED", idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
    }

    private async applyFilledBaseReduction(state: Quality102CausalV1State, pending: Quality102CausalV1PendingOrder, result: DirectTradeResult): Promise<Quality102CausalV1TickResult> {
        const position = state.position;
        if (!position || !pending.reason?.startsWith("BASE_PRIORITY_MTM_REDUCTION:")) return this.manualReview(state, "Q102_BASE_REDUCTION_STATE_MISSING", pending.idempotencyKey);
        if (result.executedQuantity <= EPSILON || result.executedQuantity > position.quantity + EPSILON) return this.manualReview(state, "Q102_BASE_REDUCTION_FILL_QUANTITY_INVALID", pending.idempotencyKey);
        const positions = await this.dependencies.executor.getPositions();
        const actualRows = q102ActualPositions(positions, position);
        const expectedRemaining = position.quantity - result.executedQuantity;
        if (expectedRemaining > EPSILON) {
            if (actualRows.length !== 1 || !positionMatchesState(actualRows[0], { ...position, quantity: expectedRemaining })) return this.manualReview(state, "Q102_BASE_REDUCTION_RECONCILED_POSITION_MISMATCH", pending.idempotencyKey);
        } else if (actualRows.length !== 0) {
            return this.manualReview(state, "Q102_BASE_REDUCTION_RECONCILED_NOT_FLAT", pending.idempotencyKey);
        }
        const executionPrice = result.averagePrice > 0 ? result.averagePrice : pending.expectedPrice || 0;
        if (!(executionPrice > 0)) return this.manualReview(state, "Q102_BASE_REDUCTION_RECONCILED_PRICE_INVALID", pending.idempotencyKey);
        const markQuote: DirectMarketQuote = {
            symbol: position.symbol,
            bidPrice: executionPrice,
            askPrice: executionPrice,
            bidQuantity: result.executedQuantity,
            askQuantity: result.executedQuantity,
            midPrice: executionPrice,
            spreadBps: 0,
            updatedAt: pending.referenceTs,
        };
        const strict = strictCausalPosition({
            symbol: position.symbol,
            quantity: position.quantity,
            entryPrice: position.entryPrice,
            markPrice: executionPrice,
            unrealizedPnl: 0,
            pnlPct: 0,
            notionalUsd: position.quantity * executionPrice,
            positionSide: position.side > 0 ? "LONG" : "SHORT",
            leverage: 1,
            updatedAt: pending.referenceTs,
        }, position, markQuote);
        const reduction = markToMarketReducePosition({
            position: strict,
            reduceQuantity: result.executedQuantity,
            markPrice: executionPrice,
            markTs: pending.referenceTs,
            markSource: "LIVE_MARKET_QUOTE",
            markSourceEvidence: { source: "LIVE_MARKET_QUOTE", timestamp: pending.referenceTs, price: executionPrice, crossChecked: true },
        });
        const actual = actualRows[0];
        if(position.stopLedger){
            try{await reconcileStopLedger(position.stopLedger,expectedRemaining,id=>this.dependencies.executor.reconcileOrder(position.symbol,id),pending,result);await this.dependencies.stateStore.save(state);}
            catch(error){return this.manualReview(state,"Q102_REDUCTION_FILL_LEDGER:"+(error instanceof Error?error.message:String(error)));}
        }
        let nextStop = position.residentStop;
        if (position.residentStop) {
            const gateway = this.dependencies.residentStopGateway;
            if (!gateway) return this.manualReview(state, "Q102_BASE_REDUCTION_RESIDENT_STOP_GATEWAY_UNAVAILABLE");
            try {
                if (expectedRemaining > EPSILON && actual) {
                    const baseStop = position.side > 0 ? position.entryPrice * (1 - position.hardStop!) : position.entryPrice * (1 + position.hardStop!);
                    nextStop = await ensureResidentStop(gateway, { strategy: "Q102", symbol: position.symbol, side: position.side, entryTs: position.entryTs, entryPrice: position.entryPrice, quantity: Math.abs(actual.quantity), stopFraction: position.hardStop!, stopPriceOverride: moreProtectiveStop(position.side > 0 ? "LONG" : "SHORT", baseStop, position.profitFloorStopPrice) }, position.residentStop, this.now(), async plan=>{position.stopLedger=appendStopIntent(position.stopLedger,plan,position.quantity,position.acceptedEntryGross??quality102GrossForFamily(position.family,position.side));await this.dependencies.stateStore.save(state);});
                }
                else await retireResidentStop(gateway, position.residentStop);
            } catch (error) { return this.manualReview(state, `Q102_BASE_REDUCTION_STOP_RECONCILIATION:${error instanceof Error ? error.message : String(error)}`); }
        }
        state.position = expectedRemaining > EPSILON && actual ? { ...position, quantity: Math.abs(actual.quantity), residentStop: nextStop } : undefined;
        state.lastReduction = {
            idempotencyKey: pending.idempotencyKey,
            symbol: position.symbol,
            side: position.side,
            reducedQuantity: result.executedQuantity,
            markTs: reduction.markTs,
            markPrice: reduction.markPrice,
            realizedPnl: reduction.realizedPnl,
            transactionCost: reduction.transactionCost,
            fundingCost: reduction.fundingCost,
            accounting: reduction.accounting,
        };
        state.pending = undefined;
        state.lastCompletedIdempotencyKey = pending.idempotencyKey;
        state.lastReconciledAt = this.now();
        await this.dependencies.stateStore.save(state);
        const protectionBlocked = await this.protectPosition(state);
        if (protectionBlocked) return protectionBlocked;
        return { status: "completed", message: "QUALITY102_CAUSAL_V1_BASE_PRIORITY_MTM_REDUCTION_RECONCILED", idempotencyKey: pending.idempotencyKey, ordersSent: 1 };
    }

    private async applyFilledExit(state: Quality102CausalV1State, pending: Quality102CausalV1PendingOrder, result: DirectTradeResult): Promise<Quality102CausalV1TickResult> {
        const priorPosition = state.position;
        const positions = await this.dependencies.executor.getPositions();
        if (priorPosition && q102ActualPositions(positions, priorPosition).length) return this.manualReview(state, "Q102_EXIT_POSITION_REMAINS_AFTER_FILL", pending.idempotencyKey);
        if(priorPosition?.stopLedger){
            try{
                if(!(result as any).residentLedgerAggregated)await reconcileStopLedger(priorPosition.stopLedger,0,id=>this.dependencies.executor.reconcileOrder(priorPosition.symbol,id),pending,result);
                await this.dependencies.stateStore.save(state);
                await retireStopLedger(this.dependencies.residentStopGateway!,priorPosition.stopLedger,this.now());
            }catch(error){return this.manualReview(state,"Q102_STOP_EXIT_RECONCILIATION:"+(error instanceof Error?error.message:String(error)));}
        }else if (priorPosition?.residentStop) {
            if (!this.dependencies.residentStopGateway) return this.manualReview(state, "Q102_RESIDENT_STOP_RETIRE_GATEWAY_MISSING");
            try { await retireResidentStop(this.dependencies.residentStopGateway, priorPosition.residentStop); }
            catch (error) { return this.manualReview(state, `Q102_RESIDENT_STOP_RETIRE_FAILED:${error instanceof Error ? error.message : String(error)}`); }
        }
        state.position = undefined;
        state.lastCompletedIdempotencyKey = pending.idempotencyKey;
        state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, pending.referenceTs);
        state.pending = undefined;
        state.lastReconciledAt = this.now();
        await this.dependencies.stateStore.save(state);
        return { status: "completed", message: "QUALITY102_CAUSAL_V1_EXIT_FILLED", idempotencyKey: pending.idempotencyKey, exitReason: pending.reason as Quality102CausalV1TickResult["exitReason"], ordersSent: 1 };
    }

    private async releaseIssuedReservation(pending: Quality102CausalV1PendingOrder, lock: Quality102CausalV1LockHandle) {
        const id = pending.reservationId;
        if (!id || !lock.releaseReservation) throw new Error("Q102_PENDING_RESERVATION_RELEASE_UNAVAILABLE");
        const journal = this.dependencies.entryIssuance;
        if (!pending.reduceOnly && journal) {
            await journal.settle(pending, this.dependencies.config.runtimeCommitSha, this.now(),
                (reservationId, expected) => lock.releaseReservation!(reservationId, expected));
        } else {
            await lock.releaseReservation(id);
        }
    }

    private async reconcilePending(state: Quality102CausalV1State, lock: Quality102CausalV1LockHandle): Promise<Quality102CausalV1TickResult> {
        const pending = state.pending;
        if (!pending) return { status: "held", message: "QUALITY102_CAUSAL_V1_NO_PENDING_ORDER", ordersSent: 0 };
        if (pending.phase === "manual_review") return { status: "manual-review", message: pending.lastError || "QUALITY102_CAUSAL_V1_PENDING_MANUAL_REVIEW", idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
        this.validatePendingIdentity(state, pending);
        if (!pending.reduceOnly) {
            await this.dependencies.entryIssuance?.requireOrder(pending, this.dependencies.config.runtimeCommitSha);
        }
        const result = await this.dependencies.executor.reconcileOrder(pending.symbol, pending.clientOrderId);
        if (result.symbol.toUpperCase() !== pending.symbol.toUpperCase()
            || result.clientOrderId !== pending.clientOrderId
            || result.side !== pending.side
            || !Number.isFinite(result.executedQuantity)
            || result.executedQuantity < 0
            || result.executedQuantity > pending.quantity + EPSILON) {
            return this.manualReview(state, "Q102_RECONCILED_RESULT_IDENTITY_MISMATCH", pending.idempotencyKey);
        }
        if (result.status === "UNKNOWN" || result.executionUnknown) {
            const message = result.error || "Q102 pending order status is UNKNOWN; retry is forbidden.";
            return pending.phase === "submitted" && pending.reservationId
                ? this.recordUnknownSubmission(state, pending, message)
                : this.manualReview(state, message, pending.idempotencyKey);
        }
        if (pending.reservationId && result.reconciled !== true) {
            return this.manualReview(state, "Q102_PENDING_SIGNED_ORDER_RECONCILIATION_REQUIRED", pending.idempotencyKey);
        }
        if (terminalWithoutExposure(result)) {
            if (pending.reservationId && !lock.releaseReservation) {
                return this.manualReview(state, "Q102_PENDING_RESERVATION_RELEASE_UNAVAILABLE", pending.idempotencyKey);
            }
            if (pending.reservationId) await this.releaseIssuedReservation(pending, lock);
            state.pending = undefined;
            state.lastCompletedIdempotencyKey = pending.idempotencyKey;
            state.lastReconciledAt = this.now();
            await this.dependencies.stateStore.save(state);
            return { status: "held", message: `QUALITY102_CAUSAL_V1_${result.status}_NO_RETRY`, idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
        }
        const qaon7Partial = (pending.reduceOnly ? state.position?.variant : pending.variant) === QAON7_POLICY.route && qaon7VerifiedPartial(result);
        if (!orderFilled(result) && !qaon7Partial) return this.manualReview(state, `Q102 pending order is unresolved: ${result.status}`, pending.idempotencyKey);
        if (pending.reservationId && !lock.releaseReservation) {
            return this.manualReview(state, "Q102_PENDING_RESERVATION_RELEASE_UNAVAILABLE", pending.idempotencyKey);
        }
        const outcome = await (pending.reduceOnly
            ? pending.reason?.startsWith("BASE_PRIORITY_MTM_REDUCTION:")
                ? this.applyFilledBaseReduction(state, pending, result)
                : qaon7Partial ? this.applyQaon7PartialExit(state, pending, result) : this.applyFilledExit(state, pending, result)
            : this.applyFilledEntry(state, pending, result, !qaon7Partial || result.status !== "PARTIALLY_FILLED"));
        if (pending.reservationId && outcome.status === "completed" && !state.pending) {
            await this.releaseIssuedReservation(pending, lock);
        }
        return outcome;
    }

    private async validateLiveAccount(
        state: Quality102CausalV1State,
    ): Promise<{ account: DirectAccountSnapshot; positions: DirectPosition[]; openOrders: DirectOpenOrder[]; unmanagedOpenOrders: DirectOpenOrder[]; equity: number; actualQ102?: DirectPosition; verifiedOwnStopAt?: number }> {
        const [account, positions, openOrders] = await Promise.all([
            this.dependencies.executor.getAccountSnapshot(),
            this.dependencies.executor.getPositions(),
            this.dependencies.executor.getOpenOrders(),
        ]);
        const now = this.now();
        const maxAge = this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS;
        if (!positive(account.walletBalance, "account wallet balance")
            || !Number.isFinite(account.availableBalance)
            || account.availableBalance < 0
            || !String(account.asset || "").trim()
            || !Number.isFinite(account.updatedAt)
            || account.updatedAt <= 0
            || account.updatedAt > now
            || now - account.updatedAt > maxAge) throw new Error("Q102_ACCOUNT_SNAPSHOT_STALE_OR_INVALID");
        for (const position of positions) validatePositionSnapshot(position, now, maxAge);
        const actualQ102 = activePositionOrUndefined(state, positions);
        exposurePositions(positions, state.position);
        const ownedStop = state.position?.residentStop;
        let matchedOwnStop: DirectOpenOrder | undefined;
        const unclassified: DirectOpenOrder[] = [];
        for (const order of openOrders) {
            if (!String(order.symbol || "").trim() || !Number.isFinite(order.quantity) || order.quantity < 0 || !Number.isFinite(order.executedQuantity) || order.executedQuantity < 0) {
                throw new Error("Q102_OPEN_ORDER_SNAPSHOT_INVALID");
            }
            const pendingOwnsOrder = Boolean(state.pending
                && order.symbol.toUpperCase() === state.pending.symbol.toUpperCase()
                && order.clientOrderId === state.pending.clientOrderId);
            if (pendingOwnsOrder) throw new Error(`Q102_PENDING_OPEN_ORDER_REQUIRES_RECONCILIATION:${order.clientOrderId}`);
            // Q102 can hold symbols outside the base portfolio. Bind its STOP
            // to the durable owner and the current signed position and order.
            if (ownedStop?.clientOrderId && order.clientOrderId === ownedStop.clientOrderId) {
                const closingSide = actualQ102 && actualSide(actualQ102) > 0 ? "SELL" : "BUY";
                if (matchedOwnStop || !actualQ102 || !ownedStop.protected || ownedStop.readBackStatus !== "VERIFIED"
                    || !Number.isSafeInteger(ownedStop.orderId) || ownedStop.orderId <= 0
                    || String(order.orderId) !== String(ownedStop.orderId)
                    || order.symbol !== actualQ102.symbol || order.symbol !== ownedStop.symbol
                    || order.side !== closingSide || ownedStop.side !== closingSide
                    || order.type !== "STOP_MARKET" || order.reduceOnly !== true
                    || (order.status !== "NEW" && order.status !== "PARTIALLY_FILLED")
                    || !Number.isFinite(ownedStop.stopPrice) || ownedStop.stopPrice <= 0 || order.stopPrice !== ownedStop.stopPrice
                    || !Number.isFinite(ownedStop.quantity) || ownedStop.quantity <= 0
                    || Math.abs(order.quantity - order.executedQuantity - Math.abs(actualQ102.quantity)) > 1e-8
                    || Math.abs(ownedStop.quantity - Math.abs(actualQ102.quantity)) > 1e-8) {
                    throw new Error("Q102_OWNED_RESIDENT_STOP_MISMATCH");
                }
                matchedOwnStop = order;
                continue;
            }
            if (!isKnownBaseOrder(order)) unclassified.push(order);
        }
        // An unrelated order is never counted as ours or removed from the
        // account snapshot. Only the held / reduce-only path can isolate it.
        // Check the entire list before deciding: the signed STOP may be last.
        const exactCover = matchedOwnStop?.status === "NEW" && matchedOwnStop.executedQuantity === 0
            && !!actualQ102 && actualQ102.positionSide === "BOTH"
            && state.position?.quantity === Math.abs(actualQ102.quantity)
            && matchedOwnStop.quantity === state.position.quantity && ownedStop?.quantity === state.position.quantity;
        for (const order of unclassified) {
            if (!exactCover || !this.dependencies.config.residentStopRequired || !state.position
                || (state.pending && !state.pending.reduceOnly)
                || !/^[A-Z0-9]+USDT$/.test(order.symbol) || order.symbol === state.position.symbol.toUpperCase()
                || !/^[A-Za-z0-9._:/-]{1,64}$/.test(order.clientOrderId ?? "") || /^q102/i.test(order.clientOrderId)
                || !/^[1-9][0-9]*$/.test(String(order.orderId)) || !Number.isSafeInteger(Number(order.orderId))
                || (order.status !== "NEW" && order.status !== "PARTIALLY_FILLED")
                || (order.side !== "BUY" && order.side !== "SELL") || !order.type
                || openOrders.some(other => other !== order && (String(other.orderId) === String(order.orderId)
                    || other.clientOrderId === order.clientOrderId))
                || order.executedQuantity >= order.quantity || order.quantity <= 0
                || openOrders.some(other => other !== matchedOwnStop && other.symbol.toUpperCase() === state.position!.symbol.toUpperCase())) {
                throw new Error(`UNKNOWN_OPEN_ORDER_OWNERSHIP:${order.clientOrderId || order.symbol}`);
            }
        }
        const managed = new Set(managedProtectiveOrders(openOrders, positions));
        if (matchedOwnStop) managed.add(matchedOwnStop);
        const unmanagedOpenOrders = openOrders.filter((order) => !managed.has(order));
        return { account, positions, openOrders, unmanagedOpenOrders, equity: accountEquity(account, positions), actualQ102,
            verifiedOwnStopAt: exactCover && !unclassified.length && !unmanagedOpenOrders.length ? now : undefined };
    }

    private validatePendingIdentity(state: Quality102CausalV1State, pending: Quality102CausalV1PendingOrder): void {
        const now = this.now();
        if (!pending.idempotencyKey.trim() || !pending.clientOrderId.startsWith("q102v1-")) throw new Error("Q102_PENDING_IDENTITY_INVALID");
        if (!this.symbolSet.has(pending.symbol.toUpperCase())) throw new Error("Q102_PENDING_SYMBOL_OUTSIDE_UNIVERSE");
        if (!Number.isFinite(pending.referenceTs) || pending.referenceTs <= 0 || pending.referenceTs > now) throw new Error("Q102_PENDING_REFERENCE_INVALID");
        if (!Number.isFinite(pending.createdAt) || pending.createdAt <= 0 || pending.createdAt > now) throw new Error("Q102_PENDING_CREATED_AT_INVALID");
        if (!Number.isFinite(pending.updatedAt) || pending.updatedAt <= 0 || pending.updatedAt > now) throw new Error("Q102_PENDING_UPDATED_AT_INVALID");
        if (pending.reduceOnly) {
            if (!state.position || state.position.symbol.toUpperCase() !== pending.symbol.toUpperCase()) throw new Error("Q102_PENDING_EXIT_WITHOUT_STATE_POSITION");
            const expectedSide = state.position.side > 0 ? "SELL" : "BUY";
            if (pending.side !== expectedSide) throw new Error("Q102_PENDING_EXIT_SIDE_MISMATCH");
        } else if (state.position && !(pending.variant === QAON7_POLICY.route && pending.phase === "submitted"
            && state.position.variant === pending.variant && state.position.symbol === pending.symbol
            && state.position.side === (pending.side === "BUY" ? 1 : -1))) {
            throw new Error("Q102_PENDING_ENTRY_WHILE_POSITION_ACTIVE");
        }
    }

    private async validatePendingExecutionWindow(
        state: Quality102CausalV1State,
        pending: Quality102CausalV1PendingOrder,
        allowDynamicTrim = true,
    ): Promise<{ account: DirectAccountSnapshot; positions: DirectPosition[]; openOrders: DirectOpenOrder[]; unmanagedOpenOrders: DirectOpenOrder[]; equity: number; quote: DirectMarketQuote; expectedPrice: number }> {
        this.validatePendingIdentity(state, pending);
        const live = await this.validateLiveAccount(state);
        const now = this.now();
        const quote = await this.dependencies.executor.getMarketQuote(pending.symbol);
        if (!validQuote(quote, pending.symbol, now, this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS)) throw new Error("Q102_PENDING_QUOTE_STALE_OR_INVALID");
        const expectedPrice = pending.side === "BUY" ? quote.askPrice : quote.bidPrice;
        if (!Number.isFinite(expectedPrice) || expectedPrice <= 0) throw new Error("Q102_PENDING_EXECUTION_PRICE_INVALID");
        if (!pending.reduceOnly) {
            if (pending.variant === QAON7_POLICY.route && (state.position || now - pending.referenceTs > this.dependencies.config.maximumEntryDelayMs)) {
                throw new Error("QAON7_ENTRY_WINDOW_EXPIRED");
            }
            if (live.unmanagedOpenOrders.length > 0) throw new Error("Q102_BASE_OR_OTHER_OPEN_ORDER_CONFLICT");
            const journal = this.dependencies.entryIssuance;
            if (journal && await this.sharedRiskStatus()) throw new Error("Q102_PREORDER_SHARED_RISK_CHANGED");
            if (journal && (await journal.hasActive() || live.positions.some(position =>
                nonZero(position) && position.symbol.toUpperCase() === pending.symbol.toUpperCase())
                || !protectedPeerExposure(live.positions, live.openOrders))) {
                throw new Error("Q102_PREORDER_SLOT_SYMBOL_OR_PEER_PROTECTION_UNVERIFIED");
            }
            const targetGross = positive(pending.targetGross, "Q102 pending targetGross");
            const grossContext = await this.integratedGrossContext(now, live.account, pending.symbol, true);
            const planner = planStrictPortfolio({
                equity: live.equity,
                now,
                active: live.positions.filter(nonZero).map((position) => strictBasePosition(position, now)),
                ...grossContext,
                intents: [{
                    idempotencyKey: pending.idempotencyKey,
                    strategy: STRATEGY_ID,
                    symbol: pending.symbol,
                    side: pending.side === "BUY" ? "LONG" : "SHORT",
                    gross: targetGross,
                    notionalUsd: positive(pending.quantity * expectedPrice, "Q102 pending notional"),
                    signalTs: pending.referenceTs,
                }],
                maxDataAgeMs: this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS,
                quality102CausalV1Ready: true,
                preserveExistingPositions: !!journal,
            });
            if (journal && planner.reductions.length) throw new Error("Q102_PEER_REDUCTION_PROHIBITED");
            const fetReduction = planner.reductions.find((reduction) => reduction.strategy === "FET_RESIDUAL");
            if (planner.reductions.length && pending.variant === QAON7_POLICY.route) throw new Error("QAON7_PREFERRED_EXISTING_POSITION");
            if (!journal && fetReduction && await this.preemptFetForCoreEntry(pending.idempotencyKey)) {
                return this.validatePendingExecutionWindow(state, pending, allowDynamicTrim);
            }
            const accepted = planner.accepted.find((intent) => intent.strategy === STRATEGY_ID);
            const capacityShortfall = planner.status !== "planned"
                || !accepted
                || accepted.gross + EPSILON < targetGross;
            if (!journal && capacityShortfall && allowDynamicTrim && pending.variant !== QAON7_POLICY.route
                && await this.trimDynamicForCoreEntry(live.positions, live.equity, targetGross, pending.idempotencyKey)) {
                return this.validatePendingExecutionWindow(state, pending, false);
            }
            if (planner.status !== "planned" || !accepted || accepted.gross + EPSILON < targetGross) {
                throw new Error(`Q102_PENDING_CAPACITY_CHANGED:${planner.reason || planner.rejected.find((row) => row.intent.strategy === STRATEGY_ID)?.reason || "NO_ACCEPTED_INTENT"}`);
            }
            if (pending.quantity * expectedPrice / live.equity > accepted.gross + EPSILON) throw new Error("Q102_PENDING_NOTIONAL_OVER_CAPACITY");
        } else {
            const actual = live.actualQ102;
            if (!actual || !state.position) throw new Error("Q102_PENDING_EXIT_POSITION_MISSING");
            if (pending.quantity > Math.abs(actual.quantity) + EPSILON) throw new Error("Q102_PENDING_EXIT_QUANTITY_EXCEEDS_POSITION");
            const strict = strictCausalPosition(actual, state.position, quote);
            markToMarketReducePosition({
                position: strict,
                reduceQuantity: pending.quantity,
                markPrice: quote.midPrice,
                markTs: quote.updatedAt,
                markSource: "LIVE_MARKET_QUOTE",
                markSourceEvidence: {
                    source: "LIVE_MARKET_QUOTE",
                    timestamp: quote.updatedAt,
                    price: quote.midPrice,
                    crossChecked: true,
                },
            });
        }
        return { ...live, quote, expectedPrice };
    }

    private async updateTrailingState(state: Quality102CausalV1State, quote: DirectMarketQuote): Promise<void> {
        const position = state.position;
        if (!position) return;
        const bestPrice = position.side > 0
            ? Math.max(position.bestPrice || position.entryPrice, quote.midPrice)
            : Math.min(position.bestPrice || position.entryPrice, quote.midPrice);
        const trailActive = position.exitPolicy === "FIXED_HOLD_STOP"
            ? position.trailActive === true
            : position.trailActive === true
            || (position.side > 0 ? bestPrice / position.entryPrice - 1 : 1 - bestPrice / position.entryPrice) >= QUALITY102_HIGH_VOL_TRAIL_TRIGGER - 1e-15;
        const observedMfe = favorableGainPct(position.side > 0 ? "LONG" : "SHORT", position.entryPrice, bestPrice);
        const maxFavorablePct = Math.max(position.initialAdverseBestGainPct ?? 0, observedMfe);
        if (bestPrice !== position.bestPrice || trailActive !== position.trailActive || maxFavorablePct !== position.initialAdverseBestGainPct) {
            state.position = { ...position, bestPrice, trailActive, initialAdverseBestGainPct: maxFavorablePct };
            await this.dependencies.stateStore.save(state);
        }
    }

    private async updateAdoptedPolicyState(
        state: Quality102CausalV1State,
        history: Quality102CausalV1History,
        quote: DirectMarketQuote,
    ): Promise<Q102AdoptedExitReason | undefined> {
        const position = state.position;
        if (!position || this.dependencies.config.adoptedExitPoliciesEnabled !== true) return undefined;
        const candles = history.candlesBySymbol[position.symbol.toUpperCase()] || [];
        const transition = quality102AdoptedExitReasonForState(
            position,
            quote.midPrice,
            quote.updatedAt,
            candles,
            true,
        );
        const next = {
            ...position,
            initialAdverseBestGainPct: transition.maxFavorablePct,
            h1LossConsecutive: transition.h1LossConsecutive,
            ...(transition.h1LastConfirmedCloseTs === undefined ? {} : { h1LastConfirmedCloseTs: transition.h1LastConfirmedCloseTs }),
        };
        const changed = next.initialAdverseBestGainPct !== position.initialAdverseBestGainPct
            || next.h1LossConsecutive !== position.h1LossConsecutive
            || next.h1LastConfirmedCloseTs !== position.h1LastConfirmedCloseTs;
        if (changed) {
            state.position = next;
            await this.dependencies.stateStore.save(state);
        }
        return transition.reason;
    }

    private async executePending(state: Quality102CausalV1State, lock: Quality102CausalV1LockHandle): Promise<Quality102CausalV1TickResult> {
        const pending = state.pending;
        if (!pending) return { status: "held", message: "QUALITY102_CAUSAL_V1_NO_PENDING_ORDER", ordersSent: 0 };
        if (pending.phase !== "planned") return this.manualReview(state, "Q102_PENDING_PHASE_NOT_EXECUTABLE", pending.idempotencyKey);
        let reservation: { reservationId: string } | undefined;
        let releaseReservation = false;
        try {
            let executionWindow;
            try {
                executionWindow = await this.validatePendingExecutionWindow(state, pending);
            } catch (error) {
                const message = error instanceof Error ? error.message : String(error);
                if (this.dependencies.entryIssuance && !pending.reduceOnly
                    && /^(?:Q102_PREORDER_SHARED_RISK_CHANGED|Q102_PREORDER_SLOT_SYMBOL_OR_PEER_PROTECTION_UNVERIFIED|Q102_SHARED_SLOT_OR_SYMBOL_RESERVED|Q102_PENDING_CAPACITY_CHANGED(?::.*)?|Q102_PENDING_NOTIONAL_OVER_CAPACITY)$/.test(message)) {
                    state.pending = undefined;
                    await this.dependencies.stateStore.save(state);
                    return { status: "held", message, idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
                }
                if (pending.phase === "planned" && message === "QAON7_ENTRY_WINDOW_EXPIRED") {
                    state.pending = undefined;
                    await this.dependencies.stateStore.save(state);
                    return { status: "held", message, idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
                }
                if (pending.phase === "planned" && message === "Q102_PENDING_QUOTE_STALE_OR_INVALID") {
                    const idempotencyKey = pending.idempotencyKey;
                    state.pending = undefined;
                    this.recordFailure(state, "Q102_PENDING_QUOTE_STALE_OR_INVALID_RETRYABLE_NO_ORDER", idempotencyKey);
                    await this.dependencies.stateStore.save(state);
                    this.log.warn("Q102 pending quote became stale before submission; pending cleared for a safe later re-evaluation.", {
                        idempotencyKey,
                        ordersSent: 0,
                    });
                    return {
                        status: "blocked-local",
                        message: "Q102_PENDING_QUOTE_STALE_OR_INVALID_RETRYABLE_NO_ORDER",
                        idempotencyKey,
                        ordersSent: 0,
                    };
                }
                throw error;
            }
            const normalized = await this.dependencies.executor.normalizeMarketQuantity(
                pending.symbol,
                pending.quantity,
                executionWindow.expectedPrice,
                { allowBelowMinNotional: pending.reduceOnly },
            );
            if (!(normalized.quantity > 0) || !Number.isFinite(normalized.notional) || normalized.notional <= 0) {
                return this.manualReview(state, "Q102_PENDING_NORMALIZED_QUANTITY_INVALID", pending.idempotencyKey);
            }
            if (!pending.reduceOnly && normalized.notional / executionWindow.equity > (pending.targetGross || 0) + EPSILON) {
                return this.manualReview(state, "Q102_PENDING_NORMALIZED_NOTIONAL_OVER_TARGET", pending.idempotencyKey);
            }
            pending.quantity = normalized.quantity;
            pending.expectedPrice = executionWindow.expectedPrice;
            const journal = this.dependencies.entryIssuance;
            if (!pending.reduceOnly && journal && (!lock.reserve || !lock.document || !lock.releaseReservation)) {
                throw new Error("Q102_ENTRY_ISSUANCE_LOCK_UNAVAILABLE");
            }
            if (!pending.reduceOnly && lock.reserve) {
                const reserved = await lock.reserve({
                    strategyId: STRATEGY_ID,
                    symbol: pending.symbol,
                    side: pending.side === "BUY" ? "LONG" : "SHORT",
                    gross: pending.targetGross || 0,
                    notionalUsd: normalized.notional,
                });
                reservation = { reservationId: reserved.reservationId };
                pending.reservationId = reserved.reservationId;
                if (journal) await journal.begin(pending, await lock.document!(), this.dependencies.config.runtimeCommitSha, this.now());
            }
            if (!pending.reduceOnly && pending.variant === QAON7_POLICY.route
                && this.now() - pending.referenceTs > this.dependencies.config.maximumEntryDelayMs) {
                state.pending = undefined;
                await this.dependencies.stateStore.save(state);
                releaseReservation = true;
                return { status: "held", message: "QAON7_ENTRY_WINDOW_EXPIRED", ordersSent: 0 };
            }
            pending.phase = "submitted";
            pending.updatedAt = this.now();
            await this.dependencies.stateStore.save(state);
            if (!pending.reduceOnly && journal) {
                const proof = await journal.requireOrder(pending, this.dependencies.config.runtimeCommitSha);
                await lock.document!();
                await journal.assertSharedReservation(proof, this.now(), false);
                if (await this.sharedRiskStatus()) {
                    state.pending = undefined;
                    await this.dependencies.stateStore.save(state);
                    releaseReservation = true;
                    return { status: "held", message: "Q102_PREORDER_SHARED_RISK_CHANGED", idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
                }
            }
            const command: DirectTradeCommand = {
                requestId: pending.idempotencyKey,
                clientOrderId: pending.clientOrderId,
                symbol: pending.symbol,
                side: pending.side,
                quantity: normalized.quantity,
                positionSide: "BOTH",
                reduceOnly: pending.reduceOnly,
                expectedPrice: executionWindow.expectedPrice,
                maxSlippageBps: this.dependencies.config.maxSlippageBps,
                reason: `${pending.reason || STRATEGY_ID} family=${pending.family || state.position?.family || "UNKNOWN"} variant=${pending.variant || state.position?.variant || "UNKNOWN"} layer=${pending.layer || state.position?.layer || "UNKNOWN"}`,
                requireVenueMargin5xCross: !pending.reduceOnly,
            };
            let result: DirectTradeResult;
            try {
                result = await this.dependencies.executor.executeMarket(command);
            } catch (error) {
                if (!pending.reduceOnly && error instanceof FreshMarginGuardPreOrderRejection) {
                    state.pending = undefined;
                    state.lastCompletedIdempotencyKey = pending.idempotencyKey;
                    await this.dependencies.stateStore.save(state);
                    releaseReservation = true;
                    return { status: "held", message: "Q102_PREORDER_MARGIN_GUARD_BLOCKED", idempotencyKey: pending.idempotencyKey, ordersSent: 0 };
                }
                const message = error instanceof Error ? error.message : String(error);
                return pending.reservationId
                    ? this.recordUnknownSubmission(state, pending, message)
                    : this.manualReview(state, message, pending.idempotencyKey);
            }
            if (result.symbol.toUpperCase() !== pending.symbol.toUpperCase()
                || result.clientOrderId !== pending.clientOrderId
                || result.side !== pending.side
                || !Number.isFinite(result.executedQuantity)
                || result.executedQuantity < 0
                || result.executedQuantity > normalized.quantity + EPSILON) {
                return this.manualReview(state, "Q102_EXECUTION_RESULT_IDENTITY_MISMATCH", pending.idempotencyKey);
            }
            if (result.status === "UNKNOWN" || result.executionUnknown) {
                const message = result.error || "Q102 execution status UNKNOWN; blind retry forbidden.";
                return pending.reservationId
                    ? this.recordUnknownSubmission(state, pending, message)
                    : this.manualReview(state, message, pending.idempotencyKey);
            }
            if (terminalWithoutExposure(result)) {
                state.pending = undefined;
                state.lastCompletedIdempotencyKey = pending.idempotencyKey;
                await this.dependencies.stateStore.save(state);
                releaseReservation = true;
                return { status: "held", message: `QUALITY102_CAUSAL_V1_${result.status}_NO_RETRY`, idempotencyKey: pending.idempotencyKey, ordersSent: 1 };
            }
            if (!orderFilled(result) && result.executedQuantity > EPSILON
                && (pending.reduceOnly ? state.position?.variant : pending.variant) === QAON7_POLICY.route) {
                // A signed read by the original ID distinguishes terminal partial exposure
                // from a still-open order. The reservation stays until that lifecycle is resolved.
                const outcome = await this.reconcilePending(state, lock);
                return { ...outcome, ordersSent: 1 };
            }
            if (!orderFilled(result)) return this.manualReview(state, `Q102 execution unresolved: ${result.status}`, pending.idempotencyKey);
            const outcome = pending.reduceOnly
                ? await this.applyFilledExit(state, pending, result)
                : await this.applyFilledEntry(state, pending, result);
            releaseReservation = outcome.status === "completed";
            return outcome;
        } finally {
            if (reservation && releaseReservation && lock.releaseReservation) {
                await this.releaseIssuedReservation(pending, lock);
            }
        }
    }

    private async planExit(
        state: Quality102CausalV1State,
        actual: DirectPosition,
        quote: DirectMarketQuote,
        reason: Quality102CausalV1TickResult["exitReason"],
    ): Promise<Quality102CausalV1TickResult> {
        const position = state.position;
        if (!position || !reason) return { status: "held", message: "QUALITY102_CAUSAL_V1_POSITION_HELD", ordersSent: 0 };
        const strict = strictCausalPosition(actual, position, quote);
        // A protective reduction is allowed even when an earlier mark or a
        // profitable position would temporarily appear above an entry-cap
        // check. Validate the live mark and MTM accounting directly; never
        // reject a risk exit merely because exposure is already over a cap.
        try {
            markToMarketReducePosition({
                position: strict,
                reduceQuantity: Math.abs(actual.quantity),
                markPrice: quote.midPrice,
                markTs: quote.updatedAt,
                markSource: "LIVE_MARKET_QUOTE",
                markSourceEvidence: {
                    source: "LIVE_MARKET_QUOTE",
                    timestamp: quote.updatedAt,
                    price: quote.midPrice,
                    crossChecked: true,
                },
            });
        } catch (error) {
            return { status: "blocked-local", message: `Q102 exit mark validation blocked: ${error instanceof Error ? error.message : String(error)}`, ordersSent: 0 };
        }
        const closeSide = position.side > 0 ? "SELL" : "BUY";
        const expectedPrice = closeSide === "SELL" ? quote.bidPrice : quote.askPrice;
        const idempotencyKey = createHash("sha256")
            .update([STRATEGY_ID, "EXIT", position.symbol, position.entryTs, reason, quote.updatedAt].join("|"))
            .digest("hex");
        if (state.lastCompletedIdempotencyKey === idempotencyKey) return { status: "no-change", message: "Q102 exit already completed.", idempotencyKey, ordersSent: 0 };
        const pending: Quality102CausalV1PendingOrder = {
            idempotencyKey,
            clientOrderId: clientOrderId(idempotencyKey, true),
            phase: "planned",
            symbol: position.symbol,
            side: closeSide,
            quantity: Math.abs(actual.quantity),
            reduceOnly: true,
            referenceTs: quote.updatedAt,
            createdAt: this.now(),
            updatedAt: this.now(),
            expectedPrice,
            targetGross: QUALITY102_CAUSAL_V1.maximumGross,
            hardStop: position.hardStop,
            reason,
        };
        state.pending = pending;
        await this.dependencies.stateStore.save(state);
        return { status: "planned", message: `Q102 exit planned: ${reason}`, idempotencyKey, exitReason: reason, ordersSent: 0 };
    }

    private async planEntry(
        state: Quality102CausalV1State,
        signal: Quality102CausalV1Signal,
        account: DirectAccountSnapshot,
        positions: DirectPosition[],
        quote: DirectMarketQuote,
        allowDynamicTrim = true,
        allowHypeZecPreemption = true,
        lock?: Quality102CausalV1LockHandle,
    ): Promise<Quality102CausalV1TickResult> {
        const additiveOnly = !!this.dependencies.entryIssuance;
        if (signal.side === 0 || !signal.symbol || signal.requestedGross <= 0) {
            state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, signal.referenceTs);
            await this.dependencies.stateStore.save(state);
            return { status: "no-change", message: signal.reason, signal, ordersSent: 0 };
        }
        const symbol = signal.symbol.toUpperCase();
        if (!this.symbolSet.has(symbol)) return { status: "blocked-local", message: "Q102 signal symbol is outside configured causal universe.", signal, ordersSent: 0 };
        if (positions.some((position) => nonZero(position) && position.symbol.toUpperCase() === symbol)) {
            return this.manualReview(state, "Q102 exchange position exists without matching Q102 state; entry blocked.", undefined);
        }
        if (activePositionOrUndefined(state, positions)) return { status: "held", message: "QUALITY102_CAUSAL_V4_POSITION_HELD", signal, ordersSent: 0 };
        const localNow = this.now();
        if (!validQuote(quote, symbol, localNow, this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS)) return { status: "blocked-local", message: "Q102 entry quote is stale or invalid.", signal, ordersSent: 0 };
        if (!Number.isFinite(signal.referenceTs) || signal.referenceTs <= 0 || signal.referenceTs > localNow || localNow - signal.referenceTs > this.dependencies.config.maximumEntryDelayMs) {
            return { status: "blocked-local", message: "Q102 signal is outside the executable entry window.", signal, ordersSent: 0 };
        }
        if (signal.referenceTs > quote.updatedAt) return { status: "blocked-local", message: "Q102 quote precedes signal reference.", signal, ordersSent: 0 };
        const equity = accountEquity(account, positions);
        const availableNotional = Math.max(0, Math.min(account.availableBalance * 5, equity * QUALITY102_CAUSAL_V1.maximumGross));
        const requestedNotional = Math.min(signal.requestedGross * equity, availableNotional);
        if (!(requestedNotional >= this.dependencies.config.minimumOrderNotionalUsd)) {
            state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, signal.referenceTs);
            await this.dependencies.stateStore.save(state);
            return { status: "held", message: "Q102 executable notional is below minimum.", signal, ordersSent: 0 };
        }
        const entrySide = signal.side > 0 ? "LONG" : "SHORT";
        const targetGross = Math.min(signal.requestedGross, QUALITY102_CAUSAL_V1.maximumGross);
        if (!additiveOnly && signal.variant !== QAON7_POLICY.route && lock && this.dependencies.config.v12DynamicAdapter) {
            const residualPreemption = await releaseIdleResidualLongForFormalEntry({
                executor: this.dependencies.executor,
                adapter: this.dependencies.config.v12DynamicAdapter,
                lock: lock as unknown as AccountLockHandle,
                positions,
                causeIdempotencyKey: `${STRATEGY_ID}|${signal.referenceTs}|${symbol}|${signal.side}|ENTRY`,
                expectedRuntimeSha: String(this.dependencies.config.runtimeCommitSha || process.env.DISDEX_RUNTIME_SHA || ""),
                statePath: process.env.DISDEX_IDLE_RESIDUAL_LONG_STATE_PATH,
                enabled: /^(1|true|yes|on)$/i.test(String(process.env.DISDEX_IDLE_RESIDUAL_LONG_ENABLED || "")),
                maxSlippageBps: this.dependencies.config.maxSlippageBps,
                now: this.now,
            });
            if (residualPreemption.status === "blocked") {
                state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, signal.referenceTs);
                await this.dependencies.stateStore.save(state);
                return { status: "held", message: residualPreemption.message, signal, ordersSent: 0 };
            }
            if (residualPreemption.status === "reduced") {
                const [freshAccount, freshPositions] = await Promise.all([
                    this.dependencies.executor.getAccountSnapshot(),
                    this.dependencies.executor.getPositions(),
                ]);
                const freshQuote = await this.dependencies.executor.getMarketQuote(symbol);
                return this.planEntry(state, signal, freshAccount, freshPositions, freshQuote, allowDynamicTrim, allowHypeZecPreemption, lock);
            }
        }
        const grossContext = await this.integratedGrossContext(localNow, account, symbol);
        const portfolioAt = additiveOnly ? localNow : quote.updatedAt;
        const planner: StrictPortfolioPlan = planStrictPortfolio({
            equity,
            now: portfolioAt,
            active: positions.filter(nonZero).map((position) => strictBasePosition(position, portfolioAt)),
            ...grossContext,
            intents: [{
                idempotencyKey: `${STRATEGY_ID}|${signal.referenceTs}|${symbol}|${signal.side}`,
                strategy: STRATEGY_ID,
                symbol,
                side: entrySide,
                gross: targetGross,
                notionalUsd: requestedNotional,
                signalTs: signal.referenceTs,
            }],
            maxDataAgeMs: this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS,
            quality102CausalV1Ready: true,
            preserveExistingPositions: additiveOnly,
        });
        if (additiveOnly && planner.reductions.length) {
            return { status: "held", message: "Q102_PEER_REDUCTION_PROHIBITED", signal, ordersSent: 0 };
        }
        const fetReduction = planner.reductions.find((reduction) => reduction.strategy === "FET_RESIDUAL");
        if (signal.variant === QAON7_POLICY.route && planner.reductions.length) {
            return { status: "held", message: "QAON7_PREFERRED_EXISTING_POSITION", signal, ordersSent: 0 };
        }
        if (!additiveOnly && fetReduction && await this.preemptFetForCoreEntry(`${STRATEGY_ID}|${signal.referenceTs}|${symbol}|${signal.side}|ENTRY`)) {
            const [freshAccount, freshPositions] = await Promise.all([
                this.dependencies.executor.getAccountSnapshot(),
                this.dependencies.executor.getPositions(),
            ]);
            const freshQuote = await this.dependencies.executor.getMarketQuote(symbol);
            return this.planEntry(state, signal, freshAccount, freshPositions, freshQuote, allowDynamicTrim, allowHypeZecPreemption, lock);
        }
        let accepted = planner.accepted.find((intent) => intent.strategy === STRATEGY_ID);
        const capacityShortfall = planner.status !== "planned"
            || !accepted
            || accepted.gross + EPSILON < targetGross;
        if (!additiveOnly && capacityShortfall && allowDynamicTrim
            && await this.trimDynamicForCoreEntry(
                positions,
                equity,
                targetGross,
                `${STRATEGY_ID}|${signal.referenceTs}|${symbol}|${signal.side}|ENTRY`,
            )) {
            const [freshAccount, freshPositions] = await Promise.all([
                this.dependencies.executor.getAccountSnapshot(),
                this.dependencies.executor.getPositions(),
            ]);
            const freshQuote = await this.dependencies.executor.getMarketQuote(symbol);
            return this.planEntry(state, signal, freshAccount, freshPositions, freshQuote, false, allowHypeZecPreemption, lock);
        }
        const plannerReason = planner.reason || planner.rejected.find((row) => row.intent.strategy === STRATEGY_ID)?.reason;
        const explicitSharedCapacityBlock = !accepted && isSharedCapacityBlock(plannerReason);
        const sidecarCausesCapacity = !additiveOnly && lock && allowHypeZecPreemption && explicitSharedCapacityBlock
            ? isHypeZecSoleSharedCapacityCause({
                positions,
                equityUsd: equity,
                pendingCryptoGross: grossContext.pendingExposure.cryptoGross,
                pendingTotalGross: grossContext.pendingExposure.cryptoGross + grossContext.pendingExposure.stockGross,
                candidateGross: targetGross,
                candidateSymbol: symbol,
                candidateStrategy: STRATEGY_ID,
                cryptoEntryCap: this.dependencies.config.cryptoGrossCap,
                totalEntryCap: this.dependencies.config.totalGrossCap,
            })
            : false;
        if (capacityShortfall && sidecarCausesCapacity && lock) {
            const reduced = await this.preemptHypeZecForCoreEntry(
                lock,
                signal,
                positions,
                equity,
                targetGross,
                grossContext.pendingExposure.cryptoGross,
                grossContext.pendingExposure.cryptoGross + grossContext.pendingExposure.stockGross,
            );
            if (reduced?.status === "reduced") {
                const [freshAccount, freshPositions] = await Promise.all([
                    this.dependencies.executor.getAccountSnapshot(),
                    this.dependencies.executor.getPositions(),
                ]);
                const freshQuote = await this.dependencies.executor.getMarketQuote(symbol);
                return this.planEntry(state, signal, freshAccount, freshPositions, freshQuote, false, false, lock);
            }
        }
        if (planner.status !== "planned" || !accepted || (additiveOnly && accepted.gross + EPSILON < targetGross)) {
            state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, signal.referenceTs);
            await this.dependencies.stateStore.save(state);
            return { status: "held", message: `Q102 entry planner blocked: ${planner.reason || planner.rejected.find((row) => row.intent.strategy === STRATEGY_ID)?.reason || "NO_ACCEPTED_INTENT"}`, signal, ordersSent: 0 };
        }
        const expectedPrice = signal.side > 0 ? quote.askPrice : quote.bidPrice;
        const requestedQuantity = accepted.notionalUsd / expectedPrice;
        const normalized = await this.dependencies.executor.normalizeMarketQuantity(symbol, requestedQuantity, expectedPrice);
        if (!(normalized.quantity > 0) || normalized.notional < this.dependencies.config.minimumOrderNotionalUsd) {
            state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, signal.referenceTs);
            await this.dependencies.stateStore.save(state);
            return { status: "held", message: "Q102 normalized quantity is below executable minimum.", signal, ordersSent: 0 };
        }
        const idempotencyKey = q102Idempotency(signal, accepted.gross);
        if (state.lastCompletedIdempotencyKey === idempotencyKey || state.lastProcessedReferenceTs === signal.referenceTs) {
            return { status: "no-change", message: "Q102 signal already processed.", signal, idempotencyKey, ordersSent: 0 };
        }
        const pending: Quality102CausalV1PendingOrder = {
            idempotencyKey,
            clientOrderId: clientOrderId(idempotencyKey, false),
            phase: "planned",
            symbol,
            side: signal.side > 0 ? "BUY" : "SELL",
            quantity: normalized.quantity,
            reduceOnly: false,
            referenceTs: signal.referenceTs,
            createdAt: this.now(),
            updatedAt: this.now(),
            expectedPrice,
            targetGross: accepted.gross,
            hardStop: signal.hardStop,
            family: signal.family,
            variant: signal.variant,
            layer: signal.layer,
            exitPolicy: signal.exitPolicy,
            maxHoldHours: signal.maxHoldHours,
            reason: `${signal.reason}:${signal.family || "UNKNOWN"}`,
        };
        if (!pending.hardStop) return this.manualReview(state, "Q102 signal has no recovered hard-stop metadata; entry blocked.", idempotencyKey);
        state.pending = pending;
        await this.dependencies.stateStore.save(state);
        return { status: "planned", message: "QUALITY102_CAUSAL_V1_ENTRY_PLANNED", signal, idempotencyKey, ordersSent: 0 };
    }

    async tick(): Promise<Quality102CausalV1TickResult> {
        if (!this.dependencies.config.enabled) return { status: "disabled", message: "QUALITY102_CAUSAL_V1 is disabled.", ordersSent: 0 };
        this.ensureLiveGate();
        const beforeLockState = await this.dependencies.stateStore.load();
        if (this.dependencies.config.mode === "LIVE"
            && !this.dependencies.riskReader
            && !beforeLockState.pending
            && !beforeLockState.position) {
            const sharedPath = String(this.dependencies.config.sharedDailyRiskPath || "").trim();
            if (sharedPath) {
                try {
                    await readSharedCryptoDailyRiskWithRolloverRetry(sharedPath, {
                        now: this.now,
                        rolloverGraceMs: 60_000,
                        pollMs: 2_000,
                        maxAttempts: 31,
                    });
                } catch {
                    // Preserve the normal in-lock fail-closed risk decision.
                }
            }
        }
        let preloadedHistory: Quality102CausalV1History | undefined;
        let qaon7Observation: Qaon7HistoryObservation | void = undefined;
        const preloadEligible = beforeLockState.strategyId === STRATEGY_ID
            && beforeLockState.mode === this.dependencies.config.mode
            && (this.dependencies.config.mode !== "LIVE" || beforeLockState.runtimeCommitSha.toLowerCase() === this.dependencies.config.runtimeCommitSha.toLowerCase())
            && !beforeLockState.pending
            && !beforeLockState.position;
        if (preloadEligible) {
            try {
                preloadedHistory = await this.dependencies.marketData.load();
                if (this.dependencies.decisionObserver) {
                    try {
                        await this.dependencies.decisionObserver({ history: preloadedHistory, decisionTs: this.now() });
                    } catch (observerError) {
                        this.log.warn("Q102 decision observability write failed; trading logic continues unchanged.", {
                            message: observerError instanceof Error ? observerError.message : String(observerError),
                        });
                    }
                }
                if (this.dependencies.qaon7Observer) {
                    try {
                        qaon7Observation = await this.dependencies.qaon7Observer({
                            history: preloadedHistory,
                            decisionTs: this.now(),
                        });
                    } catch (observerError) {
                        this.log.warn("Q102 QAON7 observation write failed; trading logic remains unchanged.", {
                            message: observerError instanceof Error ? observerError.message : String(observerError),
                        });
                    }
                }
            } catch (error) {
                const message = isAsterDepositRequirementError(error)
                    ? "ASTER_FUTURES_V3_DEPOSIT_REQUIREMENT_5050_FAIL_CLOSED"
                    : this.recordFailure(beforeLockState, error);
                if (message === "ASTER_FUTURES_V3_DEPOSIT_REQUIREMENT_5050_FAIL_CLOSED") this.recordFailure(beforeLockState, message);
                await this.dependencies.stateStore.save(beforeLockState).catch(() => undefined);
                this.log.error("Q102 causal v1 market data blocked before account lock", { message });
                return { status: "blocked-local", message, ordersSent: 0 };
            }
        }
        const ownerId = `${STRATEGY_ID}:${process.pid}:${randomUUID()}`;
        const lock = await this.dependencies.lock.acquire(ownerId, this.dependencies.config.accountScope || "ASTER_FUTURES");
        if (!lock) return { status: "locked", message: "Q102 shared account lock is busy or requires review.", ordersSent: 0 };
        try {
            const state = await this.dependencies.stateStore.load();
            if (state.strategyId !== STRATEGY_ID || state.mode !== this.dependencies.config.mode) {
                return this.manualReview(state, "Q102 runtime state identity/mode mismatch.");
            }
            if (this.dependencies.config.mode === "LIVE" && state.runtimeCommitSha.toLowerCase() !== this.dependencies.config.runtimeCommitSha.toLowerCase()) {
                return this.manualReview(state, "Q102 runtime state SHA mismatch.");
            }
            const incompleteQaon7Entry = state.pending?.variant === QAON7_POLICY.route && !state.pending.reduceOnly;
            if (state.position && !incompleteQaon7Entry && this.dependencies.config.residentStopRequired && this.dependencies.residentStopGateway) {
                const stopResult = await this.reconcileStopFill(state);
                if (stopResult) return stopResult;
            }
            if (state.pending?.phase === "planned" && !state.pending.reduceOnly && !state.pending.reservationId
                && this.dependencies.entryIssuance && !await this.dependencies.entryIssuance.hasActive()) {
                state.pending = undefined;
                await this.dependencies.stateStore.save(state);
                return { status: "held", message: "Q102_UNISSUED_ENTRY_REEVALUATION_REQUIRED", ordersSent: 0 };
            }
            if (state.pending) return state.pending.phase === "planned" || state.pending.phase === "submitted" || state.pending.phase === "manual_review"
                ? await this.reconcilePending(state, lock)
                : this.manualReview(state, "Q102 pending phase is invalid.", state.pending.idempotencyKey);

            // The H1 signal feed is required to open exposure, but a failed
            // feed must not suppress a live position's resident STOP, quote-
            // driven hard stop, trailing exit or shared-risk reduction.
            let history: Quality102CausalV1History | undefined;
            try {
                if (state.position?.variant !== QAON7_POLICY.route) history = preloadedHistory ?? await this.dependencies.marketData.load();
            } catch (error) {
                if (!state.position) throw error;
                this.log.warn("Q102 existing-position H1 history unavailable; entry remains prohibited while quote-based risk exits continue.", {
                    reason: error instanceof Error ? error.message : String(error),
                    newOrdersAllowed: false,
                });
            }
            if (this.dependencies.config.mode === "SHADOW") {
                if (!history) return { status: "blocked-local", message: "Q102_SHADOW_HISTORY_UNAVAILABLE", ordersSent: 0 };
                const signal = this.buildSignal(history, this.now(), false, false);
                state.lastProcessedReferenceTs = Math.max(state.lastProcessedReferenceTs || 0, signal.referenceTs);
                await this.dependencies.stateStore.save(state);
                return { status: "shadow", message: signal.reason, signal, ordersSent: 0 };
            }

            const sharedRisk = await this.sharedRiskStatus();
            const live = await this.validateLiveAccount(state);
            if (!sharedRisk && this.initialDaemonReconciliationRequired(state)) {
                const completedAt = this.now();
                state.initialDaemonReconciliation = {
                    runtimeCommitSha: this.dependencies.config.runtimeCommitSha,
                    completedAt,
                };
                // The strict portfolio planner treats `updatedAt` as the
                // freshness boundary for the shared Q102 state document.  A
                // successful first daemon reconciliation must therefore
                // refresh it before V52 (or another base runner) consumes the
                // document; otherwise a healthy state can be rejected as
                // stale immediately after deployment.
                state.updatedAt = completedAt;
                state.lastReconciledAt = completedAt;
                await this.dependencies.stateStore.save(state);
                this.log.info("Q102 initial daemon history/account reconciliation passed; new orders remain held until the next tick.", {
                    runtimeCommitSha: this.dependencies.config.runtimeCommitSha,
                    historyLoaded: Boolean(history),
                    openPositionsReconciled: true,
                    openOrdersReconciled: true,
                });
                return { status: "held", message: "QUALITY102_CAUSAL_V1_INITIAL_DAEMON_RECONCILIATION_PASS_NEW_ORDERS_HELD", ordersSent: 0 };
            }
            const actual = live.actualQ102;
            if (state.position && !actual) return this.manualReview(state, "Q102 state expects a position but exchange returned none.");
            if (!state.position && actual) return this.manualReview(state, "Q102 exchange position is unmanaged.");
            if (!sharedRisk && !state.position && !actual) {
                // A healthy flat Q102 can go many ticks without a new signal.
                // Keep its peer-owned state fresh ONLY after validateLiveAccount
                // has verified the venue snapshots and shared-risk reads pass.
                refreshQ102FlatStateAfterVerifiedReconciliation(state, this.now());
                await this.dependencies.stateStore.save(state);
            }
            if (state.position) {
                const profitFloorReason = await this.updateProfitFloorState(state);
                if (profitFloorReason === "manual_review") return { status: "manual-review", message: "Q102_PROFIT_FLOOR_MANUAL_REVIEW", ordersSent: 0 };
                const protectionBlocked = await this.protectPosition(state);
                if (protectionBlocked) return protectionBlocked;
                if (!state.position.hardStop || !state.position.bestPrice || state.position.trailActive === undefined) return this.manualReview(state, "Q102 active state lacks recovered exit metadata.");
                const quote = await this.dependencies.executor.getMarketQuote(state.position.symbol);
                if (!validQuote(quote, state.position.symbol, this.now(), this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS)) return { status: "blocked-local", message: "Q102 active mark quote is stale or invalid.", ordersSent: 0 };
                if (state.position.variant !== QAON7_POLICY.route) await this.updateTrailingState(state, quote);
                // Never synthesize a missing H1 confirmation. Native quote-
                // based exits and existing venue STOP stay authoritative.
                const adoptedReason = history
                    ? await this.updateAdoptedPolicyState(state, history, quote)
                    : undefined;
                let reason: Quality102CausalV1TickResult["exitReason"] = sharedRisk?.flattenExisting
                    ? "shared_risk_flatten"
                    : profitFloorReason || quality102ExitReasonForState(state.position, quote.midPrice, quote.updatedAt) || adoptedReason;
                if (!reason && state.position.variant === QAON7_POLICY.route) {
                    try {
                        reason = await this.qaon7ExitReason(state);
                    } catch (error) {
                        return { status: "blocked-local", message: error instanceof Error ? error.message : String(error), ordersSent: 0 };
                    }
                }
                if (!reason) {
                    // Record a completed, matched account/position/STOP check,
                    // never a heartbeat. Keep the original entry and decision clocks.
                    const at = live.verifiedOwnStopAt;
                    const stop = state.position.residentStop;
                    const finished = this.now();
                    if (!sharedRisk && !state.pending && at !== undefined && stop?.protected
                        && stop.readBackStatus === "VERIFIED" && stop.lastReconciledAt >= at
                        && stop.lastReconciledAt <= finished && at >= (state.lastReconciledAt ?? 0)
                        && at >= state.updatedAt && finished - at <= (this.dependencies.config.maxDataAgeMs ?? MAX_DATA_AGE_MS)
                        && live.openOrders.some(o => o.clientOrderId === stop.clientOrderId
                            && String(o.orderId) === String(stop.orderId) && o.stopPrice === stop.stopPrice
                            && o.quantity === stop.quantity)) {
                        state.lastReconciledAt = at;
                        state.updatedAt = at;
                        await this.dependencies.stateStore.save(state);
                    }
                    return {
                        status: "held",
                        message: sharedRisk
                            ? `${sharedRisk.reason}; existing protected Q102 position is retained during recovery grace.`
                            : "QUALITY102_CAUSAL_V1_POSITION_HELD",
                        ordersSent: 0,
                    };
                }
                const planned = await this.planExit(state, actual!, quote, reason);
                // Keep the account lease until the protected exit and its state writes finish.
                return planned.status === "planned" ? await this.executePending(state, lock) : planned;
            }
            if (sharedRisk) {
                refreshQ102StateAfterRiskBlock(state, this.now());
                await this.dependencies.stateStore.save(state);
                return { status: "blocked-local", message: sharedRisk.reason, ordersSent: 0 };
            }
            if (!history) return { status: "blocked-local", message: "Q102_ENTRY_HISTORY_UNAVAILABLE", ordersSent: 0 };
            const now = this.now();
            const journal = this.dependencies.entryIssuance;
            if (journal && await journal.hasActive()) {
                return { status: "held", message: "Q102_ENTRY_ISSUANCE_AWAITING_RECONCILIATION", ordersSent: 0 };
            }
            const basePositionActive = live.positions.some(nonZero)
                && (!journal || !protectedPeerExposure(live.positions, live.openOrders));
            const incumbentSignal = this.buildSignal(history, now, false, false, basePositionActive);
            let baseSignal = incumbentSignal;
            if (incumbentSignal.reason === "QUALITY102_CAUSAL_V4_NO_SIGNAL"
                && this.dependencies.config.qaon7EntryEnabled && qaon7Observation?.prediction?.side && this.dependencies.qaon7Lifecycle) {
                try {
                    const lifecycle = await this.dependencies.qaon7Lifecycle.load();
                    baseSignal = selectQaon7Entry(incumbentSignal, qaon7Observation, lifecycle?.filledAt, now);
                } catch (error) {
                    return { status: "blocked-local", message: "QAON7_LIFECYCLE_STATE_UNAVAILABLE", signal: incumbentSignal, ordersSent: 0 };
                }
            }
            let signal = baseSignal;
            const qaon7 = baseSignal.variant === QAON7_POLICY.route;
            if (!qaon7 && baseSignal.side !== 0 && baseSignal.symbol) {
                const governor = this.dependencies.config.portfolioDdGovernorPath
                    ? await readPortfolioDdGovernor(this.dependencies.config.portfolioDdGovernorPath).catch(() => undefined)
                    : undefined;
                const governed = quality102GovernorGross(baseSignal.requestedGross, governor, this.now());
                signal = {
                    ...baseSignal,
                    requestedGross: Math.min(baseSignal.requestedGross, this.dependencies.config.maximumGross, governed.gross),
                    reason: `${baseSignal.reason}:PORTFOLIO_DD_GOVERNOR:${governed.reason}`,
                };
                this.log.info("Q102 portfolio DD governor decision", {
                    symbol: signal.symbol,
                    family: signal.family,
                    baseGross: baseSignal.requestedGross,
                    requestedGross: signal.requestedGross,
                    boosted: governed.boosted,
                    currentDrawdownPct: governor?.currentDrawdownPct,
                    thresholdPct: 0.30,
                });
            }
            if (state.lastProcessedReferenceTs !== undefined && signal.referenceTs <= state.lastProcessedReferenceTs) {
                return { status: "no-change", message: "Q102 signal reference was already processed.", signal, ordersSent: 0 };
            }
            if (signal.side === 0 || !signal.symbol) {
                state.lastProcessedReferenceTs = signal.referenceTs;
                state.updatedAt = this.now();
                await this.dependencies.stateStore.save(state);
                return { status: "no-change", message: signal.reason, signal, ordersSent: 0 };
            }
            if (live.unmanagedOpenOrders.length > 0) {
                return { status: "blocked-local", message: "Q102 entry waits for unmanaged open orders to clear; managed protective orders remain untouched.", signal, ordersSent: 0 };
            }
            const quote = await this.dependencies.executor.getMarketQuote(signal.symbol);
            const planned = await this.planEntry(state, signal, live.account, live.positions, quote, !qaon7, !qaon7, lock);
            // The finally block releases the lease after submission and reservation handling.
            return planned.status === "planned" ? await this.executePending(state, lock) : planned;
        } catch (error) {
            const rateBudget = classifyAsterRateBudgetFailure(error);
            if (rateBudget) {
                this.dependencies.logger?.warn("Q102 rate-budget deferred before Aster request", {
                    errorClass: rateBudget.kind,
                    reason: rateBudget.reason,
                    queueWaitMs: rateBudget.waitMs,
                    priority: "RISK_READ",
                    decision: "DEFER_NO_EXPOSURE",
                    ordersSent: 0,
                    cancelsSent: 0,
                    positionChangesSent: 0,
                });
                return { status: "blocked-local", message: rateBudget.reason, ordersSent: 0 };
            }
            const state = await this.dependencies.stateStore.load().catch(() => undefined);
            if (state) {
                const message = isAsterDepositRequirementError(error)
                    ? "ASTER_FUTURES_V3_DEPOSIT_REQUIREMENT_5050_FAIL_CLOSED"
                    : this.recordFailure(state, error);
                if (message === "ASTER_FUTURES_V3_DEPOSIT_REQUIREMENT_5050_FAIL_CLOSED") this.recordFailure(state, message);
                await this.dependencies.stateStore.save(state).catch(() => undefined);
                this.log.error("Q102 causal v1 blocked locally", { message });
                return { status: "blocked-local", message, ordersSent: 0 };
            }
            return { status: "blocked-local", message: error instanceof Error ? error.message : String(error), ordersSent: 0 };
        } finally {
            await lock.release();
        }
    }
}

export { markToMarketReducePosition };

