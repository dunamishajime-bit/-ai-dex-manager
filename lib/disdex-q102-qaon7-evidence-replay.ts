import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import {gunzip} from "node:zlib";
import {promisify} from "node:util";
import {QAON7_POLICY, type QaonPrediction} from "./disdex-q102-qaon7-observation";
import {toQaon7ObservationDecision, type Qaon7ObservationDecision} from "./disdex-q102-qaon7-adapter";

const unzip = promisify(gunzip);

export type Qaon7ResearchReplay = Readonly<{
  schema: "q102-qaon7-real-data-replay/v1";
  evidence: Readonly<{featureRows: number; predictionRows: number; rawSignals: number; selectedSignals: number; q102CandidateRows: number; qaon7CandidateRows: number}>;
  observation: Qaon7ObservationDecision;
  source: Readonly<{parityPath: string; tapePath: string; orderAuthority: false; venueFillCertified: false}>;
}>;

function readNumber(value: unknown, field: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Error(`QAON7_RESEARCH_${field.toUpperCase()}_INVALID`);
  return value;
}

export async function replayQaon7ResearchEvidence(input: Readonly<{
  parityPath: string;
  tapePath: string;
  now: number;
}>): Promise<Qaon7ResearchReplay> {
  if (!Number.isSafeInteger(input.now) || input.now <= 0) throw new Error("QAON7_RESEARCH_CLOCK_INVALID");
  const parityPath = resolve(input.parityPath);
  const tapePath = resolve(input.tapePath);
  const parity = JSON.parse(await readFile(parityPath, "utf8")) as Record<string, unknown>;
  if (parity.schema !== "qaon7-native-observation-parity/v1" || parity.orderAuthority !== false || parity.venueFillCertified !== false) throw new Error("QAON7_RESEARCH_PARITY_UNSAFE");
  const featureRows = readNumber(parity.matchedFeatures, "matched_features");
  const predictionRows = readNumber(parity.matchedPrediction, "matched_prediction");
  const rawSignals = readNumber(parity.rawSignals, "raw_signals");
  const selectedSignals = readNumber(parity.selected, "selected");
  if (featureRows !== 2_438 || predictionRows !== 2_438 || rawSignals !== 68 || selectedSignals !== 54 || parity.originalFeatureRows !== 2_438 || parity.originalSelected !== 54) throw new Error("QAON7_RESEARCH_PARITY_COUNTS_MISMATCH");
  const signals = Array.isArray(parity.allSignals) ? parity.allSignals : [];
  const selected = Array.isArray(parity.selectedRows) ? parity.selectedRows : [];
  if (signals.length !== rawSignals || selected.length !== selectedSignals) throw new Error("QAON7_RESEARCH_SIGNAL_ROWS_MISMATCH");
  const compressed = await readFile(tapePath);
  const tape = JSON.parse((await unzip(compressed)).toString("utf8")) as Record<string, unknown>;
  if (!Array.isArray(tape.candidates)) throw new Error("QAON7_RESEARCH_TAPE_MISSING");
  const q102Candidates = tape.candidates.filter((candidate) => candidate && typeof candidate === "object" && (candidate as Record<string, unknown>).runner === "Q102");
  const qaon7Candidates = q102Candidates.filter((candidate) => (candidate as Record<string, unknown>).route === QAON7_POLICY.route);
  if (qaon7Candidates.length !== selectedSignals) throw new Error("QAON7_RESEARCH_CANDIDATE_ROWS_MISMATCH");
  const first = signals.find((signal) => signal && typeof signal === "object" && typeof (signal as Record<string, unknown>).pred === "number") as Record<string, unknown> | undefined;
  if (!first) throw new Error("QAON7_RESEARCH_PREDICTION_ROWS_MISSING");
  const pred = readNumber(first.pred, "prediction");
  const agree = readNumber(first.agree, "agreement");
  const side = first.side === "LONG" || first.side === "SHORT" ? first.side : null;
  const prediction: QaonPrediction = {pred, agree, side, trainingCount: featureRows};
  const observation = toQaon7ObservationDecision({now: input.now, prediction, activePosition: false, unresolvedPendingEntry: false});
  return {
    schema: "q102-qaon7-real-data-replay/v1",
    evidence: {featureRows, predictionRows, rawSignals, selectedSignals, q102CandidateRows: q102Candidates.length, qaon7CandidateRows: qaon7Candidates.length},
    observation,
    source: {parityPath, tapePath, orderAuthority: false, venueFillCertified: false},
  };
}
