import { randomUUID } from "node:crypto";
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { QAON7_H, QAON7_M5, QAON7_POLICY } from "./disdex-q102-qaon7-observation";

export interface Qaon7Lifecycle {
    clientOrderId: string;
    referenceTs: number;
    filledAt: number;
    lastConfirmed5mTs?: number;
}

export interface Qaon7LifecycleStore {
    load(): Promise<Qaon7Lifecycle | undefined>;
    save(state: Qaon7Lifecycle): Promise<void>;
}

function validate(state: Qaon7Lifecycle): Qaon7Lifecycle {
    if (!state || Object.keys(state).some(key => !["clientOrderId", "referenceTs", "filledAt", "lastConfirmed5mTs"].includes(key))
        || typeof state.clientOrderId !== "string" || !state.clientOrderId.startsWith("q102v1-")
        || !Number.isSafeInteger(state.referenceTs) || state.referenceTs <= 0
        || (state.referenceTs - QAON7_H) % (6 * QAON7_H) !== 0
        || !Number.isSafeInteger(state.filledAt) || state.filledAt < state.referenceTs
        || (state.lastConfirmed5mTs !== undefined && (
            !Number.isSafeInteger(state.lastConfirmed5mTs) || state.lastConfirmed5mTs % QAON7_M5 !== 0
            || state.lastConfirmed5mTs < state.filledAt
            || state.lastConfirmed5mTs >= state.referenceTs + QAON7_POLICY.holdHours * QAON7_H))) {
        throw new Error("QAON7_LIFECYCLE_STATE_INVALID");
    }
    return state;
}

/** Keep QAON7 clocks outside the Q102 state schema that existing peers read. */
export class FileQaon7LifecycleStore implements Qaon7LifecycleStore {
    constructor(private readonly path: string) {}

    async load(): Promise<Qaon7Lifecycle | undefined> {
        const payload = JSON.parse(await readFile(this.path, "utf8")) as { version: number; lifecycle: Qaon7Lifecycle | null };
        if (payload.version !== 1) throw new Error("QAON7_LIFECYCLE_STATE_VERSION_INVALID");
        return payload.lifecycle === null ? undefined : validate(payload.lifecycle);
    }

    async save(lifecycle: Qaon7Lifecycle): Promise<void> {
        const temporary = this.path + "." + randomUUID() + ".tmp";
        await mkdir(dirname(this.path), { recursive: true });
        await writeFile(temporary, JSON.stringify({ version: 1, lifecycle: validate(lifecycle) }) + "\n", { flag: "wx", mode: 0o600 });
        await rename(temporary, this.path);
    }
}
