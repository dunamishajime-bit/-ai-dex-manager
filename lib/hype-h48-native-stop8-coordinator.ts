/** H48 Native Coordinator observation path.
 * It records H48 research decisions and protects existing positions, but has
 * no exchange client and no order handoff. A later, separately certified Root
 * executor would be required before any mutation is possible.
 */
import {evaluateH48SizingDdCandidate, type H48EntryBoundary, type H48SizingDdReceipt, type H48SizingDdVerifier} from "./hype-h48-entry-sizing-dd-candidate";
export type H48NativeCoordinatorDecision = Readonly<{status: "HOLD_PROTECTED" | "RESEARCH_RECORDED" | "POSITION_PROTECTED"; reason: string; tradingAuthorization: false; orderAuthority: false}>;
const held = (reason: string): H48NativeCoordinatorDecision => ({status: "HOLD_PROTECTED", reason, tradingAuthorization: false, orderAuthority: false});
export class H48NativeStop8Coordinator {
  private readonly now: () => number;
  constructor(private readonly dep: {sourceSha: string; planSha256: string; now?: () => number}) {
    if (!/^[a-f0-9]{40}$/.test(dep.sourceSha) || !/^[a-f0-9]{64}$/.test(dep.planSha256)) throw Error("H48_NATIVE_COORDINATOR_INVALID_PIN");
    this.now = dep.now ?? Date.now;
  }
  async tick(input: Readonly<{
    entry?: H48EntryBoundary;
    sizing?: {receipt: H48SizingDdReceipt; verifier?: H48SizingDdVerifier; mode?: "OFFLINE_REPLAY" | "LIVE"};
    position?: {entryTs: number; entryPrice: number; quantity: number};
    stop8?: {active: boolean; owner?: string};
  }>): Promise<H48NativeCoordinatorDecision> {
    const now = this.now();
    if (!Number.isSafeInteger(now) || now <= 0) return held("CLOCK_NOT_ATTESTED");
    if (input.position) {
      if (!input.stop8?.active || input.stop8.owner !== "HYPE_H48_STOP8") return held("H48_STOP8_NOT_ACTIVE_OR_OWNER_UNVERIFIED");
      return {status: "POSITION_PROTECTED", reason: "H48_STOP8_POSITION_MONITORED", tradingAuthorization: false, orderAuthority: false};
    }
    if (!input.entry) return {status: "RESEARCH_RECORDED", reason: "NO_H48_ENTRY_BOUNDARY", tradingAuthorization: false, orderAuthority: false};
    if (!Number.isSafeInteger(input.entry.openTs) || input.entry.openTs <= 0 || input.entry.open <= 0 || input.entry.observedAt > now || now - input.entry.observedAt > 30_000) return held("H48_ENTRY_CLOCK_OR_PRICE_UNVERIFIED");
    if (!input.sizing) return held("VERIFIED_SIZING_DD_RECEIPT_REQUIRED");
    const decision = await evaluateH48SizingDdCandidate({sourceSha: this.dep.sourceSha, planSha256: this.dep.planSha256, now, entry: input.entry}, input.sizing.receipt, input.sizing.verifier, input.sizing.mode ?? "OFFLINE_REPLAY");
    if (decision.status === "BLOCKED") return held(decision.reason);
    return {status: "RESEARCH_RECORDED", reason: "H48_ENTRY_CANDIDATE_RECORDED_NON_AUTHORIZING", tradingAuthorization: false, orderAuthority: false};
  }
}

