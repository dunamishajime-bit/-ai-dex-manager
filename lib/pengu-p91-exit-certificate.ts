import { createPublicKey, verify } from "node:crypto";
import { constants } from "node:fs";
import { lstat, open } from "node:fs/promises";

const ROOT = "/etc/disdex/stable4/pengu-p91";
const SCHEMA = "disdex-pengu-p91-exact-source-exit/v1";
const CONTRACT = "P91_BINANCE_H1_ASTER_CLOSED_M5_SHORT_V20_EXACT_PROTECTION";
const SHA = /^[0-9a-f]{40}$/;
const HASH = /^[0-9a-f]{64}$/;
const MAX_AGE = 7 * 86_400_000;
const trusted = new WeakSet<object>();

export type PenguP91ExitEvidence = {
    schema: typeof SCHEMA;
    contract: typeof CONTRACT;
    runtimeSha: string;
    proofSha256: string;
    issuedAt: number;
    expiresAt: number;
};
export type VerifiedPenguP91ExitEvidence = Readonly<PenguP91ExitEvidence>;

export function penguP91ExitEvidenceMessage(payload: PenguP91ExitEvidence) {
    return Buffer.from(JSON.stringify([payload.schema, payload.contract, payload.runtimeSha,
        payload.proofSha256, payload.issuedAt, payload.expiresAt]), "utf8");
}

export function verifyPenguP91ExitEvidence(raw: unknown, pem: string, expectedSha: string, now: number): VerifiedPenguP91ExitEvidence | undefined {
    try {
        if (!raw || typeof raw !== "object" || Array.isArray(raw) || !Number.isSafeInteger(now)) return;
        const input = raw as PenguP91ExitEvidence & { signature: string };
        const { schema, contract, runtimeSha, proofSha256, issuedAt, expiresAt, signature } = input;
        if (Object.keys(input).length !== 7 || schema !== SCHEMA || contract !== CONTRACT
            || typeof runtimeSha !== "string" || !SHA.test(runtimeSha) || runtimeSha !== expectedSha
            || typeof proofSha256 !== "string" || !HASH.test(proofSha256) || /^0+$/.test(proofSha256)
            || !Number.isSafeInteger(issuedAt) || issuedAt <= 0 || issuedAt > now
            || !Number.isSafeInteger(expiresAt) || expiresAt <= now || expiresAt - issuedAt > MAX_AGE
            || typeof signature !== "string" || !/^[A-Za-z0-9+/]{86}==$/.test(signature)) return;
        const publicKey = createPublicKey(pem);
        const payload = { schema, contract, runtimeSha, proofSha256, issuedAt, expiresAt };
        const bytes = Buffer.from(signature, "base64");
        if (publicKey.asymmetricKeyType !== "ed25519" || bytes.toString("base64") !== signature
            || !verify(null, penguP91ExitEvidenceMessage(payload), publicKey, bytes)) return;
        const verified = Object.freeze(payload);
        trusted.add(verified);
        return verified;
    } catch { return; }
}

export function isVerifiedPenguP91ExitEvidence(proof: VerifiedPenguP91ExitEvidence | undefined, now: number) {
    return !!proof && trusted.has(proof) && Number.isSafeInteger(now) && proof.issuedAt <= now && now < proof.expiresAt;
}

async function readRootFile(path: string) {
    const f = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
        const before = await f.stat();
        if (!before.isFile() || before.uid !== 0 || (before.mode & 0o022) !== 0 || before.size <= 0 || before.size > 8192) throw Error("P91_ROOT_FILE_INVALID");
        const out = Buffer.alloc(8193);
        const { bytesRead } = await f.read(out, 0, out.length, 0);
        const after = await f.stat();
        if (bytesRead !== before.size || before.size !== after.size || before.mtimeMs !== after.mtimeMs || before.ctimeMs !== after.ctimeMs || (after.mode & 0o022) !== 0) throw Error("P91_ROOT_FILE_CHANGED");
        return out.subarray(0, bytesRead).toString("utf8");
    } finally { await f.close(); }
}

// The trusted key and receipt are installed only by the separate Root
// release flow. The runtime cannot create, approve, or sign a receipt.
export async function readPenguP91ExitEvidence(runtimeSha: string, now: () => number = Date.now) {
    if (!SHA.test(runtimeSha) || process.platform !== "linux") return;
    try {
        for (const path of ["/etc", "/etc/disdex", "/etc/disdex/stable4", ROOT]) {
            const d = await lstat(path);
            if (!d.isDirectory() || d.uid !== 0 || (d.mode & 0o022) !== 0) return;
        }
        const [pem, json] = await Promise.all([
            readRootFile(ROOT + "/issuer-ed25519.pub"),
            readRootFile(ROOT + "/" + runtimeSha + ".exit-certificate.json"),
        ]);
        return verifyPenguP91ExitEvidence(JSON.parse(json), pem, runtimeSha, now());
    } catch { return; }
}
