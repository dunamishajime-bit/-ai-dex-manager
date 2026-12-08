import { chmod, chown, lstat, mkdir, readFile, rename, rm, stat, writeFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { dirname, join, resolve } from "node:path";
import { asterQueueHorizonMs, planAsterRateSlot, type AsterRatePriority } from "./disdex-aster-rate-budget-policy";

export const ASTER_GLOBAL_RATE_BUDGET_SCHEMA = "disdex-aster-rate-budget/v1";

export type AsterGlobalRateSlotOptions = {
  path: string;
  minIntervalMs: number;
  maxQueueMs: number;
  weight?: number;
  nowMs?: number;
  priority?: AsterRatePriority;
  reserveSafetyCapacity?: boolean;
};

type BudgetState = {
  schema: typeof ASTER_GLOBAL_RATE_BUDGET_SCHEMA;
  nextAllowedAt: number;
  updatedAt: number;
  pid: number;
  cooldownUntil?: number;
  lastRateLimitStatus?: number;
  lastPriority?: AsterRatePriority;
};

const sleep = (ms: number) => new Promise<void>((resolveSleep) => setTimeout(resolveSleep, ms));
const errorCode = (error: unknown) => error && typeof error === "object" && "code" in error ? String((error as { code?: unknown }).code || "") : "";
const transientLockRace = (error: unknown) => ["ENOENT", "ENOTEMPTY", "EPERM", "EBUSY"].includes(errorCode(error));
const LOCK_OWNER_SCHEMA = "disdex-aster-rate-budget-lock/v1";
const LOCK_RECOVERY_GRACE_MS = 5_000;
type BudgetLockOwner = {
  schema: typeof LOCK_OWNER_SCHEMA;
  pid: number;
  createdAt: number;
  token: string;
  processStartTicks?: string;
};

function validLockOwner(value: unknown): value is BudgetLockOwner {
  if (!value || typeof value !== "object") return false;
  const owner = value as Partial<BudgetLockOwner>;
  const pid = owner.pid;
  const createdAt = owner.createdAt;
  return owner.schema === LOCK_OWNER_SCHEMA
    && typeof pid === "number" && Number.isInteger(pid) && pid > 0
    && typeof createdAt === "number" && Number.isFinite(createdAt) && createdAt > 0
    && typeof owner.token === "string" && owner.token.length > 0
    && (owner.processStartTicks === undefined
      || (typeof owner.processStartTicks === "string" && /^\d+$/.test(owner.processStartTicks)));
}

async function readLockOwner(lockPath: string): Promise<BudgetLockOwner | undefined> {
  try {
    const parsed = JSON.parse(await readFile(join(lockPath, "owner.json"), "utf8")) as unknown;
    return validLockOwner(parsed) ? parsed : undefined;
  } catch (error) {
    if (errorCode(error) === "ENOENT") return undefined;
    return undefined;
  }
}

function processAlive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return errorCode(error) === "EPERM";
  }
}

async function processStartTicks(pid: number): Promise<string | undefined> {
  if (process.platform !== "linux") return undefined;
  try {
    const raw = await readFile(`/proc/${pid}/stat`, "utf8");
    const closeParen = raw.lastIndexOf(")");
    if (closeParen < 0) return undefined;
    const fields = raw.slice(closeParen + 1).trim().split(/\s+/);
    const value = fields[19];
    return value && /^\d+$/.test(value) ? value : undefined;
  } catch {
    return undefined;
  }
}

async function newLockOwner(): Promise<BudgetLockOwner> {
  const startTicks = await processStartTicks(process.pid);
  return {
    schema: LOCK_OWNER_SCHEMA,
    pid: process.pid,
    createdAt: Date.now(),
    token: randomUUID(),
    ...(startTicks ? { processStartTicks: startTicks } : {}),
  };
}

async function lockIsStale(lockPath: string, trustFreshGeneration = false): Promise<boolean> {
  // Recovery mutexes are deliberately short-lived.  While one is fresh, trust
  // that generation without repeatedly opening owner.json; on Windows that
  // thundering herd can prevent the owner from renaming/releasing the mutex.
  // The primary budget lock does NOT use this shortcut because it must detect
  // PID reuse immediately via processStartTicks, even on a freshly created
  // lock directory.
  if (trustFreshGeneration) {
    try {
      const metadata = await stat(lockPath);
      if (Date.now() - metadata.mtimeMs <= LOCK_RECOVERY_GRACE_MS) return false;
    } catch (error) {
      // An absent generation was released; retry mkdir. Treating absence as
      // stale can rename a different live generation created before eviction.
      return false;
    }
  }

  const owner = await readLockOwner(lockPath);
  if (owner) {
    if (!processAlive(owner.pid)) return true;
    if (owner.processStartTicks) {
      const currentStartTicks = await processStartTicks(owner.pid);
      if (currentStartTicks && currentStartTicks !== owner.processStartTicks) return true;
    }
    return false;
  }
  try {
    const metadata = await stat(lockPath);
    return Date.now() - metadata.mtimeMs > LOCK_RECOVERY_GRACE_MS;
  } catch (error) {
    return false;
  }
}

async function acquireLockGenerationMutex(lockPath: string, deadline: number): Promise<{ path: string; owner: BudgetLockOwner }> {
  const recoveryPath = `${lockPath}.recovery`;
  const owner = await newLockOwner();
  while (true) {
    try {
      await mkdir(recoveryPath, { mode: 0o700 });
      try {
        await writeLockOwner(recoveryPath, owner);
        return { path: recoveryPath, owner };
      } catch (error) {
        await rm(recoveryPath, { recursive: true, force: true }).catch(() => undefined);
        if (!transientLockRace(error)) throw error;
      }
    } catch (error) {
      if (errorCode(error) !== "EEXIST" && !transientLockRace(error)) throw error;
      if (errorCode(error) === "EEXIST" && await lockIsStale(recoveryPath, true)) {
        try {
          await rm(recoveryPath, { recursive: true, force: true });
          continue;
        } catch (recoveryError) {
          if (!transientLockRace(recoveryError)) throw recoveryError;
        }
      }
    }
    if (Date.now() >= deadline) throw new Error("ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT");
    await sleep(5);
  }
}

async function releaseLockGenerationMutex(
  recovery: { path: string; owner: BudgetLockOwner },
): Promise<void> {
  const current = await readLockOwner(recovery.path);
  if (!current || current.token !== recovery.owner.token) return;
  const releasedPath = `${recovery.path}.released.${recovery.owner.token}`;
  const releaseDeadline = Date.now() + 5_000;
  while (true) {
    try {
      await rename(recovery.path, releasedPath);
      break;
    } catch (error) {
      if (errorCode(error) === "ENOENT") return;
      if (!transientLockRace(error) || Date.now() >= releaseDeadline) {
        throw new Error("ASTER_GLOBAL_RATE_BUDGET_RECOVERY_LOCK_RELEASE_FAILED");
      }
      await sleep(5);
    }
  }
  await rm(releasedPath, { recursive: true, force: true });
}

async function writeLockOwner(lockPath: string, owner: BudgetLockOwner) {
  await writeFile(join(lockPath, "owner.json"), `${JSON.stringify(owner)}\n`, { encoding: "utf8", mode: 0o600 });
}

async function readBudget(path: string): Promise<Partial<BudgetState>> {
  try {
    return JSON.parse(await readFile(path, "utf8")) as Partial<BudgetState>;
  } catch (error) {
    if (errorCode(error) === "ENOENT") return {};
    throw error;
  }
}
async function atomicWriteBudget(path: string, state: BudgetState) {
  const temporary = `${path}.${randomUUID()}.tmp`;
  try {
    await writeFile(temporary, `${JSON.stringify(state, null, 2)}\n`, { encoding: "utf8", mode: 0o660, flag: "wx" });
    // Root-owned diagnostics/recovery helpers must never steal the shared
    // rate-budget file from deploy-owned trading daemons via atomic rename.
    // When running as root, inherit the parent directory ownership before the
    // rename. Normal deploy-owned writers already create the temp file with
    // the correct uid/gid and do not need chown privileges.
    if (process.platform !== "win32" && typeof process.geteuid === "function" && process.geteuid() === 0) {
      const parent = await stat(dirname(path));
      await chown(temporary, parent.uid, parent.gid);
    }
    await rename(temporary, path);
    await chmod(path, 0o660);
  } finally {
    await rm(temporary, { force: true }).catch(() => undefined);
  }
}

async function acquireBudgetLock(lockPath: string, maxQueueMs: number): Promise<BudgetLockOwner> {
  const deadline = Date.now() + maxQueueMs;
  const owner = await newLockOwner();
  while (true) {
    try {
      await mkdir(lockPath, { mode: 0o700 });
      while (true) {
        try {
          await writeLockOwner(lockPath, owner);
          return owner;
        } catch (error) {
          if (!transientLockRace(error)) {
            await rm(lockPath, { recursive: true, force: true }).catch(() => undefined);
            throw error;
          }
          if (errorCode(error) === "ENOENT") break;
          if (Date.now() >= deadline) throw new Error("ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT");
          await sleep(5);
        }
      }
    } catch (error) {
      if (errorCode(error) !== "EEXIST" && !transientLockRace(error)) throw error;
      const trustFreshBudgetLock = process.platform === "win32";
      if (errorCode(error) === "EEXIST" && await lockIsStale(lockPath, trustFreshBudgetLock)) {
        const recovery = await acquireLockGenerationMutex(lockPath, deadline);
        try {
          if (await lockIsStale(lockPath, trustFreshBudgetLock)) {
            const stalePath = `${lockPath}.stale.${randomUUID()}`;
            try {
              await rename(lockPath, stalePath);
              await rm(stalePath, { recursive: true, force: true });
            } catch (recoveryError) {
              if (errorCode(recoveryError) !== "ENOENT" && !transientLockRace(recoveryError)) throw recoveryError;
            }
          }
        } finally {
          await releaseLockGenerationMutex(recovery);
        }
        continue;
      }
    }
    if (Date.now() >= deadline) throw new Error("ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT");
    await sleep(5);
  }
}

async function releaseBudgetLock(lockPath: string, owner: BudgetLockOwner) {
  const current = await readLockOwner(lockPath);
  if (!current || current.token !== owner.token) return;
  const releasedPath = `${lockPath}.released.${owner.token}`;
  const deadline = Date.now() + 5_000;
  while (true) {
    try {
      await rename(lockPath, releasedPath);
      break;
    } catch (error) {
      if (errorCode(error) === "ENOENT") return;
      if (!transientLockRace(error) || Date.now() >= deadline) {
        throw new Error("ASTER_GLOBAL_RATE_BUDGET_LOCK_RELEASE_FAILED");
      }
      await sleep(5);
    }
  }
  await rm(releasedPath, { recursive: true, force: true });
}

// A root-owned, read-through switch gives direct clients and the V4 broker
// the same decision without restarting any runner. Missing means legacy mode.
export const ASTER_SAFETY_RESERVATION_SWITCH = "/etc/disdex/aster-reserve-safety-capacity";

export async function asterSafetyCapacityReserved(): Promise<boolean> {
  try {
    const mode = await lstat(ASTER_SAFETY_RESERVATION_SWITCH);
    return mode.isFile() && mode.uid === 0 && (mode.mode & 0o022) === 0 && mode.size <= 16
      && (await readFile(ASTER_SAFETY_RESERVATION_SWITCH, "utf8")).trim() === "enabled";
  } catch {
    return false;
  }
}

export async function withAsterFileLock<T>(filePath: string, timeoutMs: number, run: () => Promise<T>): Promise<T> {
  const lockPath = resolve(filePath) + ".lock";
  const owner = await acquireBudgetLock(lockPath, timeoutMs);
  try {
    return await run();
  } finally {
    await releaseBudgetLock(lockPath, owner);
  }
}

export async function reserveAsterGlobalRateSlot(options: AsterGlobalRateSlotOptions) {
  const path = resolve(options.path);
  const lockPath = `${path}.lock`;
  if (!Number.isFinite(options.minIntervalMs) || !Number.isFinite(options.maxQueueMs)
      || (options.weight !== undefined && !Number.isFinite(options.weight))
      || (options.nowMs !== undefined && !Number.isFinite(options.nowMs))) {
    throw new Error("ASTER_GLOBAL_RATE_BUDGET_CONFIG_INVALID");
  }
  const minIntervalMs = Math.max(1, Math.min(1_000, Math.floor(options.minIntervalMs)));
  const maxQueueMs = Math.max(minIntervalMs, Math.min(30_000, Math.floor(options.maxQueueMs)));
  const weight = Math.max(1, Math.min(100, Math.floor(options.weight ?? 1)));
  const priority:AsterRatePriority = options.priority ?? "RISK_READ";
  if (!(["PROTECTIVE","RECONCILIATION","RISK_READ","MARKET_DATA","NEW_EXPOSURE"] as string[]).includes(priority))
    throw new Error("ASTER_GLOBAL_RATE_BUDGET_CONFIG_INVALID");
  const reserved = options.reserveSafetyCapacity ?? await asterSafetyCapacityReserved();
  const queueMs = asterQueueHorizonMs(maxQueueMs, minIntervalMs * weight, priority, reserved);
  await mkdir(dirname(path), { recursive: true, mode: 0o700 });
  const owner = await acquireBudgetLock(lockPath, queueMs);
  try {
    const current = await readBudget(path);
    if (Object.keys(current).length > 0 && current.schema !== ASTER_GLOBAL_RATE_BUDGET_SCHEMA) {
      throw new Error("ASTER_GLOBAL_RATE_BUDGET_MALFORMED");
    }
    const now = Number.isFinite(options.nowMs) ? Number(options.nowMs) : Date.now();
    const nextAllowedAt = Number(current.nextAllowedAt || 0);
    if (!Number.isFinite(nextAllowedAt) || nextAllowedAt < 0) throw new Error("ASTER_GLOBAL_RATE_BUDGET_MALFORMED");
    const slot = planAsterRateSlot(now, nextAllowedAt, minIntervalMs * weight, queueMs);
    const state: BudgetState = {
      schema: ASTER_GLOBAL_RATE_BUDGET_SCHEMA,
      nextAllowedAt: slot.nextAllowedAt,
      updatedAt: now,
      pid: process.pid,
      lastPriority: priority,
    };
    await atomicWriteBudget(path, state);
    return slot;
  } finally {
    await releaseBudgetLock(lockPath, owner);
  }
}

export async function deferAsterGlobalRateBudget(options: { path: string; cooldownMs: number; status: 418 | 429; nowMs?: number }) {
  if (!Number.isFinite(options.cooldownMs) || options.cooldownMs < 0 || (options.nowMs !== undefined && !Number.isFinite(options.nowMs))) throw new Error("ASTER_GLOBAL_RATE_BUDGET_CONFIG_INVALID");
  const path = resolve(options.path); const lockPath = `${path}.lock`; const now = options.nowMs ?? Date.now();
  await mkdir(dirname(path), { recursive: true, mode: 0o700 });
  const owner = await acquireBudgetLock(lockPath, 2_000);
  try {
    const current = await readBudget(path);
    if (Object.keys(current).length > 0 && current.schema !== ASTER_GLOBAL_RATE_BUDGET_SCHEMA) throw new Error("ASTER_GLOBAL_RATE_BUDGET_MALFORMED");
    const existing = Number(current.nextAllowedAt || 0);
    if (!Number.isFinite(existing) || existing < 0) throw new Error("ASTER_GLOBAL_RATE_BUDGET_MALFORMED");
    const cooldownUntil = Math.max(existing, now + Math.floor(options.cooldownMs));
    await atomicWriteBudget(path, { schema: ASTER_GLOBAL_RATE_BUDGET_SCHEMA, nextAllowedAt: cooldownUntil, updatedAt: now, pid: process.pid, cooldownUntil, lastRateLimitStatus: options.status });
    return { cooldownUntil };
  } finally { await releaseBudgetLock(lockPath, owner); }
}

export async function waitForAsterGlobalRateSlot(weight = 1, priority:AsterRatePriority="RISK_READ") {
  const reserved = await asterSafetyCapacityReserved();
  const configured = process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH?.trim();
  const path = configured || (reserved && process.env.DISDEX_ASTER_SAFETY_BUDGET_MEMBER === "true"
    ? "/var/lib/disdex/shared/aster-rate-budget.json" : undefined);
  if (!path) return;
  const minIntervalMs = Number(process.env.DISDEX_ASTER_GLOBAL_MIN_INTERVAL_MS || 50);
  const maxQueueMs = Number(process.env.DISDEX_ASTER_GLOBAL_MAX_QUEUE_MS || 5_000);
  const effectivePriority = reserved && priority === "RECONCILIATION"
    && process.env.DISDEX_ASTER_BACKGROUND_HISTORY === "true" ? "MARKET_DATA" : priority;
  const slot = await reserveAsterGlobalRateSlot({
    path, minIntervalMs, maxQueueMs, weight, priority: effectivePriority, reserveSafetyCapacity: reserved,
  });
  if (slot.waitMs > 0) await sleep(slot.waitMs);
  return path;
}
