import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { AsterV3Client } from "../lib/aster-v3-client";
import { FileQuality102CausalV1StateStore } from "../lib/disdex-quality102-causal-v1-state";
import { prepareQ102ExternalClose } from "../lib/disdex-quality102-external-close";

// The protected Root caller captures stdout privately. This program has no write mode.
const STATE = "/var/lib/disdex/quality102-causal-v1/state.json";
const ALLOWED = new Set(["time", "order", "userTrades", "positionRisk", "openOrders"]);
const sha256 = (data: Buffer) => createHash("sha256").update(data).digest("hex");

async function main() {
    const [sourceSha, expectedStateSha256, expectedFillSha256] = process.argv.slice(2);
    if (!/^[a-f0-9]{40}$/.test(sourceSha ?? "") || !/^[a-f0-9]{64}$/.test(expectedStateSha256 ?? "")
        || !/^[a-f0-9]{64}$/.test(expectedFillSha256 ?? "")) throw new Error("Q102_EXTERNAL_CLOSE_PLAN_INVALID");
    const before = await readFile(STATE);
    if (before.length > 2_000_000 || sha256(before) !== expectedStateSha256) throw new Error("Q102_EXTERNAL_CLOSE_STATE_CHANGED");
    const client = new AsterV3Client({
        userAddress: process.env.ASTER_USER_ADDRESS,
        privateKey: process.env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,
        readOnlyRateLimitMaxRetries: 0,
        fetchImpl: (resource, init) => {
            const url = new URL(resource instanceof Request ? resource.url : String(resource));
            if ((init?.method ?? "GET") !== "GET" || init?.body || url.origin !== "https://fapi.asterdex.com"
                || !url.pathname.startsWith("/fapi/v3/") || !ALLOWED.has(url.pathname.slice(9))) {
                throw new Error("Q102_EXTERNAL_CLOSE_GET_ONLY");
            }
            return fetch(resource, { ...init, redirect: "error" });
        },
    });
    if (!client.hasTradingCredentials()) throw new Error("Q102_EXTERNAL_CLOSE_CREDENTIALS_REQUIRED");
    const state = await new FileQuality102CausalV1StateStore(STATE, "LIVE", sourceSha).load();
    const atMs = Date.now();
    const { proof, next } = await prepareQ102ExternalClose({ state, client, sourceSha, atMs, expectedFillSha256 });
    if (!(await readFile(STATE)).equals(before)) throw new Error("Q102_EXTERNAL_CLOSE_STATE_CHANGED");
    process.stdout.write(JSON.stringify({ proof, next, observedAt: atMs }));
}

main().catch((error: unknown) => {
    const reason = error instanceof Error ? error.message : "";
    console.error(/^(?:Q102_EXTERNAL_CLOSE_[A-Z_]+|ASTER_GLOBAL_RATE_BUDGET_[A-Z_]+(?::\d+)?)$/.test(reason)
        ? reason : "Q102_EXTERNAL_CLOSE_SIGNED_READ_FAILED");
    process.exitCode = 1;
});
