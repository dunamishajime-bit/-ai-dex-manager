/** H48 quantity and cumulative-DD candidate contract.
 * This is an observation/replay boundary. It deliberately never submits an
 * order, issues a permit, or treats an offline receipt as live authorization.
 */
import {evaluateRunnerDdEntry, RUNNER_DD_IDS, type RunnerDdState} from "./disdex-runner-cumulative-dd";

export const H48_HARD_POLICY = Object.freeze({
  route: "HYPE_TREND_LONG",
  symbol: "HYPEUSDT",
  grossCap: 1.5,
  holdHours: 48,
  residentStopPct: 8,
  residentStopRequired: true,
  residentTpEnabled: false,
  orderAuthority: false as const,
});
const SHA = /^[a-f0-9]{40}$/;
const SHA256 = /^[a-f0-9]{64}$/;
const positive = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value) && value > 0;
const equal = (a: number, b: number) => Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= Math.max(1e-9, 1e-10 * Math.max(Math.abs(a), Math.abs(b)));

export type NormalizedOrderQuantity = Readonly<{
  symbol: string; quantity: number; quantityText: string; stepSize: number; minQuantity: number; maxQuantity: number; minNotional: number; notional: number;
}>;
export type H48EntryBoundary = Readonly<{openTs: number; open: number; observedAt: number}>;
export type H48SizingContext = Readonly<{sourceSha: string; planSha256: string; now: number; entry: H48EntryBoundary}>;
export type H48SizingDdReceipt = Readonly<{
  schema: "H48_SIZING_DD_CANDIDATE_V1"; scope: "HYPE_TREND_LONG"; accountScope: "ASTER_FUTURES";
  sourceSha: string; planSha256: string; entryTs: number; issuedAt: number; expiresAt: number; proofId: string; policyDigest: string;
  evidenceStatus: "OFFLINE_RECONCILED" | "SIGNED_ROOT_EVIDENCE";
  dd: RunnerDdState; targetGross: number; equityUsd: number; walletBalanceUsd: number; referencePrice: number;
  accountObservedAt: number; normalized: NormalizedOrderQuantity; riskSnapshotDigest: string;
}>;
export type H48SizingDdVerifier = Readonly<{assertVerified(receipt: H48SizingDdReceipt, context: H48SizingContext): Promise<void>}>;
export type H48SizingDecision = Readonly<
  | {status: "BLOCKED"; reason: string; orderAuthority: false; runnerMaxDd?: number}
  | {status: "CANDIDATE_ENTRY_READY_NOT_AUTHORIZED"; quantity: number; notionalUsd: number; targetGross: number; runnerMaxDd: number; orderAuthority: false}
>;
const blocked = (reason: string, runnerMaxDd?: number): H48SizingDecision => ({status: "BLOCKED", reason, orderAuthority: false, runnerMaxDd});
const fresh = (timestamp: number, now: number, maxAge: number) => Number.isSafeInteger(timestamp) && timestamp > 0 && timestamp <= now && now - timestamp <= maxAge;

export async function evaluateH48SizingDdCandidate(context: H48SizingContext, receipt: H48SizingDdReceipt | undefined, verifier?: H48SizingDdVerifier, mode: "OFFLINE_REPLAY" | "LIVE" = "OFFLINE_REPLAY"): Promise<H48SizingDecision> {
  try {
    if (!receipt) return blocked("VERIFIED_SIZING_DD_RECEIPT_REQUIRED");
    const now = context.now;
    if (!Number.isSafeInteger(now) || now <= 0 || !SHA.test(context.sourceSha) || !SHA256.test(context.planSha256)
      || receipt.schema !== "H48_SIZING_DD_CANDIDATE_V1" || receipt.scope !== H48_HARD_POLICY.route || receipt.accountScope !== "ASTER_FUTURES"
      || receipt.sourceSha !== context.sourceSha || receipt.planSha256 !== context.planSha256 || receipt.entryTs !== context.entry.openTs
      || !fresh(receipt.issuedAt, now, 30_000) || !Number.isSafeInteger(receipt.expiresAt) || receipt.expiresAt <= now || receipt.expiresAt - receipt.issuedAt > 30_000
      || !fresh(receipt.accountObservedAt, now, 30_000) || !fresh(context.entry.observedAt, now, 30_000)
      || !SHA256.test(receipt.policyDigest) || !SHA256.test(receipt.riskSnapshotDigest) || !receipt.proofId
      || !positive(receipt.referencePrice) || receipt.referencePrice !== context.entry.open
      || !positive(receipt.targetGross) || receipt.targetGross > H48_HARD_POLICY.grossCap
      || !positive(receipt.equityUsd) || !positive(receipt.walletBalanceUsd)) return blocked("SIZING_RECEIPT_SCOPE_CLOCK_OR_PIN_INVALID");
    if (mode === "LIVE" && (!verifier || receipt.evidenceStatus !== "SIGNED_ROOT_EVIDENCE")) return blocked("SIZING_DD_AUTHENTICITY_OR_CONTINUITY_UNVERIFIED");
    if (verifier) {
      try { await verifier.assertVerified(structuredClone(receipt), structuredClone(context)); } catch { return blocked("SIZING_DD_AUTHENTICITY_OR_CONTINUITY_UNVERIFIED"); }
    }
    if (!receipt.dd || receipt.dd.proofId !== receipt.proofId || !equal(receipt.dd.accountEquityUsd, receipt.equityUsd)
      || Object.keys(receipt.dd.netMtmPnlUsd).length !== RUNNER_DD_IDS.length || RUNNER_DD_IDS.some(id => !Number.isFinite(receipt.dd.netMtmPnlUsd[id]))) return blocked("DD_ACCOUNT_OR_LEDGER_BINDING_INVALID");
    const dd = evaluateRunnerDdEntry(receipt.dd, "HYPE", now, context.sourceSha);
    if (dd.status !== "ENTRY_ALLOWED_BY_THIS_DD_ONLY") return blocked(dd.reason, dd.runnerMaxDd);
    const normalized = receipt.normalized;
    if (!normalized || normalized.symbol !== H48_HARD_POLICY.symbol || ![normalized.quantity, normalized.stepSize, normalized.maxQuantity, normalized.notional].every(positive)
      || !Number.isFinite(normalized.minQuantity) || normalized.minQuantity < 0 || normalized.minQuantity > normalized.maxQuantity
      || !Number.isFinite(normalized.minNotional) || normalized.minNotional < 0 || !normalized.quantityText.trim() || !equal(Number(normalized.quantityText), normalized.quantity)) return blocked("NORMALIZED_FILTER_INVALID", dd.runnerMaxDd);
    const decimals = normalized.stepSize.toString().toLowerCase().includes("e-") ? Number(normalized.stepSize.toString().toLowerCase().split("e-")[1]) : (normalized.stepSize.toString().split(".")[1]?.length ?? 0);
    const scale = 10 ** Math.min(12, decimals), raw = receipt.targetGross * receipt.equityUsd / receipt.referencePrice, bound = Math.min(raw, normalized.maxQuantity);
    const integerValue = Math.floor(bound * scale + 1e-9), integerStep = Math.max(1, Math.round(normalized.stepSize * scale));
    if (!Number.isSafeInteger(integerValue) || !Number.isSafeInteger(integerStep)) return blocked("NORMALIZED_FILTER_INVALID", dd.runnerMaxDd);
    const expected = Math.floor(integerValue / integerStep) * integerStep / scale;
    if (!equal(normalized.quantity, expected) || normalized.quantity > bound + 1e-9 || normalized.quantity < normalized.minQuantity
      || !equal(normalized.notional, normalized.quantity * receipt.referencePrice) || normalized.notional + 1e-9 < normalized.minNotional) return blocked("QUANTITY_NOTIONAL_OR_STEP_MISMATCH", dd.runnerMaxDd);
    if (normalized.notional / receipt.equityUsd > H48_HARD_POLICY.grossCap + 1e-12 || normalized.notional / receipt.walletBalanceUsd > H48_HARD_POLICY.grossCap + 1e-12) return blocked("HYPE_EQUITY_OR_WALLET_CAP", dd.runnerMaxDd);
    return {status: "CANDIDATE_ENTRY_READY_NOT_AUTHORIZED", quantity: normalized.quantity, notionalUsd: normalized.notional, targetGross: receipt.targetGross, runnerMaxDd: dd.runnerMaxDd ?? 0, orderAuthority: false};
  } catch { return blocked("SIZING_DD_EVIDENCE_INVALID"); }
}

