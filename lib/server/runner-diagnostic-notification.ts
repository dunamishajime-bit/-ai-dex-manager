import type { RunnerPin } from "./runner-pin-manifest";
import type { RunnerHealthStatus } from "./runtime-alert-policy";

export type RunnerDiagnosticRow = {
  serviceUnit: string;
  sourceSha: string;
  processStatus: string;
  status: string;
  idleEntryGuardDecision?: string;
  runnerDecision?: string;
  preorderMargin?: { status?: string };
  entryMarginSnapshot?: { status?: string };
};

type DiagnosticSnapshot = { observedAt: number; runners: Record<string, RunnerDiagnosticRow> };
type DiagnosticCheck = { key: string; label: string; detail?: string };

function fresh(value: unknown, now: number, maxAge: number): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 &&
    value <= now && now - value <= maxAge;
}

export function diagnosticSnapshot(value: unknown, now: number): DiagnosticSnapshot | undefined {
  const row = value as Partial<DiagnosticSnapshot> & { schema?: string; readOnly?: boolean };
  if (!row || row.schema !== "disdex-mixed-runner-observation/v1" || row.readOnly !== true ||
      !fresh(row.observedAt, now, 180_000) || !row.runners || typeof row.runners !== "object" ||
      Array.isArray(row.runners)) return;
  return { observedAt: row.observedAt, runners: row.runners };
}

function code(value: unknown, fallback: string) {
  return typeof value === "string" && /^[A-Z0-9_]{1,80}$/.test(value) ? value : fallback;
}

export function diagnosticsForRunner(row: RunnerDiagnosticRow | undefined, stop: unknown, now: number,
                                     checkV4Stop: boolean): DiagnosticCheck[] {
  if (!row || row.processStatus !== "CURRENT" || !/^[a-f0-9]{40}$/.test(row.sourceSha) ||
      typeof row.serviceUnit !== "string" || !row.serviceUnit.endsWith("@" + row.sourceSha + ".service")) return [];
  const decision = code(row.status, "DECISION_UNVERIFIED");
  const guard = code(row.preorderMargin?.status, "GUARD_EVIDENCE_UNAVAILABLE");
  const idleTickIsCurrent = row.serviceUnit.startsWith("disdex-idle-priority-short@") && decision === "CURRENT";
  const idleConfirmedRejection = idleTickIsCurrent && row.idleEntryGuardDecision === "MARGIN_GUARD_REJECTED";
  const idleConditionalNoCandidate = idleTickIsCurrent && guard === "GUARD_CONDITIONAL_FRESHNESS" &&
    (row.idleEntryGuardDecision === "NOT_EXERCISED_NO_CANDIDATE" ||
      // A current non-selected route tick can be unannotated by the observer.
      (row.idleEntryGuardDecision === undefined && row.runnerDecision === "no-change"));
  const checks: DiagnosticCheck[] = [
    { key: "decision", label: "判定の更新", detail: decision === "CURRENT" ? undefined : decision },
    { key: "entry", label: "新規注文前の証拠金照合",
      detail: idleConfirmedRejection ? "IDLE_ENTRY_MARGIN_GUARD_REJECTED"
        : guard === "CURRENT" || idleConditionalNoCandidate ? undefined : guard },
  ];
  if (checkV4Stop) {
    const snapshot = code(row.entryMarginSnapshot?.status, "GUARD_EVIDENCE_UNAVAILABLE");
    checks.push({ key: "entry-snapshot", label: "発注前の共通証拠金スナップショット",
      detail: snapshot === "CURRENT" ? undefined : snapshot });
    const proof = stop as { schema?: string; checkedAt?: number; readOnly?: boolean; v4Sha?: string; status?: string; reason?: string; unresolved?: Array<{symbol?: unknown; reason?: unknown}> } | null;
    const valid = proof?.schema === "resident-stop-v4-verification/v1" && proof.readOnly === true &&
      fresh(proof.checkedAt, now, 180_000);
    const status = valid && proof.v4Sha === row.sourceSha && proof.status === "HEALTHY" ? undefined
      : valid && proof.status === "BLOCKED" ? code(proof.reason, "STOP_RECONCILIATION_BLOCKED")
      : "STOP_RECONCILIATION_UNVERIFIED";
    // The V4 fallback also checks unmatched positions belonging to other runners.
    const issues = valid && proof.status === "BLOCKED" && Array.isArray(proof.unresolved)
      ? proof.unresolved.slice(0, 5).map(item =>
          code(item?.symbol, "UNKNOWN") + " " + code(item?.reason, "UNVERIFIED"))
      : [];
    checks.push({ key: "stop", label: "STOP照合",
      detail: issues.length ? [status, ...issues].join(" / ") : status });
  }
  return checks;
}

/** Mail-only filter; short healthy blips do not rearm a recurring incident. */
export function marginMailGate(key: string, abnormal: boolean, observedAt: number,
    previous?: { observedAt: number; badSince?: number; healthySince?: number }) {
  if (key !== "entry" && key !== "entry-snapshot") return;
  const last = previous?.observedAt;
  const contiguous = last !== undefined && last < observedAt && observedAt - last <= 180_000;
  const bad = contiguous ? previous?.badSince : undefined;
  const healthy = contiguous ? previous?.healthySince : undefined;
  if (abnormal) {
    const badSince = bad ?? observedAt;
    return { badSince, pending: true, allowMail: observedAt - badSince >= 300_000 };
  }
  const healthySince = healthy ?? observedAt;
  if (bad !== undefined && observedAt - healthySince < 300_000) {
    return { badSince: bad, healthySince, pending: true, allowMail: false };
  }
  return { pending: false, allowMail: false };
}


type V4ProcessObservation = { status: RunnerHealthStatus; service: string; detail: string };

/** Process health comes from the current pin and systemd; decisions may be temporarily unavailable. */
export function observePinnedV4Process(
  pin: RunnerPin | undefined,
  systemd?: Record<string, string>,
  activeV4Units: readonly string[] = [],
  releaseSha?: string,
  processDirectory?: string,
): V4ProcessObservation {
  const service = pin?.serviceUnit ?? "";
  const observation = (status: RunnerHealthStatus, detail: string) => ({ status, service, detail });

  if (!pin) return observation("UNKNOWN", "現行V4の固定サービス参照を取得できません");
  if (service !== "disdex-v12-v4@" + pin.sha + ".service" ||
      systemd?.Id !== service || systemd.LoadState !== "loaded" || systemd.WorkingDirectory !== pin.releaseRoot ||
      releaseSha !== pin.sha) {
    return observation("UNKNOWN", "現行V4の固定SHAとsystemd情報を照合できません");
  }

  if (activeV4Units.some((unit) => unit !== service) || activeV4Units.length > 1) {
    return observation("UNKNOWN", "現行V4以外の稼働ユニットを検出しました");
  }

  const detail = `ActiveState=${systemd.ActiveState} / SubState=${systemd.SubState} / MainPID=${systemd.MainPID}`;
  if (systemd.ActiveState === "active" && systemd.SubState === "running" &&
      /^[1-9][0-9]*$/.test(systemd.MainPID ?? "") && activeV4Units.length === 1 &&
      processDirectory === pin.releaseRoot) return observation("ACTIVE", detail);
  if (systemd.ActiveState === "failed" && systemd.MainPID === "0") return observation("FAILED", detail);
  if (systemd.ActiveState === "inactive" && systemd.MainPID === "0") return observation("INACTIVE", detail);
  return observation("UNKNOWN", detail);
}
