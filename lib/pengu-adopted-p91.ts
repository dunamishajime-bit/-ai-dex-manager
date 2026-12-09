/** Adopted P91 candidate selection; this module never authorizes or executes orders. */
import {H, M5, p91, type P91Input} from "./stable4-research-decision-observation";
import type {PenguDualLsV2Signal} from "./pengu-dual-ls-v2";
import {isVerifiedPenguP91ExitEvidence,type VerifiedPenguP91ExitEvidence} from "./pengu-p91-exit-certificate";
export const P91_POLICY = Object.freeze({route: "P91_BINANCE_H1_ASTER_CLOSED_M5", symbol: "PENGUUSDT", gross: .75, maxAgeMs: 15 * 60_000, confirmationMs: M5, orderAuthority: false as const});
export function selectAdoptedP91Candidate(base: PenguDualLsV2Signal, input: P91Input | undefined, asof: number, hasPosition: boolean, mode: "SHADOW" | "LIVE", proof?: VerifiedPenguP91ExitEvidence, proofNow = asof): PenguDualLsV2Signal {
  if (hasPosition || base.exit || base.updatedPosition) return base;
  const legacyShort = base.entryVersion === "SHORT_V20" || base.side === -1;
  const blocked = (reason: string): PenguDualLsV2Signal => ({ ...base, side: 0, targetGross: 0, entryTs: undefined, entryVersion: undefined, reason });
  const fresh = input !== undefined && input.asof === asof && Number.isSafeInteger(asof) && Number.isSafeInteger(input.signalTs)
    && input.signalTs % H === 0 && asof >= input.signalTs + M5 && asof <= input.signalTs + P91_POLICY.maxAgeMs;
  const decision = fresh ? p91(input) : undefined;
  if (!decision?.pass) return legacyShort ? blocked("P91_LEGACY_V20_REPLACED_NO_CONFIRMED_SIGNAL") : base;
  if (base.side === 1) return base;
  if (base.diagnostics.cooldownBlocked) return blocked("P91_COOLDOWN");
  if (!base.features || base.features.referenceTs !== input!.signalTs - H || base.referenceTs !== input!.signalTs - H) return blocked("P91_ASTER_NATIVE_EXIT_SEED_UNVERIFIED");
  if (mode === "LIVE" && !isVerifiedPenguP91ExitEvidence(proof, proofNow)) return blocked("P91_EXACT_SOURCE_EXIT_CERT_REQUIRED");
  return {
    ...base,
    side: -1,
    targetGross: decision.gross,
    entryTs: input!.signalTs + M5,
    entryVersion: "SHORT_V20",
    reason: mode === "LIVE" ? "P91_BINANCE_H1_ASTER_CLOSED_M5_CERTIFIED_CANDIDATE" : "P91_BINANCE_H1_ASTER_CLOSED_M5_SHADOW_CANDIDATE",
    diagnostics: { ...base.diagnostics, shortEligible: true, edgeTriggered: true },
  };
}

/** Keep the observation clock intact and separately check the current admission window. */
export function validatePrefetchedP91(input: P91Input | undefined, now: number): P91Input | undefined {
  if (!input || !Number.isSafeInteger(now) || !Number.isSafeInteger(input.asof) ||
      !Number.isSafeInteger(input.signalTs) || input.signalTs <= 0 || input.signalTs % H !== 0 ||
      input.asof < input.signalTs + M5 || input.asof > now ||
      now > input.signalTs + P91_POLICY.maxAgeMs) return undefined;
  return input;
}
