import { readFile } from "node:fs/promises";

import {
  loadQuality102RuntimeObservability,
  type Quality102RuntimeStatus,
} from "@/lib/server/quality102-runtime-observability";

const DEFAULT_DECISION_SNAPSHOT_PATH = "/var/lib/disdex/quality102-causal-v1/decision-snapshot.json";
const DEFAULT_RANKING_SNAPSHOT_PATH = "/var/lib/disdex/quality102-causal-v1/decision-ranking-snapshot.json";
const MAX_AGE_MS = 2 * 60 * 60_000;
const SHA_RE = /^[0-9a-f]{40}$/i;

type Quality102RuntimeIdentity = Pick<
  Quality102RuntimeStatus,
  "status" | "runtimeSha" | "expectedReleaseSha" | "releaseShaVerified"
>;

export type Quality102SymbolObservabilityOptions = {
  rankingPath?: string;
  decisionPath?: string;
  loadRuntime?: () => Promise<Quality102RuntimeIdentity>;
};

export type Quality102SymbolDecision = {
  symbol: string;
  eligible: boolean;
  side: "LONG" | "SHORT" | "WAIT";
  family?: string;
  layer?: string;
  variant?: string;
  requestedGross: number;
  reason: string;
  selected: boolean;
  referenceTs: number;
  rankingScore?: number;
  rankingRank?: number;
  rankingFamily?: string;
  rankingLayer?: string;
  rankingVariant?: string;
  rankingStage?: string;
  rankingReason?: string;
  diagnostics?: Record<string, unknown>;
};

export type Quality102SymbolSnapshot = {
  ok: true;
  readOnly: true;
  tradingMutation: 0;
  capturedAt: string;
  rankingCapturedAt?: string;
  observerCommitSha?: string;
  rankingModelVersion?: string;
  rankingAvailable: boolean;
  observationMode?: "MONITOR_ONLY" | "POSITION_HELD";
  snapshotSource: "ranking" | "decision";
  productionSha: string;
  selectorMode: string;
  referenceTs: number;
  selectedSymbol?: string;
  selectedFamily?: string;
  selectedReason: string;
  items: Quality102SymbolDecision[];
};

type PersistedSnapshot = {
  schemaVersion?: number;
  rankingModelVersion?: string;
  rankingCapturedAt?: string;
  observerCommitSha?: string;
  strategyId?: string;
  selectorMode?: string;
  runtimeCommitSha?: string;
  capturedAt?: string;
  referenceTs?: number;
  selectedSymbol?: string;
  selectedFamily?: string;
  selectedReason?: string;
  items?: Quality102SymbolDecision[];
};

function optionalFiniteNumber(value: unknown): number | undefined {
  if (typeof value !== "number" && typeof value !== "string") return undefined;
  if (typeof value === "string" && value.trim() === "") return undefined;
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : undefined;
}

export function normalizeQuality102SymbolItems(value: unknown): Quality102SymbolDecision[] {
  if (!Array.isArray(value)) throw new Error("Q102_DECISION_SNAPSHOT_ITEMS_INVALID");
  return value.map((item) => {
    const row = item as Partial<Quality102SymbolDecision>;
    const symbol = String(row.symbol || "").toUpperCase();
    if (!symbol) throw new Error("Q102_DECISION_SNAPSHOT_SYMBOL_MISSING");
    if (!["LONG", "SHORT", "WAIT"].includes(String(row.side))) throw new Error(`Q102_DECISION_SNAPSHOT_SIDE_INVALID:${symbol}`);
    const rankingScore = optionalFiniteNumber(row.rankingScore);
    const rankingRank = optionalFiniteNumber(row.rankingRank);
    return {
      symbol,
      eligible: row.eligible === true,
      side: row.side as Quality102SymbolDecision["side"],
      ...(row.family ? { family: String(row.family) } : {}),
      ...(row.layer ? { layer: String(row.layer) } : {}),
      ...(row.variant ? { variant: String(row.variant) } : {}),
      requestedGross: Number.isFinite(Number(row.requestedGross)) ? Number(row.requestedGross) : 0,
      reason: String(row.reason || ""),
      selected: row.selected === true,
      referenceTs: Number(row.referenceTs || 0),
      ...(rankingScore !== undefined ? { rankingScore } : {}),
      ...(rankingRank !== undefined && rankingRank > 0 ? { rankingRank } : {}),
      ...(row.rankingFamily ? { rankingFamily: String(row.rankingFamily) } : {}),
      ...(row.rankingLayer ? { rankingLayer: String(row.rankingLayer) } : {}),
      ...(row.rankingVariant ? { rankingVariant: String(row.rankingVariant) } : {}),
      ...(row.rankingStage ? { rankingStage: String(row.rankingStage) } : {}),
      ...(row.rankingReason ? { rankingReason: String(row.rankingReason) } : {}),
      ...(row.diagnostics && typeof row.diagnostics === "object" && !Array.isArray(row.diagnostics)
        ? { diagnostics: row.diagnostics as Record<string, unknown> }
        : {}),
    };
  });
}

function validateSnapshot(parsed: PersistedSnapshot, productionSha: string) {
  if (parsed.strategyId !== "QUALITY102_CAUSAL_V1") throw new Error("Q102_DECISION_SNAPSHOT_STRATEGY_MISMATCH");
  if (parsed.selectorMode !== "CAUSAL_V4") throw new Error("Q102_DECISION_SNAPSHOT_SELECTOR_MISMATCH");
  if (String(parsed.runtimeCommitSha || "").toLowerCase() !== productionSha.toLowerCase()) {
    throw new Error(`Q102_DECISION_SNAPSHOT_RUNTIME_MISMATCH:${parsed.runtimeCommitSha || "missing"}!=${productionSha}`);
  }
  const capturedAt = String(parsed.capturedAt || "");
  const capturedAtMs = Date.parse(capturedAt);
  if (!Number.isFinite(capturedAtMs)) throw new Error("Q102_DECISION_SNAPSHOT_CAPTURED_AT_INVALID");
  if (Date.now() - capturedAtMs > MAX_AGE_MS) throw new Error("Q102_DECISION_SNAPSHOT_STALE");
  const items = normalizeQuality102SymbolItems(parsed.items);
  if (!items.length) throw new Error("Q102_DECISION_SNAPSHOT_EMPTY");
  return { capturedAt, items };
}

async function readSnapshot(path: string): Promise<PersistedSnapshot> {
  return JSON.parse(await readFile(path, "utf8")) as PersistedSnapshot;
}

export function resolveQuality102RuntimeSha(runtime: Quality102RuntimeIdentity): string {
  if (runtime.status !== "LIVE") throw new Error(`Q102_RUNTIME_STATUS_${runtime.status}`);
  const runtimeSha = String(runtime.runtimeSha || "").trim();
  const expectedReleaseSha = String(runtime.expectedReleaseSha || "").trim();
  if (!SHA_RE.test(runtimeSha) || !SHA_RE.test(expectedReleaseSha)) {
    throw new Error("Q102_RUNTIME_SHA_INVALID");
  }
  if (runtime.releaseShaVerified !== true || runtimeSha.toLowerCase() !== expectedReleaseSha.toLowerCase()) {
    throw new Error("Q102_RUNTIME_SHA_UNVERIFIED");
  }
  return runtimeSha;
}

export async function loadQuality102SymbolObservability(
  options: Quality102SymbolObservabilityOptions = {},
): Promise<Quality102SymbolSnapshot> {
  const runtime = await (options.loadRuntime ?? loadQuality102RuntimeObservability)();
  if(runtime.status==="POSITION_HELD") {
    const productionSha=String(runtime.runtimeSha||"");
    if(!SHA_RE.test(productionSha)||runtime.expectedReleaseSha!==productionSha||runtime.releaseShaVerified!==true) throw new Error("Q102_HELD_SHA_UNVERIFIED");
    return {ok:true,readOnly:true,tradingMutation:0,capturedAt:new Date().toISOString(),
      rankingAvailable:false,observationMode:"POSITION_HELD",snapshotSource:"decision",
      productionSha,selectorMode:"CAUSAL_V4",referenceTs:0,
      selectedReason:"保有枠を1件使用中のため、新規銘柄の選定は行っていません。決済判定と保護STOPの照合を継続しています。",items:[]};
  }
  if(runtime.status==="MONITOR_ONLY") {
    const productionSha=String(runtime.runtimeSha||"");
    if(!SHA_RE.test(productionSha)||runtime.expectedReleaseSha!==productionSha||runtime.releaseShaVerified!==true) throw new Error("Q102_MONITOR_SHA_UNVERIFIED");
    return {ok:true,readOnly:true,tradingMutation:0,capturedAt:new Date().toISOString(),
      rankingAvailable:false,observationMode:"MONITOR_ONLY",snapshotSource:"decision",
      productionSha,selectorMode:"CAUSAL_V4",referenceTs:0,
      selectedReason:"監視稼働中・新規注文停止。今回の通貨別売買判定は未実施です。",items:[]};
  }
  const productionSha = resolveQuality102RuntimeSha(runtime);
  const rankingPath = options.rankingPath || process.env.QUALITY102_RANKING_SNAPSHOT_PATH || DEFAULT_RANKING_SNAPSHOT_PATH;
  const decisionPath = options.decisionPath || process.env.QUALITY102_DECISION_SNAPSHOT_PATH || DEFAULT_DECISION_SNAPSHOT_PATH;

  let parsed: PersistedSnapshot | undefined;
  let source: Quality102SymbolSnapshot["snapshotSource"] = "decision";
  let rankingError: unknown;
  try {
    const candidate = await readSnapshot(rankingPath);
    validateSnapshot(candidate, productionSha);
    parsed = candidate;
    source = "ranking";
  } catch (error) {
    rankingError = error;
  }
  if (!parsed) {
    try {
      const candidate = await readSnapshot(decisionPath);
      validateSnapshot(candidate, productionSha);
      parsed = candidate;
      source = "decision";
    } catch (decisionError) {
      throw new Error(`Q102_OBSERVABILITY_UNAVAILABLE:ranking=${rankingError instanceof Error ? rankingError.message : String(rankingError)};decision=${decisionError instanceof Error ? decisionError.message : String(decisionError)}`);
    }
  }

  const { capturedAt, items } = validateSnapshot(parsed, productionSha);
  const rankingAvailable = source === "ranking"
    && parsed.schemaVersion === 2
    && parsed.rankingModelVersion === "Q102_PROXIMITY_V1"
    && items.some((item) => Number.isFinite(item.rankingScore));

  return {
    ok: true,
    readOnly: true,
    tradingMutation: 0,
    capturedAt,
    ...(parsed.rankingCapturedAt ? { rankingCapturedAt: String(parsed.rankingCapturedAt) } : {}),
    ...(parsed.observerCommitSha ? { observerCommitSha: String(parsed.observerCommitSha) } : {}),
    ...(parsed.rankingModelVersion ? { rankingModelVersion: String(parsed.rankingModelVersion) } : {}),
    rankingAvailable,
    snapshotSource: source,
    productionSha,
    selectorMode: parsed.selectorMode || "CAUSAL_V4",
    referenceTs: Number(parsed.referenceTs || 0),
    ...(parsed.selectedSymbol ? { selectedSymbol: String(parsed.selectedSymbol).toUpperCase() } : {}),
    ...(parsed.selectedFamily ? { selectedFamily: String(parsed.selectedFamily) } : {}),
    selectedReason: String(parsed.selectedReason || ""),
    items,
  };
}
