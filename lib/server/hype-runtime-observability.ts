import {loadReviewedH48NativeDisplaySource} from "./hype-h48-shadow-reviewed-source";
import { attachH48NativeShadowObservation, type H48NativeShadowOverview, type H48NativeShadowSource } from "./hype-h48-shadow-observability";
import {
  loadHypeZecRuntimeObservability,
  type HypeZecGate,
  type HypeZecSleeve,
} from "@/lib/server/hype-zec-runtime-observability";

export type HypeGate = HypeZecGate;
export type HypeSleeve = HypeZecSleeve & { strategy: "HYPE_LONG"; symbol: "HYPEUSDT" };
export type HypeOverview = {
  ok: true;
  readOnly: true;
  tradingMutation: 0;
  capturedAt: string;
  releaseSha: string;
  sourceDeployed: boolean;
  stateAvailable: boolean;
  serviceActive: boolean;
  sharedKillActive: boolean | null;
  sleeves: { HYPE_LONG: HypeSleeve };
  nativeShadow: H48NativeShadowOverview;
};

export async function loadHypeRuntimeObservability(now = Date.now(), nativeSource?: H48NativeShadowSource): Promise<HypeOverview> {
  const snapshot = await loadHypeZecRuntimeObservability(now);
  return attachH48NativeShadowObservation({
    ok: true as const,
    readOnly: true as const,
    tradingMutation: 0 as const,
    capturedAt: snapshot.capturedAt,
    releaseSha: snapshot.releaseSha,
    sourceDeployed: snapshot.sourceDeployed,
    stateAvailable: snapshot.stateAvailable,
    serviceActive: snapshot.serviceActive,
    sharedKillActive: snapshot.sharedKillActive,
    sleeves: { HYPE_LONG: snapshot.sleeves.HYPE_LONG as HypeSleeve },
  }, nativeSource ?? loadReviewedH48NativeDisplaySource());
}
