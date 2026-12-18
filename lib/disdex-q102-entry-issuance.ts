import { constants } from "node:fs";
import { link, lstat, mkdir, open, unlink } from "node:fs/promises";
import { join, resolve } from "node:path";
import { randomUUID } from "node:crypto";
import type { AccountLockDocument } from "./disdex-account-order-lock";
import type { Quality102CausalV1PendingOrder } from "./disdex-quality102-causal-v1-state";
import { matchesPendingExposureIdentity, pendingExposurePath, readPendingExposureRegistry,
    type PendingExposureIdentity } from "./disdex-pending-exposure-registry";

const OWNER = "QUALITY102_CAUSAL_V1";
const SCHEMA = "disdex-q102-entry-issuance/v1";
const SHA = /^[a-f0-9]{40}$/;
const RESERVATION = /^[a-f0-9]{24}$/;

interface EntryIssuance {
    schema: typeof SCHEMA;
    reservation: PendingExposureIdentity;
    issuer: { ownerId: string; leaseId: string; acquiredAt: number };
    clientOrderId: string;
    idempotencyKey: string;
    initialRequestAt: number;
    quantity: number;
}

async function syncDirectory(path: string) {
    if (process.platform === "win32") return;
    const dir = await open(path, constants.O_RDONLY | constants.O_DIRECTORY);
    try { await dir.sync(); } finally { await dir.close(); }
}

async function readRecord(path: string): Promise<EntryIssuance | undefined> {
    const file = await open(path, constants.O_RDONLY | (constants.O_NOFOLLOW || 0))
        .catch((error: NodeJS.ErrnoException) => {
            if (error.code === "ENOENT") return undefined;
            throw error;
        });
    if (!file) return undefined;
    try {
        const info = await file.stat();
        const linkInfo = await lstat(path);
        if (!info.isFile() || linkInfo.isSymbolicLink() || info.dev !== linkInfo.dev || info.ino !== linkInfo.ino
            || info.size > 8192 || (process.platform !== "win32" && ((info.mode & 0o077) !== 0 || info.uid !== process.getuid?.()))) {
            throw new Error("Q102_ENTRY_ISSUANCE_FILE_UNTRUSTED");
        }
        const record = JSON.parse(await file.readFile("utf8")) as EntryIssuance;
        if (record?.schema !== SCHEMA || !RESERVATION.test(record.reservation?.reservationId)
            || record.reservation.strategyId !== OWNER || record.reservation.sleeve !== "CRYPTO"
            || !SHA.test(record.reservation.runtimeSha ?? "") || !record.issuer?.ownerId?.startsWith(OWNER + ":")
            || !/^[a-f0-9-]{36}$/.test(record.issuer.leaseId) || !Number.isSafeInteger(record.issuer.acquiredAt)
            || !Number.isSafeInteger(record.reservation.createdAt)
            || record.reservation.createdAt < record.issuer.acquiredAt
            || !/^q102v1-entry-[a-f0-9]+$/.test(record.clientOrderId) || !/^[a-f0-9]{64}$/.test(record.idempotencyKey)
            || !Number.isSafeInteger(record.initialRequestAt) || record.initialRequestAt <= 0
            || record.initialRequestAt > record.reservation.createdAt || !Number.isFinite(record.quantity) || record.quantity <= 0) {
            throw new Error("Q102_ENTRY_ISSUANCE_INVALID");
        }
        return record;
    } finally { await file.close(); }
}

/** Called while Q102 owns the account lease. Shared registry rewrites cannot update this record. */
export class Q102EntryIssuanceJournal {
    private readonly directory: string;
    private readonly activeFile: string;

    constructor(statePath: string, private readonly pendingRegistryPath?: string) {
        this.directory = resolve(statePath, "..", "entry-issuance");
        this.activeFile = join(this.directory, "active.json");
    }

    async hasActive() {
        return !!await readRecord(this.activeFile);
    }

    async readFreshRegistry(now: number) {
        const registry = await readPendingExposureRegistry(pendingExposurePath(this.pendingRegistryPath), true);
        if (registry.accountScope !== "ASTER_FUTURES" || registry.updatedAt > now + 1000
            || now - registry.updatedAt > 900_000) throw new Error("Q102_SHARED_RESERVATIONS_STALE");
        return registry;
    }

    async begin(pending: Quality102CausalV1PendingOrder, lease: AccountLockDocument, runtimeSha: string, now: number) {
        const own = lease.reservations.find(row => row.reservationId === pending.reservationId);
        const side = pending.side === "BUY" ? "LONG" : "SHORT";
        if (!own || own.strategyId !== OWNER || own.status !== "RESERVED" || lease.accountScope !== "ASTER_FUTURES"
            || !lease.ownerId.startsWith(OWNER + ":") || lease.expiresAt <= now || pending.reduceOnly
            || own.symbol !== pending.symbol || own.side !== side || own.gross !== pending.targetGross || !SHA.test(runtimeSha)) {
            throw new Error("Q102_ENTRY_ISSUANCE_LOCK_MISMATCH");
        }
        const reservation = { reservationId: own.reservationId, strategyId: OWNER, sleeve: "CRYPTO", symbol: own.symbol,
            side, gross: own.gross, notionalUsd: own.notionalUsd, createdAt: own.createdAt, runtimeSha } satisfies PendingExposureIdentity;
        await this.assertSharedReservation(reservation, now, false);
        const record: EntryIssuance = {
            schema: SCHEMA, reservation, issuer: { ownerId: lease.ownerId, leaseId: lease.leaseId, acquiredAt: lease.acquiredAt },
            clientOrderId: pending.clientOrderId, idempotencyKey: pending.idempotencyKey, initialRequestAt: pending.createdAt,
            quantity: pending.quantity,
        };
        await mkdir(this.directory, { mode: 0o700, recursive: true });
        const candidate = join(this.directory, `.${randomUUID()}.tmp`);
        const file = await open(candidate, "wx", 0o600);
        try {
            try {
                await file.writeFile(JSON.stringify(record) + "\n");
                await file.sync();
            } finally { await file.close(); }
            await link(candidate, this.activeFile);
            await syncDirectory(this.directory);
        } finally { await unlink(candidate); }
        return this.requireOrder(pending, runtimeSha);
    }

    async requireOrder(pending: Quality102CausalV1PendingOrder, runtimeSha: string): Promise<PendingExposureIdentity> {
        const record = await readRecord(this.activeFile);
        if (!record || pending.reduceOnly || record.reservation.reservationId !== pending.reservationId
            || record.reservation.runtimeSha !== runtimeSha || record.initialRequestAt !== pending.createdAt
            || record.reservation.symbol !== pending.symbol || record.reservation.gross !== pending.targetGross
            || record.reservation.side !== (pending.side === "BUY" ? "LONG" : "SHORT")
            || record.clientOrderId !== pending.clientOrderId || record.idempotencyKey !== pending.idempotencyKey
            || record.quantity !== pending.quantity) {
            throw new Error("Q102_ISSUED_RESERVATION_ORDER_MISMATCH");
        }
        return record.reservation;
    }

    async assertSharedReservation(expected: PendingExposureIdentity, now: number, allowReleased: boolean) {
        const registry = await this.readFreshRegistry(now);
        const row = registry.entries.find(item => item.reservationId === expected.reservationId);
        if (!row || !matchesPendingExposureIdentity(row, expected) || (!allowReleased && row.status === "RELEASED")) {
            throw new Error("Q102_ISSUED_RESERVATION_SHARED_IDENTITY_MISMATCH");
        }
        return row.status;
    }

    async settle(pending: Quality102CausalV1PendingOrder, runtimeSha: string, now: number,
        release: (id: string, expected: PendingExposureIdentity) => Promise<void>) {
        const expected = await this.requireOrder(pending, runtimeSha);
        await this.assertSharedReservation(expected, now, true);
        await release(expected.reservationId, expected);
        if (await this.assertSharedReservation(expected, now, true) !== "RELEASED") {
            throw new Error("Q102_ISSUED_RESERVATION_RELEASE_NOT_VERIFIED");
        }
        const archive = join(this.directory, expected.reservationId + ".json");
        await link(this.activeFile, archive).catch(async (error: NodeJS.ErrnoException) => {
            if (error.code !== "EEXIST" || JSON.stringify(await readRecord(archive)) !== JSON.stringify(await readRecord(this.activeFile))) {
                throw error;
            }
        });
        await syncDirectory(this.directory);
        await unlink(this.activeFile);
        await syncDirectory(this.directory);
    }
}
