import { execFile } from "node:child_process";
import { constants } from "node:fs";
import { lstat, open, readFile, readlink } from "node:fs/promises";
import { promisify } from "node:util";

import type { DirectOpenOrder, DirectPosition } from "./direct-trade-executor";

const exec = promisify(execFile);
const scope = "QUALITY102_CAUSAL_V1";
export const IDLE_Q102_PEER_SYMBOL = "RENDERUSDT" as const;
const unitFor = (sha: string) => "disdex-quality102-causal-v1@" + sha + ".service";
const rootFor = (sha: string) => "/home/deploy/disdex-trading/releases/" + sha;
const SHA = /^[a-f0-9]{40}$/;
const HOUR_MS = 3_600_000;
const MAX_SIGNED_AGE_MS = 30_000;
const files = {
    pins: "/etc/disdex/runner-pins.json",
    state: "/var/lib/disdex/quality102-causal-v1/state.json",
    tick: "/var/lib/disdex/runner-health/ticks/quality102-causal-v1.json",
};

export type IdleQ102Peer = { readonly symbol: typeof IDLE_Q102_PEER_SYMBOL; readonly stopClientOrderId: string };
type ProofInput = {
    sha: string;
    workerPid: number;
    serviceStartedAt: number;
    state: Record<string, any>;
    tick: Record<string, any>;
    positions: readonly DirectPosition[];
    orders: readonly DirectOpenOrder[];
    signedReadStartedAt: number;
    now: number;
};

const time = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;
const positive = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value) && value > 0;
const venueId = (value: unknown) => {
    if (typeof value === "number" && Number.isSafeInteger(value) && value > 0) return String(value);
    if (typeof value === "string" && /^[1-9][0-9]{0,20}$/.test(value)) return value;
};

/** Compare the already signed venue rows with the live Q102 position and its resident STOP. */
export function proveIdleQ102Peer(x: ProofInput): IdleQ102Peer | undefined {
    const { sha, workerPid, serviceStartedAt, state, tick, positions, orders, signedReadStartedAt, now } = x;
    const held = tick.status === "held" && tick.outcome === "held" &&
        tick.reason === "QUALITY102_CAUSAL_V1_POSITION_HELD" && tick.ordersSent === 0 && tick.newOrdersAllowed === false;
    const filled = tick.status === "completed" && tick.outcome === "completed" &&
        tick.reason === "QUALITY102_CAUSAL_V1_ENTRY_FILLED" && tick.ordersSent === 1 && tick.newOrdersAllowed === true;
    if (!SHA.test(sha) || !time(workerPid) || !time(serviceStartedAt) || !time(signedReadStartedAt) ||
        !time(now) || now < signedReadStartedAt || now - signedReadStartedAt > MAX_SIGNED_AGE_MS ||
        tick.schema !== "disdex-runner-tick/v1" || tick.runnerId !== scope || tick.serviceUnit !== unitFor(sha) ||
        tick.workingDirectory !== rootFor(sha) || tick.runtimeSha !== sha || tick.expectedSha !== sha ||
        tick.mainPid !== workerPid || (!held && !filled) ||
        !time(tick.tickStartedAt) || !time(tick.tickCompletedAt) ||
        tick.tickStartedAt < serviceStartedAt || tick.tickCompletedAt < tick.tickStartedAt || tick.tickCompletedAt > now ||
        tick.tickCompletedAt - tick.tickStartedAt > 180_000 ||
        Math.floor(tick.tickStartedAt / HOUR_MS) !== Math.floor(now / HOUR_MS) ||
        state.version !== 1 || state.runtimeCommitSha !== sha || state.strategyId !== scope || state.mode !== "LIVE" ||
        state.pending || state.pendingOrder || state.manualReview || state.manualReviewReason || state.executionReview ||
        state.bootstrapRequired || state.initialDaemonReconciliation?.runtimeCommitSha !== sha ||
        !time(state.initialDaemonReconciliation?.completedAt) || state.initialDaemonReconciliation.completedAt > now ||
        !time(state.updatedAt) || state.updatedAt > now || !time(state.lastReconciledAt) || state.lastReconciledAt > now) return;

    const p = state.position;
    const stop = p?.residentStop;
    const stopLedger = p?.stopLedger;
    const plan = stopLedger?.plans?.[0];
    const symbol = p?.symbol;
    const direction = p?.side === 1 ? "SELL" : p?.side === -1 ? "BUY" : undefined;
    const clientOrderId = stop?.clientOrderId;
    const orderId = venueId(stop?.orderId);
    const quantity = p?.quantity;
    const trigger = stop?.stopPrice;
    if (symbol !== IDLE_Q102_PEER_SYMBOL || !direction ||
        !time(p.entryTs) || p.entryTs > tick.tickCompletedAt || filled && p.entryTs < tick.tickStartedAt ||
        !positive(p.entryPrice) || !positive(quantity) || !positive(trigger) ||
        typeof clientOrderId !== "string" || !/^q102-stop-[a-f0-9]{22}$/.test(clientOrderId) || !orderId ||
        stop.symbol !== symbol || stop.side !== direction || stop.quantity !== quantity ||
        stop.originalQuantity !== quantity || stop.protected !== true || stop.readBackStatus !== "VERIFIED" ||
        !time(stop.lastReconciledAt) || stop.lastReconciledAt < tick.tickStartedAt || stop.lastReconciledAt > tick.tickCompletedAt ||
        !stopLedger || !plan || stopLedger.originalQuantity !== quantity || !Array.isArray(stopLedger.fills) || stopLedger.fills.length ||
        !Array.isArray(stopLedger.plans) || stopLedger.plans.length !== 1 ||
        plan.clientOrderId !== clientOrderId || plan.symbol !== symbol || plan.side !== direction ||
        plan.quantity !== quantity || plan.stopPrice !== trigger || plan.reduceOnly !== true) return;

    const venuePositions = positions.filter(position => position.symbol === symbol && position.quantity !== 0);
    const venueOrders = orders.filter(order => order.symbol === symbol || order.clientOrderId === clientOrderId || venueId(order.orderId) === orderId);
    if (venuePositions.length !== 1 || venueOrders.length !== 1) return;
    const [position] = venuePositions;
    const [order] = venueOrders;
    if (position.positionSide !== "BOTH" || position.quantity !== p.side * quantity ||
        position.entryPrice !== p.entryPrice || !positive(position.notionalUsd) ||
        position.updatedAt < signedReadStartedAt || position.updatedAt > now ||
        order.symbol !== symbol || order.clientOrderId !== clientOrderId || venueId(order.orderId) !== orderId ||
        order.type !== "STOP_MARKET" || order.side !== direction || order.status !== "NEW" ||
        order.reduceOnly !== true || order.quantity !== quantity || order.executedQuantity !== 0 || order.stopPrice !== trigger) return;
    return { symbol, stopClientOrderId: clientOrderId };
}

async function trustedBytes(path: string, uid: number): Promise<string> {
    const entry = await lstat(path);
    if (!entry.isFile() || entry.isSymbolicLink() || entry.uid !== uid || (entry.mode & 0o022) !== 0 ||
        entry.size < 1 || entry.size > 1_048_576) throw new Error("IDLE_Q102_PEER_FILE_UNTRUSTED");
    const fd = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
        const before = await fd.stat();
        if (before.dev !== entry.dev || before.ino !== entry.ino) throw new Error("IDLE_Q102_PEER_FILE_CHANGED");
        const data = await fd.readFile("utf8");
        const after = await fd.stat();
        if (after.size !== before.size || after.mtimeMs !== before.mtimeMs) throw new Error("IDLE_Q102_PEER_FILE_CHANGED");
        return data;
    } finally {
        await fd.close();
    }
}

async function activeQ102(sha: string, workerPid: number, uid: number, now: number) {
    const unit = unitFor(sha);
    const cwd = rootFor(sha);
    const sys = (args: string[]) => exec("/usr/bin/systemctl", args, { timeout: 3_500 }).then(result => result.stdout.trim());
    const [raw, units, clock, workerState, workerDir, workerCmd, workerGroup, worker, marker] = await Promise.all([
        sys(["show", unit, "-p", "ActiveState,SubState,MainPID,User,WorkingDirectory,ControlGroup,InvocationID,ExecMainStartTimestampMonotonic"]),
        sys(["list-units", "--plain", "--no-legend", "--no-pager", "--state=active,activating,reloading,deactivating", "disdex-quality102-causal-v1@*.service"]),
        readFile("/proc/uptime", "utf8"),
        readFile("/proc/" + workerPid + "/status", "utf8"),
        readlink("/proc/" + workerPid + "/cwd"),
        readFile("/proc/" + workerPid + "/cmdline", "utf8"),
        readFile("/proc/" + workerPid + "/cgroup", "utf8"),
        lstat("/proc/" + workerPid),
        trustedBytes(cwd + "/.disdex-release-sha", 0),
    ]);
    const p = Object.fromEntries(raw.split("\n").map(line => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]));
    const uptimeSeconds = Number(clock.split(" ")[0]);
    const startedUs = Number(p.ExecMainStartTimestampMonotonic);
    if (marker.trim() !== sha || p.ActiveState !== "active" || p.SubState !== "running" || p.User !== "deploy" ||
        p.WorkingDirectory !== cwd || units.split("\n").length !== 1 || units.split(/\s+/)[0] !== unit ||
        !/^[a-f0-9]{32}$/.test(p.InvocationID) || !p.ControlGroup?.endsWith("/" + unit) ||
        workerGroup.trim() !== "0::" + p.ControlGroup || worker.uid !== uid || workerDir !== cwd ||
        Number(/^PPid:\s+(\d+)$/m.exec(workerState)?.[1]) !== Number(p.MainPID) ||
        !workerCmd.split("\0").includes("scripts/disdex-quality102-causal-v1-live-runner.ts") ||
        !positive(uptimeSeconds) || !positive(startedUs) || startedUs / 1e6 > uptimeSeconds) return;
    return { signature: p.InvocationID + ":" + p.MainPID, startedAt: Math.floor(now - uptimeSeconds * 1_000 + startedUs / 1_000) };
}

/** Only the pinned, active Q102 unit can own the complete position and reduce-only STOP pair. */
export async function readIdleQ102Peer(input: Pick<ProofInput, "positions" | "orders" | "signedReadStartedAt">): Promise<IdleQ102Peer | undefined> {
    const uid = process.getuid?.();
    if (process.platform !== "linux" || !uid || !input.orders.some(order =>
        order.symbol === IDLE_Q102_PEER_SYMBOL && /^q102-stop-[a-f0-9]{22}$/.test(order.clientOrderId))) return;
    try {
        const read = () => Promise.all([trustedBytes(files.pins, 0), trustedBytes(files.state, uid), trustedBytes(files.tick, uid)]);
        const first = await read();
        const manifest = JSON.parse(first[0]);
        const state = JSON.parse(first[1]);
        const tick = JSON.parse(first[2]);
        const pin = manifest.runners?.[scope];
        const sha = pin?.sha;
        if (!["disdex-runner-pin-manifest/v1", "disdex-runner-pin-manifest/v2"].includes(manifest.schema) ||
            manifest.target !== "professional-dismanager.net" || typeof sha !== "string" || !SHA.test(sha) ||
            pin.serviceUnit !== unitFor(sha) || pin.releaseRoot !== rootFor(sha) ||
            !time(tick.mainPid)) return;
        const initial = await activeQ102(sha, tick.mainPid, uid, Date.now());
        if (!initial) return;
        const [second, verified] = await Promise.all([read(), activeQ102(sha, tick.mainPid, uid, Date.now())]);
        if (!verified || verified.signature !== initial.signature || first.some((v, i) => v !== second[i])) return;
        return proveIdleQ102Peer({ ...input, sha, tick, state, workerPid: tick.mainPid, serviceStartedAt: initial.startedAt, now: Date.now() });
    } catch {
        // A moving, inaccessible, or conflicting peer snapshot cannot prove ownership.
        return;
    }
}
