import {assertRootOwnedIdleR26OperationalCertificate} from "./idle-r26-operational-certificate";
/** R26 certificate verifier. It only verifies an already-issued Root-owned
 * certificate; it cannot issue a certificate or enable an order.
 */
import {open} from "node:fs/promises";
import {constants} from "node:fs";
import {createPublicKey, verify} from "node:crypto";
export const IDLE_R26_ENTRY_CERT_SCHEMA = "disdex-idle-r26-live-entry-certificate/v2" as const;
export const IDLE_R26_TRUSTED_ISSUER_PUBLIC_KEY = "/etc/disdex/attestation/idle-r26-issuer-ed25519.pem" as const;
/** Selection and authorization are separate.  A selected R26 release never
 * falls back to legacy entries when its independent certificate is absent. */
export function resolveIdleR26EntrySelection(input: { mode: "SHADOW" | "LIVE"; required: boolean; certifiedFlag: boolean }) {
  const selected = input.required || input.certifiedFlag;
  return {
    applyR26: input.mode !== "LIVE" || selected,
    requireCertificate: input.mode === "LIVE" && selected,
    held: input.mode === "LIVE" && selected && !input.certifiedFlag,
    allowIndependentRender: !selected,
  } as const;
}
export type IdleR26EntryCert = {
  schema: typeof IDLE_R26_ENTRY_CERT_SCHEMA; approvedSha: string; ownerAcknowledgement: string;
  policy: "IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL"; candidateRegenerated: 849; eligibleReference: 197;
  nativeMarketSourceParity: boolean; historicalDataCoverageVerified: boolean; fullAccount10And30BpsVerified: boolean;
  syntheticNativeReplayVerified: boolean; dd30AndStopProtectionVerified: boolean; rootReviewApproved: boolean;
  signedIssuerEvidenceSha256: string; signedAtEpochMs: number; expiresAtEpochMs: number; issuerSignatureBase64: string;
};
export function assertIdleR26EntryCertificate(raw: unknown, sha: string): IdleR26EntryCert {
  if (!raw || typeof raw !== "object" || !/^[a-f0-9]{40}$/.test(sha)) throw Error("IDLE_R26_CERT_INVALID");
  const cert = raw as Partial<IdleR26EntryCert>;
  if (cert.schema !== IDLE_R26_ENTRY_CERT_SCHEMA || cert.approvedSha !== sha || cert.ownerAcknowledgement !== "APPROVE_IDLE_R26_AT_EXACT_SHA"
    || cert.policy !== "IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL" || cert.candidateRegenerated !== 849 || cert.eligibleReference !== 197
    || cert.nativeMarketSourceParity !== true || cert.historicalDataCoverageVerified !== true || cert.fullAccount10And30BpsVerified !== true
    || cert.syntheticNativeReplayVerified !== true || cert.dd30AndStopProtectionVerified !== true || cert.rootReviewApproved !== true
    || typeof cert.signedIssuerEvidenceSha256 !== "string" || !/^[a-f0-9]{64}$/.test(cert.signedIssuerEvidenceSha256)
    || !Number.isSafeInteger(cert.signedAtEpochMs) || !Number.isSafeInteger(cert.expiresAtEpochMs) || typeof cert.issuerSignatureBase64 !== "string") throw Error("IDLE_R26_CERT_NOT_FORMALLY_PROVEN");
  return cert as IdleR26EntryCert;
}
export function idleR26CertificateSignedPayload(cert: IdleR26EntryCert): string {
  return "DISDEX_IDLE_R26_CERT_V2\n" + JSON.stringify([cert.schema, cert.approvedSha, cert.ownerAcknowledgement, cert.policy, cert.candidateRegenerated, cert.eligibleReference, cert.nativeMarketSourceParity, cert.historicalDataCoverageVerified, cert.fullAccount10And30BpsVerified, cert.syntheticNativeReplayVerified, cert.dd30AndStopProtectionVerified, cert.rootReviewApproved, cert.signedIssuerEvidenceSha256, cert.signedAtEpochMs, cert.expiresAtEpochMs]);
}
export function verifyIdleR26IssuerSignature(cert: IdleR26EntryCert, publicKeyPem: string, nowMs = Date.now()): void {
  assertIdleR26EntryCertificate(cert, cert.approvedSha);
  if (!Number.isSafeInteger(nowMs) || cert.signedAtEpochMs > nowMs || cert.expiresAtEpochMs <= nowMs || cert.expiresAtEpochMs <= cert.signedAtEpochMs || cert.expiresAtEpochMs - cert.signedAtEpochMs > 90 * 86_400_000) throw Error("IDLE_R26_CERT_EXPIRED_OR_FUTURE");
  let publicKey; try { publicKey = createPublicKey(publicKeyPem); } catch { throw Error("IDLE_R26_ISSUER_KEY_INVALID"); }
  if (publicKey.asymmetricKeyType !== "ed25519") throw Error("IDLE_R26_ISSUER_KEY_NOT_ED25519");
  const signature = Buffer.from(cert.issuerSignatureBase64, "base64");
  if (signature.length !== 64 || signature.toString("base64") !== cert.issuerSignatureBase64 || !verify(null, Buffer.from(idleR26CertificateSignedPayload(cert), "utf8"), publicKey, signature)) throw Error("IDLE_R26_ISSUER_SIGNATURE_INVALID");
}
async function readRootOwned(path: string): Promise<string> {
  const handle = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW);
  try { const stat = await handle.stat(); if (!stat.isFile() || stat.uid !== 0 || stat.gid !== 0 || (stat.mode & 0o022) !== 0 || stat.size <= 0 || stat.size > 65_536) throw Error("IDLE_R26_CERT_NOT_ROOT_OWNED"); return await handle.readFile({encoding: "utf8"}); } finally { await handle.close(); }
}
export async function assertRootOwnedIdleR26EntryCertificate(path: string, sha: string, options: {contract?: "OPERATIONAL_V3";releaseRoot?:string;planSha256?:string;goalId?:string} = {}): Promise<void> {
  if(options.contract==="OPERATIONAL_V3"){
    await assertRootOwnedIdleR26OperationalCertificate(path,{runtimeSha:sha,planSha256:options.planSha256||"",goalId:options.goalId||""},options.releaseRoot||"");
    return;
  }
  if (process.platform !== "linux") throw Error("IDLE_R26_CERT_LINUX_ROOT_ONLY");
  const cert = assertIdleR26EntryCertificate(JSON.parse(await readRootOwned(path)), sha);
  verifyIdleR26IssuerSignature(cert, await readRootOwned(IDLE_R26_TRUSTED_ISSUER_PUBLIC_KEY));
}

