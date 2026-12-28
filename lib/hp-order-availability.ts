import type { RunnerLabel } from "./hp-operation-summary";

export type RunnerOrderObservation = {
  name: RunnerLabel;
  process: "RUNNING" | "STOPPED" | "UNKNOWN";
  sourceSha: string | null;
  permitExpiresAt: number | null;
  tickAt: number | null;
  decision: "NO_SIGNAL" | "MARKET_CLOSED" | "POSITION_HELD" | "HOLDING_UNVERIFIED" | "BLOCKED" | "REPORTED" | "STALE" | "UNKNOWN";
  decisionReason?: string;
  wait?: "API_WAIT" | "ACCOUNT_WAIT" | "SIZE_HOLD";
  runnerReportsNewOrdersAllowed: boolean | null;
};

// A missing observation also sets processActive=false. Only an explicit
// process observation can establish that the pinned V4 unit has stopped.
export function v4ProcessStatus(row?: RunnerOrderObservation) {
  if (row?.name !== "V4") return "UNCONFIRMED";
  if (row.process === "STOPPED") return "STOPPED";
  if (row.process === "RUNNING" && row.sourceSha && /^[a-f0-9]{40}$/.test(row.sourceSha)) return "RUNNING";
  return "UNCONFIRMED";
}

export function summarizeOrderAvailability(runners: RunnerOrderObservation[], sharedHold: boolean | null, currentPlanVerified?: boolean) {
  return { runners, sharedHold, ...(currentPlanVerified ? { currentPlanVerified } : {}) };
}

export type OrderAvailability = ReturnType<typeof summarizeOrderAvailability>;

export function hasCurrentScopedPermit(runner: RunnerOrderObservation, now = Date.now()) {
  return runner.process === "RUNNING" && runner.decision !== "STALE" && runner.decision !== "UNKNOWN" && runner.permitExpiresAt !== null && runner.permitExpiresAt > now;
}

export function orderAvailabilityLabel(observation: OrderAvailability | null | undefined, now = Date.now()) {
  const count = observation?.runners.filter(runner => hasCurrentScopedPermit(runner, now)).length ?? 0;
  if (count) return `個別許可 ${count}/7`;
  if (observation?.sharedHold === true) return "共有保護中・個別未確認";
  if (observation?.sharedHold === false) return "個別許可未確認";
  return "未確認";
}

export function runnerDecisionLabel(row: RunnerOrderObservation) {
  switch (row.decision) {
    case "MARKET_CLOSED": return "市場時間外";
    case "NO_SIGNAL": return "発火条件不成立";
    case "POSITION_HELD": return "保有継続・決済判定済み。保護STOPを確認、1枠使用中";
    case "HOLDING_UNVERIFIED": return "保有継続の記録あり・建玉とSTOPの照合待ち";
    case "BLOCKED": return row.wait === "API_WAIT" ? "API枠待ち・照合保留"
      : row.wait === "ACCOUNT_WAIT" ? "口座ロック待ち"
      : row.wait === "SIZE_HOLD" ? "注文数量で見送り"
      : row.decisionReason === "V4_ENTRY_FKP_SOURCE_OR_SIZE_UNAVAILABLE"
      ? "候補の出所または数量を確認できず見送り" : "直近の判定で発注見送り";
    case "REPORTED": return row.name === "V4" && row.decisionReason === "NO_FRESH_NON_DUPLICATE_CANDIDATE"
      ? "新しい候補なし" : "実Runnerの完了判定を確認";
    case "STALE": return "判定時刻の鮮度要確認";
    default: return "完了判定未取得";
  }
}

export function summarizeRunnerProcesses(statuses: readonly string[]) {
  const count = statuses.filter(status => status === "RUNNING" || status === "LIVE" || status === "MONITOR_ONLY").length;
  return {
    count,
    allRunning: count > 0 && count === statuses.length,
    label: count > 0 ? `${count}/${statuses.length} Runner稼働確認` : "稼働未確認",
  };
}
