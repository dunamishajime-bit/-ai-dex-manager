import { classifyAsterRateBudgetFailure } from "./disdex-aster-rate-budget-policy";
import { P91_POLICY } from "./pengu-adopted-p91";

export const PENGU_HOUR_MS = 60 * 60_000;

export type PenguDaemonTickStatus = "locked" | string;

/**
 * A shared account lock can be busy for a short, legitimate interval while a
 * higher-priority strategy is planning or reconciling.  Retrying that bounded
 * collision keeps PENGU's state fresh without changing any order gate.
 */
export function nextPenguDaemonWaitMs(
  status: PenguDaemonTickStatus,
  nowMs: number,
  boundaryDelayMs: number,
  lockRetryMs: number,
  message?: string,
  monitorPollMs = 0,
  checks: { p91FlatNoEntry?: boolean; tickStartedAt?: number } = {},
) {
  if (status === "locked") return lockRetryMs;
  if (status === "failed" && classifyAsterRateBudgetFailure(message)?.kind === "RATE_BUDGET_DEFERRED") return lockRetryMs;
  // Monitor-only verification may request a short observation cadence so the
  // cutover can prove fresh heartbeats without waiting for the live strategy's
  // hourly boundary. The caller passes this only for SHADOW mode; LIVE keeps
  // the production hour-boundary schedule unchanged.
  if (monitorPollMs > 0) return Math.max(1_000, Math.min(30_000, Math.trunc(monitorPollMs)));
  const offset = nowMs % PENGU_HOUR_MS;
  // Preserve the native H1 tick. A flat P91 book then gets one additional
  // pass after the first Aster M5 bar closes, rather than missing its window.
  const tickStartedAt = checks.tickStartedAt ?? nowMs;
  const earliestFollowUp = Math.max(1_000, P91_POLICY.confirmationMs - offset + boundaryDelayMs);
  if (checks.p91FlatNoEntry && status === "no-change"
      && tickStartedAt >= nowMs - offset && tickStartedAt <= nowMs
      && tickStartedAt - (nowMs - offset) < P91_POLICY.confirmationMs
      && offset + earliestFollowUp <= P91_POLICY.maxAgeMs) {
    return earliestFollowUp;
  }
  return PENGU_HOUR_MS - offset + boundaryDelayMs;
}
