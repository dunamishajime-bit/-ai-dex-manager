import "dotenv/config";

import { AsterV3Client } from "../lib/aster-v3-client";
import { AsterDirectTradeExecutor } from "../lib/direct-trade-executor";
import { FileAccountOrderLock } from "../lib/disdex-account-order-lock";
import { createInterruptibleDelay } from "../lib/interruptible-delay";
import { nextAccountLockAwareWaitMs } from "../lib/disdex-account-lock-retry-scheduling";
import { runWithBoundedAccountLockRetry } from "../lib/disdex-account-lock-bounded-retry";
import { IdlePriorityAsterMarketDataProvider } from "../lib/idle-priority-short-market-data";
import { IdlePriorityShortRunner, idleRunnerSelfTest } from "../lib/idle-priority-short-runner";
import { FileIdlePriorityShortStateStore } from "../lib/idle-priority-short-state";
import {nextRenderIndependentExpiryWakeMs,isIndependentRenderRoute} from "../lib/render-independent-execution-contract";
import { V12AsterLiveAdapter } from "../lib/v12-aster-live-adapter";
import { resolveIdlePriorityShortRuntime } from "../config/idlePriorityShortRuntime";
import { resolveIdleResidualLongRuntime } from "../config/idleResidualLongRuntime";
import { IdleResidualLongRunner } from "../lib/idle-residual-long-runner";
import { FileIdleResidualLongStateStore } from "../lib/idle-residual-long-state";
import {Stable4FormalRunnerBridge} from "../lib/stable4-formal-runner-bridge";
import { writeRunnerTickHeartbeat } from "../lib/disdex-runner-tick-heartbeat";

function numberEnv(name: string, fallback: number) {
    const value = Number(process.env[name]);
    return Number.isFinite(value) ? value : fallback;
}

async function publishMonitorTick(
    runtime: ReturnType<typeof resolveIdlePriorityShortRuntime>,
    result: { status: string; message?: string },
    tickStartedAt: number,
) {
    await writeRunnerTickHeartbeat({
        root: process.env.DISDEX_RUNNER_TICK_HEARTBEAT_ROOT,
        runnerId: "IDLE_PRIORITY_SHORT",
        runtimeSha: runtime.runtimeSha,
        expectedSha: runtime.runtimeSha,
        serviceUnit: `disdex-idle-priority-short@${runtime.runtimeSha}.service`,
        workingDirectory: runtime.releaseRoot,
        mainPid: process.pid,
        tickStartedAt,
        tickCompletedAt: Date.now(),
        status: String(result.status),
        reason: String(result.message ?? result.status),
        newOrdersAllowed: false,
        ordersSent: 0,
        cancelsSent: 0,
        positionChangesSent: 0,
    });
}

async function main() {
    if (process.argv.includes("--self-test")) {
        process.env.DISDEX_RUNTIME_SHA ||= "0000000000000000000000000000000000000000";
        process.env.DISDEX_IDLE_PRIORITY_MODE ||= "SHADOW";
        process.env.DISDEX_IDLE_PRIORITY_ENABLED ||= "true";
    }
    const runtime = resolveIdlePriorityShortRuntime();
    const formalBridge=/^[a-f0-9]{40}$/.test(runtime.runtimeSha)?new Stable4FormalRunnerBridge(runtime.runtimeSha):undefined;
    if (process.argv.includes("--self-test")) {
        idleRunnerSelfTest();
        console.log(JSON.stringify({ event: "idle-priority-short-selftest", status: "PASS", mode: runtime.mode, enabled: runtime.enabled, liveOrders: 0, cancelOrders: 0, positionChanges: 0 }));
        return;
    }
    if (!runtime.enabled) {
        console.log(JSON.stringify({ event: "idle-priority-short-runtime", status: "disabled", mode: runtime.mode, runtimeSha: runtime.runtimeSha, liveOrders: 0, cancelOrders: 0, positionChanges: 0 }));
        return;
    }

    process.env.DISDEX_TRADE_FILL_STRATEGY_ID = "IDLE_PRIORITY_SHORT";
    const client = new AsterV3Client({
        baseUrl: process.env.ASTER_FUTURES_BASE_URL,
        userAddress: process.env.ASTER_USER_ADDRESS,
        privateKey: process.env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,
        requestTimeoutMs: numberEnv("ASTER_REQUEST_TIMEOUT_MS", 10_000),
        recvWindowMs: numberEnv("ASTER_RECV_WINDOW_MS", 5_000),
        userAgent: `DisDex-IdlePriorityShort/${runtime.runtimeSha.slice(0, 12)}`,
    });
    if (!client.hasTradingCredentials()) throw new Error("IDLE_PRIORITY_SHORT_REQUIRES_ASTER_CREDENTIALS");
    const executor = new AsterDirectTradeExecutor(client, {
        exchangeInfoTtlMs: numberEnv("ASTER_EXCHANGE_INFO_TTL_MS", 15 * 60_000),
        reconciliationAttempts: numberEnv("ASTER_ORDER_RECONCILE_ATTEMPTS", 6),
        reconciliationDelayMs: numberEnv("ASTER_ORDER_RECONCILE_DELAY_MS", 1_500),
    });
    const adapter = new V12AsterLiveAdapter(client, {
        maxSlippageBps: runtime.maximumSlippageBps,
        reconciliationAttempts: numberEnv("ASTER_ORDER_RECONCILE_ATTEMPTS", 6),
        reconciliationDelayMs: numberEnv("ASTER_ORDER_RECONCILE_DELAY_MS", 1_500),
        readRequestSpacingMs: numberEnv("V12_X1_ALL_REQUEST_SPACING_MS", 100),
    });
    const residualRuntime = resolveIdleResidualLongRuntime();
    const provider = new IdlePriorityAsterMarketDataProvider(client, {
        limit: numberEnv("DISDEX_IDLE_PRIORITY_H1_LIMIT", 160),
        requestSpacingMs: numberEnv("DISDEX_IDLE_PRIORITY_REQUEST_SPACING_MS", 100),
    });
    let marketCache: { at: number; value: Awaited<ReturnType<typeof provider.load>> } | undefined;
    const marketData = {
        load: async () => {
            const now = Date.now();
            if (marketCache && now - marketCache.at < 15_000) return marketCache.value;
            const value = await provider.load();
            marketCache = { at: now, value };
            return value;
        },
        loadFiveMinute: (symbol: Parameters<typeof provider.loadFiveMinute>[0]) => provider.loadFiveMinute(symbol),
        loadFiveMinuteSince: (symbol: string, startTs: number, endTs?: number) => provider.loadFiveMinuteSince(symbol, startTs, endTs),
        loadRenderIndependentM5: (decisionTs: number) => provider.loadRenderIndependentM5(decisionTs),
    };
    const coreStateStore = new FileIdlePriorityShortStateStore(runtime.statePath, runtime.runtimeSha);
    const residualStateStore = new FileIdleResidualLongStateStore(residualRuntime.statePath, residualRuntime.runtimeSha);
    const makeLock = () => new FileAccountOrderLock(runtime.lockPath, numberEnv("DISDEX_ACCOUNT_LOCK_LEASE_MS", 120_000), runtime.pendingExposurePath);
    const runner = new IdlePriorityShortRunner({
        marketData,
        executor,
        adapter,
        client,
        stateStore: coreStateStore,
        lock: makeLock(),
        runtime,
    });
    const residualRunner = new IdleResidualLongRunner({
        marketData,
        executor,
        adapter,
        client,
        stateStore: residualStateStore,
        lock: makeLock(),
        runtime: residualRuntime,
        coreRuntime: runtime,
    });

    const daemon = process.argv.includes("--daemon");
    const delay = createInterruptibleDelay();
    let stopping = false;
    const stop = () => { stopping = true; delay.interrupt(); };
    process.on("SIGINT", stop);
    process.on("SIGTERM", stop);
    const lockAcquireAttempts = Math.max(1, Math.min(10, Math.trunc(numberEnv("DISDEX_IDLE_PRIORITY_LOCK_ACQUIRE_ATTEMPTS", 8))));
    const lockAcquireRetryMs = Math.max(250, Math.min(2_000, Math.trunc(numberEnv("DISDEX_IDLE_PRIORITY_LOCK_ACQUIRE_RETRY_MS", 1_000))));
    // Keep transient venue/data failures observable without granting an
    // order path. The next tick remains fail-closed and retries are bounded.
    const manualReviewRetryMs = Math.max(5_000, Math.min(60_000,
        Math.trunc(numberEnv("DISDEX_IDLE_PRIORITY_MANUAL_REVIEW_RETRY_MS", 15_000))));
    const runTick = <T extends { status: string }>(operation: () => Promise<T>) => runWithBoundedAccountLockRetry({
        operation,
        attempts: lockAcquireAttempts,
        retryMs: lockAcquireRetryMs,
        wait: (milliseconds) => delay.wait(milliseconds),
        shouldStop: () => stopping,
    });
    do {
        const tickStartedAt = Date.now();
        marketCache = undefined;
        const residualState = residualRuntime.enabled ? await residualStateStore.load() : undefined;
        let result;
        let residualResult;
        if (residualRuntime.enabled && residualState && (residualState.position || residualState.pending)) {
            residualResult = await runTick(() => residualRunner.tick());
            console.log(JSON.stringify({ timestamp: new Date().toISOString(), event: "idle-residual-long-tick", strategyId: "IDLE_RESIDUAL_LONG", mode: runtime.mode, runtimeSha: runtime.runtimeSha, ...residualResult }));
            if (residualResult.status === "manual-review") {
                result = residualResult;
            } else if (residualResult.status === "held" && residualResult.message.startsWith("IDLE_RESIDUAL_POSITION_HELD:")) {
                result = residualResult;
            } else {
                result = await runTick(() => runner.tick());
                console.log(JSON.stringify({ timestamp: new Date().toISOString(), event: "idle-priority-short-tick", strategyId: "IDLE_PRIORITY_SHORT", mode: runtime.mode, runtimeSha: runtime.runtimeSha, ...result }));
            }
        } else {
            result = await runTick(() => runner.tick());
            console.log(JSON.stringify({ timestamp: new Date().toISOString(), event: "idle-priority-short-tick", strategyId: "IDLE_PRIORITY_SHORT", mode: runtime.mode, runtimeSha: runtime.runtimeSha, ...result }));
            if (residualRuntime.enabled && result.status === "no-change") {
                residualResult = await runTick(() => residualRunner.tick());
                console.log(JSON.stringify({ timestamp: new Date().toISOString(), event: "idle-residual-long-tick", strategyId: "IDLE_RESIDUAL_LONG", mode: runtime.mode, runtimeSha: runtime.runtimeSha, ...residualResult }));
                if (residualResult.status === "manual-review" || residualResult.status === "completed" || residualResult.status === "locked") result = residualResult;
            }
        }
        const formalCycle=formalBridge?.tick({runner:"IDLE",now:Date.now()});
        if(formalCycle)console.log(JSON.stringify({event:"stable4-formal-cycle",runner:"IDLE",reason:formalCycle.reason,ordersSent:0}));
        await publishMonitorTick(runtime, result, tickStartedAt);
        if (!daemon || stopping) break;
        if (result.status === "manual-review") {
            await delay.wait(manualReviewRetryMs);
            continue;
        }
        const normalWaitMs = Math.max(5_000, Math.min(15 * 60_000, runtime.pollMs));
        const lockRetryMs = numberEnv("DISDEX_IDLE_PRIORITY_LOCK_RETRY_MS", 8_000);
        const rateBudgetDeferred = result.status === "held"
            && (result.message.startsWith("IDLE_RATE_BUDGET_DEFERRED:")
                || result.message.startsWith("IDLE_PROTECTED_POSITION_RATE_BUDGET_DEFERRED:")
                || result.message.startsWith("IDLE_RESIDUAL_RATE_BUDGET_DEFERRED:")
                || result.message === "IDLE_SIGNED_READ_NONCE_BUSY"
                || result.message === "IDLE_SIGNED_READ_NONCE_RECHECK_REQUIRED");
        // A venue rate-budget refusal means the shared budget is congested,
        // not that the account-order lock needs its short 8s retry.
        // Do not repeatedly reissue read requests while live resident STOPs
        // are already protecting the position. Only the defer path backs off.
        const budgetRetryMs = Math.max(30_000, Math.min(120_000,
            numberEnv("DISDEX_IDLE_PRIORITY_RATE_BUDGET_RETRY_MS", 60_000)));
        const baseWait = rateBudgetDeferred ? budgetRetryMs :
            nextAccountLockAwareWaitMs(result.status, normalWaitMs, lockRetryMs);
        // A newly admitted independent 6h position needs expiry-aware observation beyond
        // normal 5m idle polling. Venue stops remain the primary protection.
        let waitMs=baseWait;
        try{
            const persisted=await coreStateStore.load();
            const expiry=persisted.positions.filter(row=>isIndependentRenderRoute(row.symbol,row.route))
                .map(row=>row.exitTs);
            if(expiry.length)waitMs=nextRenderIndependentExpiryWakeMs({
                normalWaitMs:Math.max(5000,baseWait),now:Date.now(),exitTimestamps:expiry
            });
        }catch{
            // Do not shorten unrelated runner's rate budget delay on unknown
            // state; the state store itself fails closed at the next tick.
        }
        await delay.wait(waitMs);
    } while (!stopping);
}

main().catch((error) => {
    console.error(JSON.stringify({ level: "fatal", event: "idle-priority-short-runner", message: error instanceof Error ? error.message : String(error), ordersSent: 0, cancelsSent: 0, positionChangesSent: 0 }));
    process.exitCode = 1;
});
