import { AsyncLocalStorage } from "node:async_hooks";

export type PenguP91OutboundCheck = { id: string; valid: () => Promise<boolean> };
type Context = PenguP91OutboundCheck & { forwarded: boolean };

/** Only raised before the raw transport is invoked for this scoped entry. */
export class PenguP91OutboundEntryBlocked extends Error {
    constructor() { super("P91_OUTBOUND_ENTRY_BLOCKED"); }
}

export function createPenguP91OutboundGuard(transport: typeof fetch = fetch) {
    const context = new AsyncLocalStorage<Context>();
    const guarded: typeof fetch = async (input, init) => {
        const scope = context.getStore();
        const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
        if (!scope || method === "GET" || method === "HEAD") return transport(input, init);
        // After any transport call, never emit a "not sent" error for this scope.
        if (scope.forwarded) throw new Error("P91_OUTBOUND_SECOND_MUTATION_FORBIDDEN");
        const url = new URL(input instanceof Request ? input.url : String(input));
        const fields = typeof init?.body === "string" ? new URLSearchParams(init.body) : undefined;
        const exact = (k: string, v: string) => fields?.getAll(k).length === 1 && fields.get(k) === v;
        if (method !== "POST" || url.pathname !== "/fapi/v3/order" || url.search
            || !exact("symbol", "PENGUUSDT") || !exact("side", "SELL") || !exact("type", "MARKET")
            || !exact("reduceOnly", "false") || !exact("newClientOrderId", scope.id)
            || !await scope.valid().catch(() => false) || init?.signal?.aborted) {
            throw new PenguP91OutboundEntryBlocked();
        }
        scope.forwarded = true;
        return transport(input, init);
    };
    return { fetch: guarded,
        run<T>(check: PenguP91OutboundCheck, task: () => Promise<T>) {
            return context.run({ ...check, forwarded: false }, task);
        },
    };
}
