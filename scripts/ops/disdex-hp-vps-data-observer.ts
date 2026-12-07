/**
 * Read the same local VPS inputs as the HP runtime API.
 * This command does not call the venue or change services, files, or permissions.
 */
import { loadCurrentProductionRuntime } from "../../lib/server/current-production-runtime";
import { loadOfficialHistorySnapshot } from "../../lib/aster-official-history-snapshot";
import { loadAsterTradeHistory, buildAsterTradeHistoryResponse } from "../../lib/server/aster-trade-history";
import { loadLivePerformanceAnalytics } from "../../lib/server/live-performance-analytics";

async function main() {
  const [snapshot, observation] = await Promise.all([
    loadCurrentProductionRuntime(), loadOfficialHistorySnapshot(),
  ]);
  const [history, analytics] = await Promise.all([
    loadAsterTradeHistory({ observation }),
    loadLivePerformanceAnalytics({ historyObservation: observation }),
  ]);
  const response = buildAsterTradeHistoryResponse(history, null);
  console.log(JSON.stringify({
    ok: snapshot.ok,
    checkedAt: snapshot.checkedAt,
    source: snapshot.source,
    readOnly: snapshot.readOnly,
    tradingMutation: snapshot.tradingMutation,
    releaseSha: snapshot.releaseSha,
    productionReleaseShas: snapshot.productionReleaseShas,
    runtimeLineage: snapshot.runtimeLineage,
    capsEffectiveVerified: snapshot.capsEffectiveVerified,
    sharedHoldActive: snapshot.sharedHoldActive,
    history: {
      available: Boolean(observation.snapshot), source: response.historySource,
      generatedAt: response.refreshedAt, checkedAt: response.checkedAt,
      fresh: response.historyFresh, historyComplete: response.historyComplete,
      snapshotFills: observation.snapshot?.entries.length ?? null,
      apiEntries: response.officialTradeCount, analyticsFills: analytics.trades.length,
      analyticsGeneratedAt: analytics.generatedAt,
      error: observation.error,
    },
  }));
}
main().catch(error => {
  console.log(JSON.stringify({
    ok: false,
    readOnly: true,
    tradingMutation: 0,
    error: error instanceof Error ? error.message : String(error),
  }));
  process.exitCode = 1;
});
