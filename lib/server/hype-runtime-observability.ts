import {
  loadHypeZecRuntimeObservability,
  type HypeZecGate,
  type HypeZecSleeve,
} from "@/lib/server/hype-zec-runtime-observability";
import { hasCurrentScopedPermit, runnerDecisionLabel, type RunnerOrderObservation } from "@/lib/hp-order-availability";
import { loadHpRunnerOrderObservation } from "./hp-runner-order-observation";

export type HypeGate = HypeZecGate;
type LegacyHypeSleeve = HypeZecSleeve & { strategy: "HYPE_LONG"; symbol: "HYPEUSDT" };
export type HypeSleeve = Omit<LegacyHypeSleeve, "status"> & { status: LegacyHypeSleeve["status"] | "RUNNING" };
export type HypeOverview = {
  ok: true;
  readOnly: true;
  tradingMutation: 0;
  capturedAt: string;
  releaseSha: string;
  sourceDeployed: boolean;
  stateAvailable: boolean;
  serviceActive?: boolean;
  sharedKillActive: boolean | null;
  sleeves: { HYPE_LONG: HypeSleeve };
};

export async function loadHypeRuntimeObservability(now = Date.now()): Promise<Omit<HypeOverview, "sleeves"> & { sleeves: { HYPE_LONG: LegacyHypeSleeve } }> {
  const snapshot = await loadHypeZecRuntimeObservability(now);
  return {
    ok: true,
    readOnly: true,
    tradingMutation: 0,
    capturedAt: snapshot.capturedAt,
    releaseSha: snapshot.releaseSha,
    sourceDeployed: snapshot.sourceDeployed,
    stateAvailable: snapshot.stateAvailable,
    serviceActive: snapshot.serviceActive,
    sharedKillActive: snapshot.sharedKillActive,
    sleeves: { HYPE_LONG: snapshot.sleeves.HYPE_LONG as LegacyHypeSleeve },
  };
}

export function buildHypeRuntimeOverview(row: RunnerOrderObservation | undefined, sharedHold: boolean | null, now: number): HypeOverview {
  const running = row?.process === "RUNNING";
  const stopped = row?.process === "STOPPED";
  const serviceActive = running ? true : stopped ? false : undefined;
  const current = running && row.tickAt !== null;
  const permit = Boolean(row && hasCurrentScopedPermit(row, now));
  const releaseSha = row?.sourceSha ?? "";
  const note = stopped ? "H48 Runnerの実プロセス停止を確認しました。" : row ? runnerDecisionLabel(row) : "H48 Runnerの実状態を取得できません。";
  const blocked = row?.decision === "NO_SIGNAL" || row?.decision === "BLOCKED";
  const gates: HypeGate[] = [
    { key: "RUNTIME", label: "H48 実Runner・実行SHA", status: running ? "PASS" : stopped ? "BLOCKED" : "UNKNOWN",
      actual: running ? "active" : stopped ? "停止確認" : undefined, reason: "systemd・実プロセス・実行SHAを照合", source: "RUNNER_STATE" },
    { key: "H48_DECISION", label: "H48の直近実判定", status: current ? blocked ? "BLOCKED" : "PASS" : "UNKNOWN",
      actual: current ? row.decisionReason : undefined, reason: note, source: "RUNNER_STATE" },
    { key: "SCOPED_PERMIT", label: "H48専用の個別注文許可", status: permit ? "PASS" : "UNKNOWN",
      actual: permit ? "有効" : undefined, reason: "現行SHA・証明書・共有保護に紐づく許可を照合", source: "EXECUTION" },
    { key: "SHARED_HOLD", label: "共有保護", status: sharedHold === null ? "UNKNOWN" : "PASS",
      actual: sharedHold === null ? undefined : sharedHold ? "有効" : "無効", reason: "共有保護の状態を照合", source: "EXECUTION" },
  ];
  return {
    ok: true, readOnly: true, tradingMutation: 0, capturedAt: new Date(now).toISOString(), releaseSha,
    sourceDeployed: running, stateAvailable: current, serviceActive, sharedKillActive: sharedHold,
    sleeves: { HYPE_LONG: {
      strategy: "HYPE_LONG", symbol: "HYPEUSDT",
      status: running ? row.decision === "STALE" ? "STALE" : "RUNNING" : stopped ? "STOPPED" : "UNCONFIRMED",
      runtimeSha: releaseSha, stateSha: current ? releaseSha : undefined,
      stateMode: running ? "H48＋STOP8" : undefined, serviceActive, stateUpdatedAt: current ? row.tickAt! : undefined,
      lastDecision: current && blocked ? { accepted: false, reason: row.decisionReason ?? note, at: row.tickAt! } : undefined,
      publicSignalEligible: null, gates, note,
    } },
  };
}

export async function loadHypeLiveDetail() {
  const observed = await loadHpRunnerOrderObservation();
  return buildHypeRuntimeOverview(observed.runners.find(row => row.name === "HYPE"), observed.sharedHold, Date.now());
}
