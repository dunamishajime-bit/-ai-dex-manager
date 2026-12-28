import { loadCurrentProductionRuntime } from "@/lib/server/current-production-runtime";
import { NextRequest, NextResponse } from "next/server";
import { loadDecisionStatus } from "@/lib/server/disdex-decision-status";
import { loadV12DecisionObservability } from "@/lib/server/v12-decision-observability";
import { loadV52Top2Observability } from "@/lib/server/v52-top2-observability";
import { loadPenguRuntimeObservability } from "@/lib/server/pengu-runtime-observability";
import { loadQuality102RuntimeObservability } from "@/lib/server/quality102-runtime-observability";
import { loadFetRuntimeObservability } from "@/lib/server/fet-runtime-observability";
import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";
import { loadHpRunnerOrderObservation } from "@/lib/server/hp-runner-order-observation";
import { v4ProcessStatus, hasCurrentScopedPermit, runnerDecisionLabel, type RunnerOrderObservation } from "@/lib/hp-order-availability";
export const dynamic = "force-dynamic";
export async function GET(req: NextRequest) {
  if (!requestHasSignedOwnerSession(req)) return NextResponse.json({ ok: false, readOnly: true, error: "ログインが必要です。" }, { status: 401 });
  try {
    const snapshot = await loadDecisionStatus({ force: req.nextUrl.searchParams.get("refresh") === "1" });
    let v12Observability;
    try {
      v12Observability = await loadV12DecisionObservability();
    } catch (observabilityError) {
      v12Observability = {
        ok: true,
        readOnly: true,
        tradingMutation: 0,
        capturedAt: new Date().toISOString(),
        decisionDetailsAvailable: false,
        decision: null,
        runnerState: null,
        sharedRisk: null,
        executionTrace: {
          currentStage: "unavailable",
          currentStageLabel: "候補データ未取得",
          summary: "実Runnerの詳細観測を取得できませんでした。",
          nextAction: "VPS状態ファイルとUIサービスの接続を確認してください。",
          steps: [{ key: "candidate", label: "1. 候補選定", state: "unknown", detail: observabilityError instanceof Error ? observabilityError.message : "観測データ取得失敗" }],
        },
        v12Positions: [],
        recentFills: [],
        wiring: { runnerStateConfigured: false, decisionSnapshotConfigured: false },
        errors: [observabilityError instanceof Error ? observabilityError.message : "V12 observability failed."],
      };
    }
    const expectedRuntimeSha = snapshot.runtime.units.find((unit) => unit.id === "FET_BRK48_RESIDUAL")?.releaseSha;
    const [v52Top2Observability, penguRuntime, quality102Runtime, fetRuntime] = await Promise.all([
      loadV52Top2Observability(),
      loadPenguRuntimeObservability(),
      loadQuality102RuntimeObservability(),
      loadFetRuntimeObservability({ expectedReleaseSha: expectedRuntimeSha }),
    ]);
    const v12UpdatedAt = v12Observability.runnerState?.updatedAt;
    const v12Fresh = v12Observability.wiring.runnerStateConfigured && v12UpdatedAt !== undefined && Date.now() - v12UpdatedAt <= 3 * 60 * 60 * 1000 && v12Observability.runnerState?.mode?.toLowerCase() === "live" && v12Observability.runnerState.killSwitch?.active !== true;
    const v12Status = !v12Observability.wiring.runnerStateConfigured ? "UNAVAILABLE" : v12Fresh ? "LIVE" : "STALE";
    const [current, orderAvailability] = await Promise.all([
      loadCurrentProductionRuntime().catch(()=>null),
      loadHpRunnerOrderObservation().catch(()=>null),
    ]);
    const titles: Record<string, RunnerOrderObservation["name"]> = {
      V12_V4: "V4", PENGU_DUAL_LS_V2_FINAL: "PENGU", QUALITY102_CAUSAL_V1: "Q102",
      FET_BRK48_RESIDUAL: "FET", HYPE_TREND_LONG: "HYPE", IDLE_PRIORITY_SHORT: "IDLE",
      DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96: "V52",
    };
    const runtime = {
      ...snapshot.runtime,
      units: snapshot.runtime.units.map((unit) => {
        const actual = orderAvailability?.runners.find(row => row.name === titles[unit.id]);
        if (unit.id === "V12_V4" && v4ProcessStatus(actual) === "UNCONFIRMED") {
          return { ...unit, status: "UNCONFIRMED" as const, reason: "V4の稼働版とプロセスを照合できません。判定と発注可否は未確認です。" };
        }
        if (actual?.process === "RUNNING") return {
          ...unit, releaseSha: actual.sourceSha ?? unit.releaseSha, status: "RUNNING" as const,
          updatedAt: actual.tickAt ?? undefined,
          reason: `${runnerDecisionLabel(actual)}。個別注文許可${hasCurrentScopedPermit(actual) ? "を確認" : "は未確認"}。`,
        };
        if (actual?.process === "STOPPED") return { ...unit, status: "STOPPED" as const, reason: "対象Runnerの実プロセス停止を確認。" };
        const key = unit.id==="V12_X1.00_ALL" || unit.id==="V12_V4" ? "v12"
          : unit.id==="PENGU_DUAL_LS_V2_FINAL" ? "pengu"
          : unit.id==="QUALITY102_CAUSAL_V1" ? "quality102"
          : unit.id==="FET_BRK48_RESIDUAL" ? "fet"
          : unit.id==="HYPE_TREND_LONG" ? "hype"
          : unit.id==="DISDEX_V52_V11EQ_V50_ASTER_ONLY_PLUS_CRYPTO_V96" ? "v52" : unit.id==="IDLE_PRIORITY_SHORT" ? "idle" : null;
        const evidence=key ? current?.runtimeLineage.units[key] : undefined;
        if (evidence?.monitorOnly) return {...unit,
          releaseSha:evidence.expectedSha || unit.releaseSha,
          status:evidence.matchesCurrent ? "MONITOR_ONLY" as const : "STALE" as const,
          updatedAt:evidence.updatedAt,reason:evidence.healthReason || "監視中・発注未許可"};
        if (unit.id === "IDLE_PRIORITY_SHORT" && evidence) return {
          ...unit, releaseSha: evidence.expectedSha || unit.releaseSha,
          status: evidence.safetyState === "STOPPED" ? "STOPPED" as const
            : evidence.processActive ? "RUNNING" as const : "UNCONFIRMED" as const,
          updatedAt: evidence.matchesCurrent ? evidence.updatedAt : undefined,
          reason: evidence.healthReason || "IDLEの判定は未確認です。",
        };
        if (unit.id === "IDLE_PRIORITY_SHORT") return unit;
        if (evidence?.processActive===false) return {...unit,
          releaseSha:evidence.expectedSha || unit.releaseSha,
          status:"STOPPED" as const,reason:evidence.healthReason || "Runner停止中"};

        if (unit.id === "V12_V4") return {...unit,status:"UNCONFIRMED" as const,reason:"V4のLIVE許可は専用runtime証跡で確認してください。"};
        if (unit.id === "PENGU_DUAL_LS_V2_FINAL") return { ...unit, releaseSha: penguRuntime.releaseSha || unit.releaseSha, status: penguRuntime.status, updatedAt: penguRuntime.updatedAt, reason: penguRuntime.reason };
        if (unit.id === "QUALITY102_CAUSAL_V1") return { ...unit, releaseSha: quality102Runtime.runtimeSha || unit.releaseSha, status: quality102Runtime.status === "POSITION_HELD" ? "RUNNING" as const : quality102Runtime.status, updatedAt: quality102Runtime.updatedAt, reason: quality102Runtime.reason };
        if (unit.id === "FET_BRK48_RESIDUAL") return { ...unit, releaseSha: fetRuntime.runtimeSha || unit.releaseSha, status: fetRuntime.status, updatedAt: fetRuntime.updatedAt, reason: fetRuntime.reason };
        if (unit.id === "HYPE_TREND_LONG") return unit;
        if (!snapshot.v52.marketOpen) return { ...unit, releaseSha: v52Top2Observability.runtimeSha || unit.releaseSha, status: "UNCONFIRMED" as const, updatedAt: v52Top2Observability.updatedAt, reason: "米国株式市場の対象時間外です。V52は市場時間外です。プロセス稼働と判定・発注許可は別です。" };
        return { ...unit, releaseSha: v52Top2Observability.runtimeSha || unit.releaseSha, status: v52Top2Observability.status === "LIVE" ? "LIVE" : v52Top2Observability.status === "STALE" ? "STALE" : "UNAVAILABLE", updatedAt: v52Top2Observability.updatedAt, reason: v52Top2Observability.errors[0] || v52Top2Observability.reason || (v52Top2Observability.status === "LIVE" ? "V52 runner state更新済み、Kill Switch inactiveを確認しました。" : "V52 runner stateがLIVE確認条件を満たしていません。") };
      }),
    };
    return NextResponse.json({ ...snapshot, runtime, v12Observability, v52Top2Observability, penguRuntime, quality102Runtime, fetRuntime }, { headers: { "Cache-Control": "private, no-store" } });
  }
  catch (error) { return NextResponse.json({ ok: false, readOnly: true, error: error instanceof Error ? error.message : "判定データを取得できません。" }, { status: 503 }); }
}
