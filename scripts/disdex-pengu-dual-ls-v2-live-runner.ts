import {loadP91PublicObservation} from "../lib/stable4-p91-public-observation-feed";
import { readPenguP91ExitEvidence } from "../lib/pengu-p91-exit-certificate";
import { createPenguP91OutboundGuard } from "../lib/pengu-p91-outbound-guard";
import {createResilientPublicGet} from "../lib/stable4-public-get-resilience";
import {readP91Observation} from "../lib/stable4-observation-snapshot";
import { AsterResidentStopGateway } from "../lib/venue-resident-stop";
import "dotenv/config";
import { mkdir, rename, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { AsterV3Client } from "../lib/aster-v3-client";
import { stable4StagedBundlePollMs, writeStable4ScopedLiveTick } from "../lib/disdex-runner-tick-heartbeat";
import { AsterDirectTradeExecutor, type DirectTradeExecutor } from "../lib/direct-trade-executor";
import { FileAccountOrderLock } from "../lib/disdex-account-order-lock";
import { createInterruptibleDelay } from "../lib/interruptible-delay";
import { SignedPaperDirectTradeExecutor } from "../lib/signed-paper-direct-trade-executor";
import { PENGU_DUAL_LS_V2, resolvePenguDualLsV2Runtime } from "../config/penguDualLsV2Runtime";
import { INTEGRATED_PRODUCTION_RISK_POLICY } from "../config/integratedProductionRiskPolicy";
import { PenguDualLsV2AsterMarketDataProvider } from "../lib/pengu-dual-ls-v2-market-data-provider";
import { PenguDualLsV2PortfolioRunner } from "../lib/pengu-dual-ls-v2-portfolio-runner";
import { FilePenguDualLsV2RunnerStateStore } from "../lib/pengu-dual-ls-v2-runner-state";
import { buildPenguQuality102IntegrationEvent } from "../lib/pengu-quality102-integration-status";
import { assertV12StrictLiveConfiguration } from "../lib/v12-strict-live-adapter";
import { AsterRecoveryV8ProtectiveOrderGateway } from "../lib/pengu-recovery-v8-protective-orders";
import { PENGU_RECOVERY_V8_PROMOTION } from "../config/penguRecoveryV8";
import { nextPenguDaemonWaitMs } from "../lib/pengu-live-scheduling";
import { V12AsterLiveAdapter } from "../lib/v12-aster-live-adapter";
import {Stable4FormalRunnerBridge,formalCandidateFromSignal} from "../lib/stable4-formal-runner-bridge";

function numberEnv(name: string, fallback: number) {
    const parsed = Number(process.env[name]);
    return Number.isFinite(parsed) ? parsed : fallback;
}


async function writePenguMonitorTick(
    monitorPath: string | undefined,
    result: { status: string; message: string },
) {
    if (!monitorPath) return;
    const path = monitorPath.trim();
    if (!path.startsWith("/var/lib/disdex/stable4-dd30-monitor/") || path.includes("..")) {
        throw new Error("PENGU_MONITOR_TICK_PATH_INVALID");
    }
    const runtimeSha = String(
        process.env.DISDEX_RELEASE_SHA
        || process.env.DISDEX_RUNTIME_COMMIT_SHA
        || "",
    ).trim().toLowerCase();
    if (!/^[a-f0-9]{40}$/.test(runtimeSha)) {
        throw new Error("PENGU_MONITOR_RUNTIME_SHA_MISSING");
    }
    await mkdir(dirname(path), { recursive: true });
    const temporary = `${path}.${process.pid}.${Date.now()}.tmp`;
    const value = {
        schema: "disdex-pengu-monitor-tick/v1",
        runnerId: "PENGU_V8",
        mode: "SHADOW",
        runtimeSha,
        status: result.status,
        message: String(result.message || "").slice(0, 240),
        newOrdersAllowed: false,
        ordersSent: 0,
        cancelsSent: 0,
        positionChangesSent: 0,
        updatedAt: Date.now(),
    };
    await writeFile(temporary, `${JSON.stringify(value)}\n`, { encoding: "utf8", mode: 0o640 });
    await rename(temporary, path);
}

async function main() {
    const runtime = resolvePenguDualLsV2Runtime();
    const bridgeSha=String(process.env.DISDEX_RELEASE_SHA||process.env.DISDEX_RUNTIME_COMMIT_SHA||"").trim().toLowerCase();
    const formalBridge=/^[a-f0-9]{40}$/.test(bridgeSha)?new Stable4FormalRunnerBridge(bridgeSha):undefined;
    const expectedQ102RuntimeSha = process.env.DISDEX_Q102_RUNTIME_SHA || process.env.DISDEX_RUNTIME_COMMIT_SHA;
    if (runtime.mode === "LIVE" && runtime.enabled) {
        const strict = assertV12StrictLiveConfiguration();
        if (Math.abs(runtime.maximumGross - INTEGRATED_PRODUCTION_RISK_POLICY.penguMaximumGross) > 1e-9) {
            throw new Error(`PENGU_STRICT_GROSS_MISMATCH:${runtime.maximumGross}`);
        }
        console.log(JSON.stringify({
            event: "strict-portfolio-live-gate",
            strictPortfolioPlannerActive: true,
            penguGrossCap: INTEGRATED_PRODUCTION_RISK_POLICY.penguMaximumGross,
            cryptoGrossCap: strict.cryptoGrossCap,
            totalGrossCap: strict.totalGrossCap,
        }));
    }
    console.log(JSON.stringify(buildPenguQuality102IntegrationEvent({
        expectedRuntimeSha: expectedQ102RuntimeSha,
    })));
    const stateRoot = resolve(process.env.PENGU_DUAL_LS_V2_STATE_DIR || ".runtime-state/pengu-dual-ls-v2");
    const p91Outbound = createPenguP91OutboundGuard();
    const client = new AsterV3Client({
        fetchImpl: p91Outbound.fetch,
        baseUrl: process.env.ASTER_FUTURES_BASE_URL,
        userAddress: process.env.ASTER_USER_ADDRESS,
        privateKey: process.env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,
        requestTimeoutMs: numberEnv("ASTER_REQUEST_TIMEOUT_MS", 10_000),
        recvWindowMs: numberEnv("ASTER_RECV_WINDOW_MS", 5000),
        userAgent: "DisDex-PENGU-Dual-LS-V2-Strict/1.0",
    });
    if (runtime.mode === "LIVE" && runtime.enabled && !client.hasTradingCredentials()) {
        throw new Error("PENGU_DUAL_LS_V2_FINAL LIVE requires ASTER_USER_ADDRESS and ASTER_API_PRIVATE_KEY.");
    }
    const aster = new AsterDirectTradeExecutor(client, {
        exchangeInfoTtlMs: numberEnv("ASTER_EXCHANGE_INFO_TTL_MS", 15 * 60_000),
        reconciliationAttempts: numberEnv("ASTER_ORDER_RECONCILE_ATTEMPTS", 6),
        reconciliationDelayMs: numberEnv("ASTER_ORDER_RECONCILE_DELAY_MS", 1500),
    });
    const executor: DirectTradeExecutor = runtime.mode === "SHADOW" || runtime.mode === "PAPER"
        ? new SignedPaperDirectTradeExecutor(aster, {
            statePath: resolve(stateRoot, "paper-portfolio.json"),
            initialBalanceUsd: numberEnv("PENGU_DUAL_LS_V2_PAPER_INITIAL_BALANCE_USD", 1000),
            feeBpsPerSide: numberEnv("PENGU_DUAL_LS_V2_PAPER_FEE_BPS_PER_SIDE", 6),
            maxGross: runtime.maximumGross + 0.05,
        })
        : aster;
    const v12DynamicAdapter = runtime.mode === "LIVE"
        ? new V12AsterLiveAdapter(client, {
            maxSlippageBps: numberEnv("V12_X1_ALL_MAX_SLIPPAGE_BPS", 20),
            reconciliationAttempts: numberEnv("ASTER_ORDER_RECONCILE_ATTEMPTS", 6),
            reconciliationDelayMs: numberEnv("ASTER_ORDER_RECONCILE_DELAY_MS", 1500),
            readRequestSpacingMs: numberEnv("V12_X1_ALL_REQUEST_SPACING_MS", 100),
        })
        : undefined;
    // Fail closed: promotion evidence is explicit and cannot be raised by environment variables.
    const recoveryV8Enabled = PENGU_RECOVERY_V8_PROMOTION.liveEnabled;
    const recoveryV8Protection = runtime.mode === "LIVE" && recoveryV8Enabled
        ? new AsterRecoveryV8ProtectiveOrderGateway(client)
        : undefined;
    const marketData = new PenguDualLsV2AsterMarketDataProvider(client, {
        hourlyLimit: numberEnv("PENGU_DUAL_LS_V2_HOURLY_LIMIT", 1000),
        cacheTtlMs: numberEnv("PENGU_DUAL_LS_V2_HISTORY_CACHE_TTL_MS", 5 * 60_000),
    });
    const accountLock = new FileAccountOrderLock(process.env.DISDEX_ACCOUNT_LOCK_PATH || ".runtime-state/shared/account-order.lock", numberEnv("DISDEX_ACCOUNT_LOCK_LEASE_MS", 120_000));
    const adoptedP91Selected = process.env.DISDEX_STABLE4_PENGU_ENTRY_POLICY === "P91";
    const getP91Bars = adoptedP91Selected ? createResilientPublicGet() : undefined;
    const runner = new PenguDualLsV2PortfolioRunner({
        adoptedP91Selected,
        withP91OutboundGuard: p91Outbound.run,
        readP91ExitEvidence: runtime.mode === "LIVE" && adoptedP91Selected ? () => readPenguP91ExitEvidence(bridgeSha) : undefined,
        cancelP91EntryRemainder: runtime.mode === "LIVE" ? async clientOrderId => {
            await client.cancelOrder("PENGUUSDT", clientOrderId);
        } : undefined,
        researchP91Input: getP91Bars ? (at) => loadP91PublicObservation(at, getP91Bars) : process.env.DISDEX_STABLE4_RESEARCH_OBSERVATION_PATH&&process.env.DISDEX_RELEASE_SHA?
            (at)=>readP91Observation(process.env.DISDEX_STABLE4_RESEARCH_OBSERVATION_PATH!,process.env.DISDEX_RELEASE_SHA!,at):undefined,
        marketData,
        executor,
        stateStore: new FilePenguDualLsV2RunnerStateStore(resolve(stateRoot, `runner-${runtime.mode.toLowerCase()}.json`), runtime.mode),
        lock: accountLock,
        config: {
            residentStopRequired: runtime.mode === "LIVE",
            mode: runtime.mode,
            enabled: runtime.enabled,
            liveExecutionEnabled: runtime.liveExecutionEnabled,
            productionConfigLiveEnabled: runtime.liveTradingEnabled,
            maximumGross: runtime.maximumGross,
            longGross: runtime.longGross,
            shortGross: runtime.shortGross,
            cashReservePct: runtime.cashReservePct,
            maxSlippageBps: runtime.maximumSlippageBps,
            minimumOrderNotionalUsd: runtime.minimumOrderNotionalUsd,
            maxTransactionRetries: runtime.maxTransactionRetries,
            maximumEntryDelayMs: runtime.maximumEntryDelayMs,
            // The verified strict portfolio has a 2.00x aggregate crypto cap.
            // PENGU's COMBINED_FILTERED sleeve remains capped at 1.0x by maximumGross.
            portfolioGrossCap: INTEGRATED_PRODUCTION_RISK_POLICY.cryptoGrossCap,
            maximumDailyLossPct: runtime.maximumDailyLossPct,
            killSwitchPath: runtime.killSwitchPath,
            portfolioDailyLossStatePath: runtime.portfolioDailyLossStatePath,
            recoveryV8Enabled,
            v64DynamicLongEnabled: recoveryV8Enabled,
        },
        residentStopGateway: runtime.mode === "LIVE" ? new AsterResidentStopGateway(client) : undefined,
        recoveryV8Protection,
        v12DynamicAdapter,
        v12StatePath: process.env.V12_X1_ALL_STATE_PATH || ".runtime-state/v12-x1-all/runner.json",
    });
    console.log(JSON.stringify({
        timestamp: new Date().toISOString(),
        level: "info",
        event: "pengu-runtime-contract",
        strategyId: runtime.strategyId,
        mode: runtime.mode,
        logicProfile: PENGU_DUAL_LS_V2.logicProfile,
        maximumGross: runtime.maximumGross,
        everyAcceptedEntryGross: runtime.maximumGross,
        routeHardStopQuarantineHours: PENGU_DUAL_LS_V2.routeHardStopQuarantineHours,
        realizedDrawdownThresholdPct: PENGU_DUAL_LS_V2.realizedDrawdownThresholdPct,
        realizedDrawdownHoldHours: PENGU_DUAL_LS_V2.realizedDrawdownHoldHours,
        recoveryV8Enabled,
        v64DynamicLongEnabled: recoveryV8Enabled,
        promotionStatus: PENGU_RECOVERY_V8_PROMOTION.status,
    }));
    const monitorTickPath = runtime.mode === "SHADOW" ? process.env.PENGU_DUAL_LS_V2_MONITOR_TICK_PATH : undefined;
    const daemon = process.argv.includes("--daemon");
    const boundaryDelayMs = Math.min(30_000, Math.max(1_000, numberEnv("PENGU_DUAL_LS_V2_BOUNDARY_DELAY_MS", 5_000)));
    const lockRetryMs = Math.min(30_000, Math.max(1_000, numberEnv("PENGU_DUAL_LS_V2_LOCK_RETRY_MS", 5_000)));
    const monitorPollMs = runtime.mode === "SHADOW"
        ? Math.min(30_000, Math.max(1_000, numberEnv("PENGU_DUAL_LS_V2_MONITOR_POLL_MS", 0)))
        : 0;
    let stopping = false;
    const boundaryWait = createInterruptibleDelay();
    const stop = () => {
        stopping = true;
        boundaryWait.interrupt();
    };
    process.on("SIGINT", stop);
    process.on("SIGTERM", stop);
    do {
        const tickStartedAt = Date.now();
        const result = await runner.tick();
        if (runtime.mode === "LIVE") await writeStable4ScopedLiveTick({
            runnerId: "PENGU_V8", runtimeSha: bridgeSha,
            serviceUnit: `disdex-pengu-dual-ls-v2@${bridgeSha}.service`, tickStartedAt, result,
        });
        const formalSignal=result.signal;
        const p91Selected=String(process.env.DISDEX_STABLE4_PENGU_ENTRY_POLICY||"").trim()==="P91";
        const formalCycle=formalBridge?.tick({runner:"PENGU",now:Date.now(),candidate:formalSignal&&formalSignal.side!==0?formalCandidateFromSignal({
            id:["PENGUUSDT",formalSignal.referenceTs].join("|"),symbol:"PENGUUSDT",side:formalSignal.side>0?"LONG":"SHORT",
            route:p91Selected?"P91":"PENGU",entryTs:formalSignal.entryTs??formalSignal.referenceTs,gross:formalSignal.targetGross,
        }):undefined});
        await writePenguMonitorTick(monitorTickPath, result);
        console.log(JSON.stringify({ timestamp: new Date().toISOString(), mode: runtime.mode, strategyId: runtime.strategyId, ...(formalCycle?{formalCycle:formalCycle.reason}:{}), ...result }));
        if (!daemon || stopping) break;
        const waitMs = nextPenguDaemonWaitMs(
            result.status, Date.now(), boundaryDelayMs, lockRetryMs, result.message, monitorPollMs,
            { tickStartedAt, p91FlatNoEntry: adoptedP91Selected && formalSignal?.side === 0 && !formalSignal.exit && !formalSignal.updatedPosition },
        );
        const stagedPollMs = runtime.mode === "LIVE" ? await stable4StagedBundlePollMs("PENGU_V8", bridgeSha) : Infinity;
        await boundaryWait.wait(Math.min(waitMs, stagedPollMs));
    } while (!stopping);
}

main().catch((error) => {
    console.error(JSON.stringify({ level: "fatal", strategyId: "PENGU_DUAL_LS_V2_FINAL", message: error instanceof Error ? error.message : String(error) }));
    process.exitCode = 1;
});
