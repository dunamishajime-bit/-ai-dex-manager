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
    const proof = stop as { schema?: string; checkedAt?: number; readOnly?: boolean; v4Sha?: string; status?: string; reason?: string } | null;
    const valid = proof?.schema === "resident-stop-v4-verification/v1" && proof.readOnly === true &&
      fresh(proof.checkedAt, now, 180_000);
    const status = valid && proof.v4Sha === row.sourceSha && proof.status === "HEALTHY" ? undefined
      : valid && proof.status === "BLOCKED" ? code(proof.reason, "STOP_RECONCILIATION_BLOCKED")
      : "STOP_RECONCILIATION_UNVERIFIED";
    checks.push({ key: "stop", label: "STOP照合", detail: status });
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
