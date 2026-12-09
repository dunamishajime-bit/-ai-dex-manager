import { IDLE_NATIVE_DISPLAY_MAX_AGE } from "./pinned-native-runtime-display";
import type { PinnedDisplayObservation } from "./pinned-runtime-display";

type RuntimeEvidence = Pick<PinnedDisplayObservation, "runtimeSha" | "expectedSha" | "mainPid"
  | "updatedAt" | "matchesCurrent" | "processActive" | "mode" | "safetyState" | "healthReason" | "decisionReason">;

export function buildIdleRuntimeDisplay(observation: RuntimeEvidence | null) {
  const current = observation?.matchesCurrent && observation.processActive
    && observation.runtimeSha === observation.expectedSha;
  const safetyState = observation?.safetyState;
  const status = current
    ? safetyState === "BLOCKED" || safetyState === "MANUAL_REVIEW" ? safetyState : "RUNNING"
    : safetyState === "STOPPED" || safetyState === "STALE" ? safetyState : "UNKNOWN";
  return {
    status,
    releaseSha: observation?.expectedSha,
    heartbeat: observation ? {
      runtimeSha: observation.runtimeSha,
      expectedSha: observation.expectedSha,
      mainPid: observation.mainPid,
      heartbeatAt: current ? observation.updatedAt : undefined,
      processActive: observation.processActive,
      mode: observation.mode,
      safetyState,
      healthReason: observation.healthReason,
      decisionReason: current ? observation.decisionReason : undefined,
      // The IDLE decision tick does not attest order authorization.
      liveEnabled: false,
      newOrdersAllowed: false,
    } : null,
  };
}

export function currentIdleSnapshot<T extends { runtimeSha?: unknown; schema?: unknown; updatedAt?: unknown }>(
  snapshot: T | null, sha: string | undefined, schema: string, now: number, maxAge = IDLE_NATIVE_DISPLAY_MAX_AGE,
): T | null {
  const at = snapshot?.updatedAt;
  return sha && snapshot?.runtimeSha === sha && snapshot.schema === schema && typeof at === "number"
    && Number.isSafeInteger(at) && at > 0 && at <= now + 10_000 && now - at <= maxAge ? snapshot : null;
}
