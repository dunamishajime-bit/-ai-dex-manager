/** IDLE R26 native admission boundary. Historical history gaps remain visible
 * and fail closed; no unsigned certificate can grant an order.
 */
export const IDLE_R26_POLICY = Object.freeze({
  id: "R26",
  policy: "IDLE_R26_REMOVE_RENDER_TAO12H_JUP_REL24_VOL",
  candidateRegenerated: 849,
  eligibleReference: 197,
  maxHoldHours: 24,
  cooldownHours: 12,
  orderAuthority: false as const,
});
export type IdleR26HistoryStatus = "VERIFIED" | "UNKNOWN" | "MISSING";
export type IdleR26Observation = Readonly<{
  status: "OBSERVATION_ONLY" | "BLOCKED";
  reason: "R26_NATIVE_HISTORY_VERIFIED" | "R26_HISTORY_UNVERIFIED" | "R26_CANDIDATE_COUNT_MISMATCH" | "R26_SOURCE_UNAVAILABLE";
  candidateCount: number;
  orderAuthority: false;
}>;
export function filterIdleR26Candidate(input: Readonly<{ historyStatus: IdleR26HistoryStatus; candidateCount: number }>): IdleR26Observation {
  if (!Number.isSafeInteger(input.candidateCount) || input.candidateCount < 0) return { status: "BLOCKED", reason: "R26_SOURCE_UNAVAILABLE", candidateCount: 0, orderAuthority: false };
  if (input.historyStatus !== "VERIFIED") return { status: "BLOCKED", reason: "R26_HISTORY_UNVERIFIED", candidateCount: input.candidateCount, orderAuthority: false };
  if (input.candidateCount !== IDLE_R26_POLICY.eligibleReference) return { status: "BLOCKED", reason: "R26_CANDIDATE_COUNT_MISMATCH", candidateCount: input.candidateCount, orderAuthority: false };
  return { status: "OBSERVATION_ONLY", reason: "R26_NATIVE_HISTORY_VERIFIED", candidateCount: input.candidateCount, orderAuthority: false };
}

