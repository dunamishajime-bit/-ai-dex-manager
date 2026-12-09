import { createHash } from "node:crypto";
import { chmodSync, copyFileSync, lstatSync, readFileSync, constants } from "node:fs";
import type { AccountLockHandle } from "../../../lib/disdex-account-order-lock";
import type { V4ExecutionDocument } from "../../../lib/v12-v4-execution-store";
import type { reconcileV4ExternalFlatClose } from "../../../lib/v12-v4-venue-exit";
type FlatCloseProof = Parameters<typeof reconcileV4ExternalFlatClose>[1];

const SHA = "feb2a1de035ec3f504049398876c28ccef6136f4";
const RELEASE = "/home/deploy/disdex-trading/releases/" + SHA;
const ROOT = "/var/lib/disdex";
const STORE = ROOT + "/v12-v4/orders.json";
const HOLD = ROOT + "/shared/kill-switch.json";
const PENDING = ROOT + "/shared/pending-exposure.json";
const BEFORE = "e2a761f9a756df34cf7c7c9f957f022aa2c4b1ccecedde98e8f45886b8f0bb61";
const HOLD_DIGEST = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf";
const SYMBOL = "AAVEUSDT";
const LEG = "AAVEUSDT:REC_Y03_REV_D0_T36:SHORT:1796846400000";
const ENTRY_DIGEST = "6670a8b6bbefe05283390b04c1b94cb8dae8655f99e7cfa83203de81333c11b6";
const CLOSE_DIGEST = "0e38871031122bf37c9fc53c8da45cb541c35ddaa59d22666d3b3163b29d7a28";
const ENTRY_AT = 1796846428050;
const CLOSE_AT = 1796857387800;
const ENDPOINTS = new Set(["time", "positionRisk", "openOrders", "order", "userTrades", "income"]);
const digest = (bytes: string | Buffer) => createHash("sha256").update(bytes).digest("hex");
function requireValue(value: unknown, message: string): asserts value {
    if (!value) throw Error(message);
}
const readOnlyFetch: typeof fetch = (input, init) => {
    const request = input instanceof Request ? input : undefined;
    const url = new URL(request?.url ?? String(input));
    requireValue((init?.method ?? request?.method ?? "GET") === "GET"
        && !init?.body && !request?.body && url.origin === "https://fapi.asterdex.com"
        && !url.username && !url.password && !url.hash && url.pathname.startsWith("/fapi/v3/")
        && ENDPOINTS.has(url.pathname.slice(9)), "AAVE_RECONCILE_GET_ONLY");
    return fetch(input, { ...init, redirect: "error" });
};

export function reconcileRetiredStop(
    doc: V4ExecutionDocument,
    stopId: string,
    proof: FlatCloseProof,
    reconcile: typeof reconcileV4ExternalFlatClose,
): V4ExecutionDocument {
    const terminal = doc.intents[stopId];
    requireValue(terminal?.stage === "TERMINAL" && terminal.action === "STOP", "AAVE_RECONCILE_UNRECORDED_STOP_TERMINATION");
    // The shared reconciler validates the signed terminal STOP against the last
    // acknowledged protection. Keep the already-recorded terminal intent intact.
    const prepared: V4ExecutionDocument = {
        ...doc, intents: { ...doc.intents, [stopId]: { ...terminal, stage: "ACKNOWLEDGED" } },
    };
    const next = reconcile(prepared, proof);
    return { ...next, intents: { ...next.intents, [stopId]: terminal } };
}

export async function waitForReconciliationLease<T>(
    acquire: () => Promise<T | null>,
    pause = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms)),
): Promise<T | null> {
    for (let attempt = 0; attempt < 30; attempt++) {
        const lease = await acquire();
        if (lease) return lease;
        if (attempt < 29) await pause(1_200);
    }
    return null;
}

async function main() {
    const mode = process.argv[2];
    requireValue((mode === "preflight" || mode === "apply" || mode === "resume")
        && process.getuid?.() === 1000, "AAVE_RECONCILE_INVOCATION");
    requireValue(process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH === ROOT + "/shared/aster-rate-budget.json", "AAVE_RECONCILE_RATE_BUDGET");
    const { AsterV3Client } = await import(RELEASE + "/lib/aster-v3-client.ts");
    const { FileAccountOrderLock } = await import(RELEASE + "/lib/disdex-account-order-lock.ts");
    const { V4ExecutionStore } = await import(RELEASE + "/lib/v12-v4-execution-store.ts");
    const { reconcileV4ExternalFlatClose } = await import(RELEASE + "/lib/v12-v4-venue-exit.ts");
    const lock = new FileAccountOrderLock(ROOT + "/shared/account-order.lock", 90_000, PENDING);
    const acquired = await waitForReconciliationLease<AccountLockHandle>(() => lock.acquire("V4_AAVE_OWNER_CLOSE_RECONCILE"));
    requireValue(acquired, "AAVE_RECONCILE_ACCOUNT_LOCK_BUSY");
    const lease: AccountLockHandle = acquired;
    try {
        const store = new V4ExecutionStore(STORE, SHA);
        const doc: V4ExecutionDocument = store.read();
        const backup = STORE + ".pre-aave-owner-close-" + CLOSE_AT + ".bak";
        const stateDigest = digest(readFileSync(STORE));
        const baseline: V4ExecutionDocument = mode === "resume" ? JSON.parse(readFileSync(backup, "utf8")) : doc;
        requireValue(digest(readFileSync(mode === "resume" ? backup : STORE)) === BEFORE
            && digest(readFileSync(HOLD)) === HOLD_DIGEST && baseline.revision === 18568
            && baseline.state.legs[LEG]?.candidate.symbol === SYMBOL
            && baseline.state.legs[LEG]?.status === "OPEN" && baseline.state.legs[LEG]?.qty === 0.4
            && !baseline.state.executionReview && baseline.protections[LEG]?.phase === "STOP_CONFIRMED",
        "AAVE_RECONCILE_SOURCE_STATE_CHANGED");
        const stopId = baseline.protections[LEG].stopClientOrderId;
        requireValue(stopId && baseline.intents[stopId]?.stage === "TERMINAL", "AAVE_RECONCILE_STOP_NOT_TERMINAL");
        const pending = JSON.parse(readFileSync(PENDING, "utf8"));
        requireValue(pending?.schema === "disdex-pending-exposure/v1" && pending.accountScope === "ASTER_FUTURES"
            && Number.isSafeInteger(pending.updatedAt) && pending.updatedAt <= Date.now()
            && pending.updatedAt >= CLOSE_AT && (mode !== "resume" || Date.now() - pending.updatedAt <= 900_000)
            && pending.entries.every((entry: { status: string }) => entry.status === "RELEASED"),
        "AAVE_RECONCILE_PENDING_NOT_FLAT");
        const client = new AsterV3Client({
            baseUrl: process.env.ASTER_FUTURES_BASE_URL,
            userAddress: process.env.ASTER_USER_ADDRESS,
            privateKey: process.env.ASTER_API_PRIVATE_KEY,
            readOnlyRateLimitMaxRetries: 0,
            requestTimeoutMs: 10_000,
            fetchImpl: readOnlyFetch,
        });
        requireValue(client.hasTradingCredentials(), "AAVE_RECONCILE_SIGNED_READ_UNAVAILABLE");
        async function read<T>(obtain: () => Promise<T>): Promise<T> {
            for (let attempt = 0; ; attempt++) {
                await lease.renew();
                try { return await obtain(); }
                catch (error) {
                    const wait = error instanceof Error && /^ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})$/.exec(error.message);
                    if (!wait || Number(wait[1]) < 1 || Number(wait[1]) > 8_000 || attempt === 2) throw error;
                    await new Promise(resolve => setTimeout(resolve, Number(wait[1]) + 700));
                }
            }
        }
        const positions = await read(() => client.getPositions()) as FlatCloseProof["positions"];
        const openOrders = await read(() => client.getOpenOrders()) as unknown[];
        const stop = await read(() => client.getOrder(SYMBOL, stopId)) as FlatCloseProof["stop"];
        const trades = await read(() => client.getUserTrades(SYMBOL, { startTime: ENTRY_AT - 1, limit: 50 })) as FlatCloseProof["trades"];
        const funding = await read(() => client.getIncomeHistory({ symbol: SYMBOL, incomeType: "FUNDING_FEE", startTime: ENTRY_AT - 1, endTime: CLOSE_AT, limit: 50 })) as FlatCloseProof["funding"];
        const [entry, close] = [...trades].sort((a, b) => Number(a.time) - Number(b.time));
        const identity = (trade: typeof entry) => digest(JSON.stringify([String(trade.id), String(trade.orderId)]));
        requireValue(trades.length === 2 && entry.time === ENTRY_AT && close.time === CLOSE_AT
            && identity(entry) === ENTRY_DIGEST && identity(close) === CLOSE_DIGEST
            && close.side === "BUY" && Number(close.qty) === 0.4 && Number(close.price) === 92.430
            && Number(close.commission) === 0.0147888 && Number(close.realizedPnl) === -0.72
            && stop.status === "EXPIRED" && funding.length === 0, "AAVE_RECONCILE_SIGNED_HISTORY_CHANGED");
        const observedAt = Date.now();
        const next = reconcileRetiredStop(baseline, stopId, { positions, openOrders, stop, trades, funding, pendingCount: 0, observedAt }, reconcileV4ExternalFlatClose);
        requireValue(next.state.legs[LEG]?.status === "CLOSED" && next.state.legs[LEG]?.qty === 0
            && Math.abs(next.state.legs[LEG].realizedUsd + 0.72) < 1e-10
            && Math.abs(next.state.legs[LEG].feesUsd - 0.0292896) < 1e-10
            && next.protections[LEG]?.phase === "CLOSED" && next.intents[stopId].stage === "TERMINAL",
        "AAVE_RECONCILE_CLOSED_STATE_MISMATCH");
        await lease.renew();
        requireValue(digest(readFileSync(STORE)) === stateDigest && digest(readFileSync(HOLD)) === HOLD_DIGEST,
            "AAVE_RECONCILE_COMMIT_RACE");
        if (mode === "apply") {
            copyFileSync(STORE, backup, constants.COPYFILE_EXCL);
            chmodSync(backup, 0o600);
            requireValue(lstatSync(backup).isFile() && digest(readFileSync(backup)) === BEFORE, "AAVE_RECONCILE_BACKUP_MISMATCH");
            const committed: V4ExecutionDocument = store.commit(doc.revision, next);
            requireValue(committed.revision === 18569 && store.read().state.legs[LEG]?.status === "CLOSED", "AAVE_RECONCILE_READBACK");
        }
        if (mode === "resume") {
            const closingEvent = doc.state.journal.at(-1);
            requireValue(doc.revision === 18569 && !doc.state.executionReview && doc.state.foreign.length === 0
                && Object.values(doc.state.legs).every(leg => leg.status === "CLOSED" || leg.status === "CANCELLED")
                && Object.values(doc.intents).every(intent => intent.stage === "TERMINAL")
                && doc.protections[LEG]?.phase === "CLOSED" && doc.protections[LEG].protectedQty === 0
                && closingEvent?.type === "EXIT_FILL" && closingEvent.actualFillTs === CLOSE_AT
                && closingEvent.eventId === "venue-exit:" + SYMBOL + ":" + String(close.id)
                && doc.state.legs[LEG].realizedUsd === next.state.legs[LEG].realizedUsd
                && doc.state.legs[LEG].feesUsd === next.state.legs[LEG].feesUsd,
            "AAVE_RECONCILE_RESUME_LEDGER_NOT_ATTESTED");
        }
        console.log(JSON.stringify({
            status: { apply: "V4_AAVE_OWNER_CLOSE_RECONCILED", preflight: "V4_AAVE_OWNER_CLOSE_PREFLIGHT_PASS",
                resume: "V4_AAVE_OWNER_CLOSE_RESUME_READY" }[mode],
            settlementSource: "MANUAL_ASTER_CLOSE", applied: mode === "apply", sourceSha: SHA, quantity: 0.4,
            fillTime: CLOSE_AT, fillPrice: 92.430, realizedBeforeFees: -0.72, positions: 0, openOrders: 0,
            residentStop: "EXPIRED", ordersSent: 0, cancelsSent: 0, positionChangesSent: 0,
        }));
    } finally {
        await lease.release();
    }
}

if (process.argv[1]?.endsWith("disdex-v4-aave-manual-reconcile.ts")) {
    main().catch((error: unknown) => {
        const reason = error instanceof Error ? error.message : "";
        console.error(/^(?:V4_|AAVE_|ASTER_)[A-Z0-9_:]+$/.test(reason) ? reason : "AAVE_RECONCILE_FAILED_CLOSED");
        process.exitCode = 1;
    });
}
