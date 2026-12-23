/**
 * Pure notification recovery over deployed H48/V4 ownership documents.
 *
 * This module has no filesystem, environment, network, venue client or mail
 * dependency. Candidates authorize a GET lookup only; they never prove a fill.
 * A caller supplies a fresh signed getOrder response and the clock after GET.
 */
import { createHash } from "node:crypto";

export type RecoveryRunner = "HYPE" | "V4";
export type RecoveryAction = "ENTRY" | "EXIT" | "STOP" | "TAKE_PROFIT";
export type RecoveryOrderType = "MARKET" | "STOP_MARKET" | "TAKE_PROFIT_MARKET";

export interface RecoveryClock { baselineAt: number; nowMs: number }

export interface RecoveryOrderCandidate {
  runner: RecoveryRunner;
  strategyId: "HYPE_LONG" | "V12_V4";
  sourceSha: string;
  identitySourceSha: string;
  symbol: string;
  clientOrderId: string;
  action: RecoveryAction;
  side: "BUY" | "SELL";
  reduceOnly: boolean;
  /** Quantity bound from durable ownership, before possible venue normalization. */
  quantity: number;
  /** A settled H48 entry retains executed size, not its original requested size. */
  confirmedEntryQuantity?: number;
  /** Changes when a durable intent is corrected, including after terminality. */
  ownerUpdatedAt?: number;
  /** Exact durable cancellation of a zero-execution V4 entry without a venue order ID. */
  cancelledEntryAt?: number;
  /** Earliest order update that this durable ownership can attest. */
  notBefore: number;
  /** Only local wall-clock records allow bounded venue clock skew. Omitted means exact. */
  notBeforeClock?: "LOCAL" | "POLICY";
  expectedOrderType: RecoveryOrderType;
  expectedStopPrice?: number;
  venueOrderId?: string;
  positionId?: string;
  planSha256?: string;
  legId?: string;
  sequence?: number;
  evidence: string[];
}

export interface RecoveryIssue {
  runner: RecoveryRunner;
  reason: string;
  retryable: boolean;
  clientOrderId?: string;
  inputIndex?: number;
}

export interface RecoveryCandidateCollection {
  candidates: RecoveryOrderCandidate[];
  issues: RecoveryIssue[];
}

/** Structural match for the existing trade-fill-notification event schema. */
export interface RecoveredTradeFillEvent {
  schemaVersion: 1;
  strategyId: string;
  eventType: "ENTRY_FILL" | "EXIT_FILL";
  symbol: string;
  side: "BUY" | "SELL";
  reduceOnly: boolean;
  status: "FILLED" | "PARTIALLY_FILLED" | "CANCELED" | "EXPIRED";
  requestId: string;
  orderId: string;
  clientOrderId: string;
  executedQuantity: number;
  averagePrice: number;
  quoteQuantity: number;
  executedAt: string;
  reason: string;
  metadata: Record<string, unknown>;
}

export type RecoveryFillResult =
  | { kind: "event"; event: RecoveredTradeFillEvent; terminal: boolean }
  | { kind: "skip"; reason: string; terminal: boolean }
  | { kind: "error"; reason: string; retryable: boolean };

export interface HypeRecoveryInput extends RecoveryClock {
  sourceSha: string;
  planSha256: string;
  stopIntents: unknown[];
  journal?: unknown;
}

export interface V4RecoveryInput extends RecoveryClock {
  sourceSha: string;
  execution: unknown;
}

type Row = Record<string, unknown>;
const SHA = /^[0-9a-f]{40}$/;
const HASH = /^[0-9a-f]{64}$/;
const SYMBOL = /^[A-Z0-9]+$/;
const HOUR = 3_600_000;
const LOCAL_ORDER_CLOCK_SKEW_MS = 2_000;
const VENUE_ORDER_TIME_SKEW_MS = 2_000;
const ACTIONS: readonly RecoveryAction[] = ["ENTRY", "EXIT", "STOP", "TAKE_PROFIT"];
const TRADE_PROOF_LOOKBACK_MS = 5 * 60_000;
export const RECOVERY_TRADE_PAGE_LIMIT = 100;
export type RecoveryTradeWindow = { startTime: number; endTime: number; limit: typeof RECOVERY_TRADE_PAGE_LIMIT };


class EvidenceError extends Error {
  constructor(readonly reason: string, readonly retryable = false) { super(reason); }
}

function requireEvidence(value: unknown, reason: string, retryable = false): asserts value {
  if (!value) throw new EvidenceError(reason, retryable);
}
function row(value: unknown, reason: string): Row {
  requireEvidence(value !== null && typeof value === "object" && !Array.isArray(value), reason);
  return value as Row;
}
function positive(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}
function timestamp(value: unknown): value is number {
  return positive(value) && Number.isSafeInteger(value);
}
function hash(value: string, length: number) {
  return createHash("sha256").update(value).digest("hex").slice(0, length);
}
function clock(input: RecoveryClock) {
  requireEvidence(timestamp(input.nowMs) && Number.isSafeInteger(input.baselineAt)
    && input.baselineAt >= 0 && input.baselineAt <= input.nowMs, "INVALID_CLOCK");
}
function caught(error: unknown): { reason: string; retryable: boolean } {
  return error instanceof EvidenceError
    ? { reason: error.reason, retryable: error.retryable }
    : { reason: "INVALID_EVIDENCE", retryable: false };
}
function quantityTolerance(quantity: number) { return Math.max(1e-8, quantity * 1e-8); }
function numeric(value: unknown, reason: string): number {
  requireEvidence(typeof value === "number" || typeof value === "string"
    && /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(value.trim()), reason);
  const result = Number(value);
  requireEvidence(Number.isFinite(result), reason);
  return result;
}
function displayedPriceQuantum(value: unknown): number {
  // Keep both venue-supplied price and quote unchanged for existing dedupe.
  // Permit rounding OR truncation within one displayed price unit instead of
  // pretending that a six-decimal average is an infinitely precise average.
  const [mantissa, exponentText] = String(value).trim().toLowerCase().split("e");
  const decimals = mantissa.includes(".") ? mantissa.length - mantissa.indexOf(".") - 1 : 0;
  const quantum = 10 ** (Number(exponentText ?? 0) - decimals);
  return Number.isFinite(quantum) && quantum > 0 ? quantum : 0;
}
function orderId(value: unknown, reason: string): string {
  if (typeof value === "number") {
    requireEvidence(Number.isSafeInteger(value) && value > 0, reason);
    return String(value);
  }
  requireEvidence(typeof value === "string" && /^[1-9][0-9]*$/.test(value), reason);
  return value;
}
function typeFor(action: RecoveryAction): RecoveryOrderType {
  return action === "STOP" ? "STOP_MARKET" : action === "TAKE_PROFIT" ? "TAKE_PROFIT_MARKET" : "MARKET";
}
function hypeId(sourceSha: string, positionId: string, action: "ENTRY" | "EXIT" | "STOP") {
  const prefix = action === "ENTRY" ? "h48e-" : action === "EXIT" ? "h48x-" : "h48s-";
  return prefix + hash(`${sourceSha}|${positionId}|${action === "STOP" ? "STOP8" : action}`, 30);
}
function v4Id(sourceSha: string, legId: string, action: RecoveryAction, sequence: number) {
  return "v12-v4-" + hash(JSON.stringify([sourceSha, legId, action, sequence]), 28);
}
function hypeEntryTs(positionId: unknown): number {
  requireEvidence(typeof positionId === "string", "HYPE_POSITION_ID_INVALID");
  const match = /^H48\|HYPEUSDT\|([1-9][0-9]*)$/.exec(positionId);
  requireEvidence(match, "HYPE_POSITION_ID_INVALID");
  const entryTs = Number(match[1]);
  requireEvidence(timestamp(entryTs) && entryTs % (6 * HOUR) === 0, "HYPE_POSITION_TIME_INVALID");
  return entryTs;
}
function hypeContract(value: unknown, sourceSha: string): { positionId: string; entryTs: number; exitTs: number } {
  const c = row(value, "HYPE_CONTRACT_MISSING");
  const entryTs = hypeEntryTs(c.positionId);
  requireEvidence(c.schemaVersion === 1 && c.kind === "H48_TIME_ONLY"
    && c.route === "HYPE_REDESIGN_CAUSAL_H48R4_WSIG" && c.sourceSha === sourceSha
    && c.logicalEntryTs === entryTs && c.logicalExitTs === entryTs + 48 * HOUR,
  "HYPE_CONTRACT_INVALID");
  return { positionId: c.positionId as string, entryTs, exitTs: entryTs + 48 * HOUR };
}

/** Contradictory ownership for one CID invalidates that CID, rather than winning by file order. */
function accumulator(runner: RecoveryRunner, issues: RecoveryIssue[]) {
  const candidates = new Map<string, RecoveryOrderCandidate>();
  const conflicted = new Set<string>();
  function add(candidate: RecoveryOrderCandidate) {
    const cid = candidate.clientOrderId;
    if (conflicted.has(cid)) return;
    const prior = candidates.get(cid);
    if (!prior) { candidates.set(cid, candidate); return; }
    const left = { ...prior, evidence: [], notBefore: 0, notBeforeClock: "POLICY" };
    const right = { ...candidate, evidence: [], notBefore: 0, notBeforeClock: "POLICY" };
    if (JSON.stringify(left) !== JSON.stringify(right)) {
      candidates.delete(cid); conflicted.add(cid);
      issues.push({ runner, reason: "CONFLICTING_OWNERSHIP", retryable: true, clientOrderId: cid });
      return;
    }
    const latest = prior.notBefore > candidate.notBefore ? prior : candidate;
    const notBeforeClock = prior.notBefore === candidate.notBefore
      && (prior.notBeforeClock !== "LOCAL" || candidate.notBeforeClock !== "LOCAL")
      ? "POLICY" : latest.notBeforeClock ?? "POLICY";
    candidates.set(cid, { ...prior, notBefore: latest.notBefore, notBeforeClock,
      evidence: [...new Set([...prior.evidence, ...candidate.evidence])].sort() });
  }
  return { add, values: () => [...candidates.values()].sort((a, b) => a.clientOrderId.localeCompare(b.clientOrderId)) };
}

function hypeCandidate(input: HypeRecoveryInput, positionId: string, quantity: number,
  action: "ENTRY" | "EXIT" | "STOP", notBefore: number, evidence: string,
  expectedStopPrice?: number, confirmedEntry = false, localClockBound = false): RecoveryOrderCandidate {
  return {
    runner: "HYPE", strategyId: "HYPE_LONG", sourceSha: input.sourceSha, identitySourceSha: input.sourceSha,
    symbol: "HYPEUSDT", clientOrderId: hypeId(input.sourceSha, positionId, action), action,
    side: action === "ENTRY" ? "BUY" : "SELL", reduceOnly: action !== "ENTRY",
    quantity, notBefore, notBeforeClock: localClockBound ? "LOCAL" : "POLICY", expectedOrderType: typeFor(action),
    ...(confirmedEntry ? { confirmedEntryQuantity: quantity } : {}),
    ...(expectedStopPrice === undefined ? {} : { expectedStopPrice }),
    positionId, planSha256: input.planSha256, evidence: [evidence],
  };
}

export function collectHypeRecoveryCandidates(input: HypeRecoveryInput): RecoveryCandidateCollection {
  const issues: RecoveryIssue[] = [];
  const out = accumulator("HYPE", issues);
  try {
    clock(input);
    requireEvidence(SHA.test(input.sourceSha) && HASH.test(input.planSha256), "HYPE_SCOPE_INVALID");
    requireEvidence(Array.isArray(input.stopIntents), "HYPE_STOP_INPUT_INVALID");
  } catch (error) { return { candidates: [], issues: [{ runner: "HYPE", ...caught(error) }] }; }

  for (let inputIndex = 0; inputIndex < input.stopIntents.length; inputIndex++) {
    try {
      const s = row(input.stopIntents[inputIndex], "HYPE_STOP_INTENT_INVALID");
      const entryTs = hypeEntryTs(s.positionId);
      requireEvidence(s.schema === "disdex-h48-stop8-intent/v1" && s.sourceSha === input.sourceSha
        && s.planSha256 === input.planSha256, "HYPE_STOP_SCOPE_MISMATCH");
      const positionId = s.positionId as string;
      requireEvidence(s.entryClientOrderId === hypeId(input.sourceSha, positionId, "ENTRY")
        && s.stopClientOrderId === hypeId(input.sourceSha, positionId, "STOP"), "HYPE_STOP_IDENTITY_MISMATCH");
      requireEvidence(positive(s.quantity) && positive(s.entryPrice) && positive(s.tickSize)
        && s.tickSize < s.entryPrice && positive(s.stopPrice), "HYPE_STOP_NUMBERS_INVALID");
      const expectedPrice = Number((Math.ceil(s.entryPrice * 0.92 / s.tickSize - 1e-10) * s.tickSize).toPrecision(14));
      requireEvidence(s.stopPrice === expectedPrice && s.stopPrice < s.entryPrice, "HYPE_STOP_PRICE_INVALID");
      requireEvidence(["PREPARED", "SUBMITTED", "CONFIRMED", "MANUAL_REVIEW"].includes(String(s.stage))
        && timestamp(s.issuedAt) && s.issuedAt >= entryTs && s.issuedAt <= input.nowMs, "HYPE_STOP_TIME_INVALID");
      requireEvidence(s.stage === "PREPARED" ? s.submittedAt === null && s.confirmedAt === null
        : timestamp(s.submittedAt) && s.submittedAt >= s.issuedAt && s.submittedAt <= input.nowMs,
      "HYPE_STOP_SUBMISSION_INVALID");
      requireEvidence(s.stage === "CONFIRMED" ? timestamp(s.confirmedAt)
        && s.confirmedAt >= Number(s.submittedAt) && s.confirmedAt <= input.nowMs : s.confirmedAt === null,
      "HYPE_STOP_CONFIRMATION_INVALID");
      out.add(hypeCandidate(input, positionId, s.quantity, "ENTRY", entryTs, "HYPE_STOP8_INTENT", undefined, true));
      out.add(hypeCandidate(input, positionId, s.quantity, "EXIT", entryTs + 48 * HOUR, "HYPE_STOP8_INTENT"));
      if (s.stage !== "PREPARED") out.add(hypeCandidate(input, positionId, s.quantity, "STOP",
        Number(s.submittedAt), "HYPE_STOP8_INTENT", s.stopPrice, false, true));
    } catch (error) { issues.push({ runner: "HYPE", ...caught(error), inputIndex }); }
  }

  if (input.journal !== undefined && input.journal !== null) {
    try {
      const j = row(input.journal, "HYPE_JOURNAL_INVALID");
      requireEvidence(j.schema === "disdex-h48-native-execution-journal/v1" && j.sourceSha === input.sourceSha
        && Number.isInteger(j.revision) && Number(j.revision) >= 0
        && ["FLAT", "ENTRY_PENDING", "OPEN", "EXIT_PENDING", "MANUAL_REVIEW"].includes(String(j.mode)),
      "HYPE_JOURNAL_SCOPE_INVALID");
      const research = row(j.research, "HYPE_RESEARCH_INVALID");
      requireEvidence(research.schema === "disdex-h48-r4-wsig-research-sequence/v1"
        && research.sourceSha === input.sourceSha, "HYPE_RESEARCH_SCOPE_INVALID");
      requireEvidence(j.mode !== "FLAT" || j.position === null && j.pending === null, "HYPE_FLAT_CONTRADICTION");
      requireEvidence(j.mode !== "OPEN" || j.position !== null && j.pending === null, "HYPE_OPEN_CONTRADICTION");
      const local: RecoveryOrderCandidate[] = [];
      let positionContract: ReturnType<typeof hypeContract> | undefined;
      let positionQuantity: number | undefined;
      if (j.position !== null && j.position !== undefined) {
        const p = row(j.position, "HYPE_POSITION_INVALID");
        const c = hypeContract(p.contract, input.sourceSha);
        requireEvidence(positive(p.quantity) && positive(p.entryPrice) && timestamp(p.observedAt)
          && p.observedAt >= c.entryTs && p.observedAt <= input.nowMs
          && p.entryClientOrderId === hypeId(input.sourceSha, c.positionId, "ENTRY"), "HYPE_POSITION_INVALID");
        positionContract = c; positionQuantity = p.quantity;
        local.push(hypeCandidate(input, c.positionId, p.quantity, "ENTRY", c.entryTs, "HYPE_EXECUTION_JOURNAL", undefined, true));
        local.push(hypeCandidate(input, c.positionId, p.quantity, "EXIT", c.exitTs, "HYPE_EXECUTION_JOURNAL"));
      }
      if (j.pending !== null && j.pending !== undefined) {
        const p = row(j.pending, "HYPE_PENDING_INVALID");
        const c = hypeContract(p.contract, input.sourceSha);
        requireEvidence((p.phase === "ENTRY" || p.phase === "EXIT")
          && (p.stage === "PREPARED" || p.stage === "SUBMITTED") && positive(p.quantity)
          && positive(p.referencePrice) && typeof p.certificateSha256 === "string" && HASH.test(p.certificateSha256)
          && timestamp(p.preparedAt) && p.preparedAt >= (p.phase === "ENTRY" ? c.entryTs : c.exitTs)
          && p.preparedAt <= input.nowMs && timestamp(p.authorizationExpiresAt)
          && p.authorizationExpiresAt > p.preparedAt
          && p.clientOrderId === hypeId(input.sourceSha, c.positionId, p.phase), "HYPE_PENDING_INVALID");
        requireEvidence(j.mode === "MANUAL_REVIEW" || j.mode === (p.phase === "ENTRY" ? "ENTRY_PENDING" : "EXIT_PENDING"),
          "HYPE_PENDING_MODE_MISMATCH");
        requireEvidence(p.phase === "ENTRY" ? positionContract === undefined
          : positionContract?.positionId === c.positionId && positionQuantity === p.quantity, "HYPE_PENDING_OWNER_MISMATCH");
        requireEvidence(p.stage === "PREPARED" ? p.submittedAt === null : timestamp(p.submittedAt)
          && p.submittedAt >= p.preparedAt && p.submittedAt < p.authorizationExpiresAt && p.submittedAt <= input.nowMs,
        "HYPE_PENDING_SUBMISSION_INVALID");
        if (p.stage === "SUBMITTED") local.push(hypeCandidate(input, c.positionId, p.quantity, p.phase,
          Number(p.submittedAt), "HYPE_EXECUTION_JOURNAL", undefined, false, true));
      } else requireEvidence(j.mode !== "ENTRY_PENDING" && j.mode !== "EXIT_PENDING", "HYPE_PENDING_MISSING");
      for (const candidate of local) out.add(candidate);
    } catch (error) { issues.push({ runner: "HYPE", ...caught(error) }); }
  }
  return { candidates: out.values(), issues };
}

function cancelledV4EntryAt(leg: Row, intent: Row, journal: unknown[]): number | undefined {
  if (intent.action !== "ENTRY" || intent.stage !== "TERMINAL" || intent.venueOrderId !== undefined
    || leg.status !== "CANCELLED" || leg.qty !== 0 || leg.entryNotional !== 0
    || leg.reservationUsd !== 0 || leg.exitRemainingQty !== 0
    || !timestamp(intent.createdAt) || !timestamp(intent.updatedAt)) return;
  let terminal: number | undefined;
  for (const value of journal) {
    if (!value || typeof value !== "object") continue;
    const event = value as Row;
    if (event.id !== leg.id) continue;
    if (event.type === "ENTRY_FILL" || event.type === "EXIT_FILL") return;
    if (event.type !== "ENTRY_TERMINAL") continue;
    if (terminal !== undefined || !timestamp(event.ts) || event.ts < intent.createdAt
      || event.ts > intent.updatedAt + LOCAL_ORDER_CLOCK_SKEW_MS) return;
    terminal = event.ts;
  }
  return terminal;
}

// Only a completed, bounded signed page covering the candidate's whole
// submission window can retire an unlisted, locally cancelled entry.
export function cancelledEntryTradeWindow(c: RecoveryOrderCandidate, now: number): RecoveryTradeWindow | undefined {
  if (c.runner !== "V4" || c.action !== "ENTRY" || c.venueOrderId !== undefined
    || !timestamp(c.cancelledEntryAt) || !timestamp(c.ownerUpdatedAt)
    || c.cancelledEntryAt < c.notBefore || c.cancelledEntryAt > c.ownerUpdatedAt + LOCAL_ORDER_CLOCK_SKEW_MS
    || c.ownerUpdatedAt - c.notBefore > 6 * HOUR) return;
  const startTime = c.notBefore - LOCAL_ORDER_CLOCK_SKEW_MS;
  const endTime = Math.max(c.cancelledEntryAt, c.ownerUpdatedAt) + LOCAL_ORDER_CLOCK_SKEW_MS;
  if (startTime <= 0 || endTime > now) return;
  return { startTime, endTime, limit: RECOVERY_TRADE_PAGE_LIMIT };
}

export function triggeredStopTradeWindow(c: RecoveryOrderCandidate, signedOrder: unknown, now: number): RecoveryTradeWindow | undefined {
  const at = Number((signedOrder as Row | null)?.updateTime);
  if (!timestamp(at) || at > now) return;
  const startTime = Math.max(c.notBefore - LOCAL_ORDER_CLOCK_SKEW_MS, at - TRADE_PROOF_LOOKBACK_MS);
  const endTime = Math.min(now, at + VENUE_ORDER_TIME_SKEW_MS);
  return startTime <= endTime ? { startTime, endTime, limit: RECOVERY_TRADE_PAGE_LIMIT } : undefined;
}

function verifyTriggeredV4StopTrades(c: RecoveryOrderCandidate, order: Row, trades: unknown,
  updatedAt: number, executed: number, quoteQuantity: number, now: number): number {
  requireEvidence(trades !== undefined, "SIGNED_TRIGGERED_STOP_FILLS_REQUIRED", true);
  const window = triggeredStopTradeWindow(c, order, now);
  requireEvidence(window && Array.isArray(trades) && trades.length < window.limit,
    "SIGNED_TRIGGERED_STOP_TRADE_PAGE_INCOMPLETE", true);
  const fills = (trades as Row[]).filter(t => t && String(t.orderId) === c.venueOrderId);
  const ids = new Set<string>();
  let quantity = 0, quote = 0;
  let latestFill = 0;
  for (const f of fills) {
    const id = orderId(f.id, "SIGNED_TRIGGERED_STOP_TRADE_ID_INVALID");
    const qty = numeric(f.qty, "SIGNED_TRIGGERED_STOP_TRADE_QUANTITY_INVALID");
    const price = numeric(f.price, "SIGNED_TRIGGERED_STOP_TRADE_PRICE_INVALID");
    const at = numeric(f.time, "SIGNED_TRIGGERED_STOP_TRADE_TIME_INVALID");
    requireEvidence(!ids.has(id) && f.symbol === c.symbol && f.side === c.side
      && f.positionSide === "BOTH" && qty > 0 && price > 0 && timestamp(at)
      && at >= window.startTime && at <= window.endTime, "SIGNED_TRIGGERED_STOP_TRADE_IDENTITY_MISMATCH");
    ids.add(id); quantity += qty; quote += qty * price;
    latestFill = Math.max(latestFill, at);
  }
  requireEvidence(ids.size > 0 && Math.abs(quantity - executed) <= quantityTolerance(executed)
    && Math.abs(quote - quoteQuantity) <= Math.max(1e-6, quoteQuantity * 1e-8)
    && Math.abs(latestFill - updatedAt) <= VENUE_ORDER_TIME_SKEW_MS,
    "SIGNED_TRIGGERED_STOP_TRADE_TOTAL_MISMATCH", true);
  return ids.size;
}

export function collectV4RecoveryCandidates(input: V4RecoveryInput): RecoveryCandidateCollection {
  const issues: RecoveryIssue[] = [];
  const out = accumulator("V4", issues);
  let doc: Row, legs: Row, intents: Row, lineage: string[], journal: unknown[];
  try {
    clock(input);
    requireEvidence(SHA.test(input.sourceSha), "V4_SCOPE_INVALID");
    doc = row(input.execution, "V4_DOCUMENT_INVALID");
    requireEvidence(doc.schema === 2 && doc.releaseSha === input.sourceSha
      && Number.isInteger(doc.revision) && Number(doc.revision) >= 0, "V4_SCOPE_MISMATCH");
    const legacy = doc.legacyReleaseShas ?? [];
    requireEvidence(Array.isArray(legacy) && legacy.every(value => typeof value === "string"
      && SHA.test(value) && value !== input.sourceSha) && new Set(legacy).size === legacy.length, "V4_LINEAGE_INVALID");
    lineage = [input.sourceSha, ...legacy as string[]];
    const state = row(doc.state, "V4_STATE_INVALID");
    requireEvidence(Array.isArray(state.journal), "V4_JOURNAL_INVALID");
    journal = state.journal;
    legs = row(state.legs, "V4_LEGS_INVALID");
    intents = row(doc.intents, "V4_INTENTS_INVALID");
    row(doc.protections, "V4_PROTECTIONS_INVALID");
  } catch (error) { return { candidates: [], issues: [{ runner: "V4", ...caught(error) }] }; }

  for (const [clientOrderId, value] of Object.entries(intents)) {
    try {
      const i = row(value, "V4_INTENT_INVALID");
      requireEvidence(i.clientOrderId === clientOrderId && typeof i.legId === "string" && i.legId.length > 0
        && ACTIONS.includes(i.action as RecoveryAction) && Number.isInteger(i.sequence) && Number(i.sequence) >= 0
        && ["PREPARED", "SUBMITTING", "UNKNOWN", "ACKNOWLEDGED", "TERMINAL"].includes(String(i.stage))
        && timestamp(i.createdAt) && timestamp(i.updatedAt) && i.updatedAt >= i.createdAt
        && i.updatedAt <= input.nowMs, "V4_INTENT_INVALID");
      const action = i.action as RecoveryAction, sequence = i.sequence as number, legId = i.legId;
      const identities = lineage.filter(sha => v4Id(sha, legId, action, sequence) === clientOrderId);
      requireEvidence(identities.length === 1, "V4_CLIENT_ID_MISMATCH");
      const c = row(i.command, "V4_COMMAND_MISSING");
      const leg = row(legs[legId], "V4_OWNER_LEG_MISSING");
      const owner = row(leg.candidate, "V4_OWNER_CANDIDATE_MISSING");
      requireEvidence(leg.id === legId && c.legId === legId && c.action === action && c.sequence === sequence
        && typeof c.symbol === "string" && SYMBOL.test(c.symbol) && c.symbol === owner.symbol
        && (c.positionSide === "LONG" || c.positionSide === "SHORT") && c.positionSide === owner.effectiveSide
        && positive(c.quantity) && positive(c.price) && timestamp(c.signalTs)
        && timestamp(leg.entryTs) && c.signalTs >= leg.entryTs && c.signalTs <= i.createdAt,
      "V4_COMMAND_OWNER_MISMATCH");
      const venueOrderId = i.venueOrderId === undefined ? undefined : orderId(i.venueOrderId, "V4_VENUE_ORDER_ID_INVALID");
      // The durable dispatcher writes SUBMITTING before any transport call.
      if (i.stage === "PREPARED") continue;
      // A historical terminal intent cannot acquire a new execution. Preserve
      // all nonterminal ownership, including stops created before activation.
      // A later durable correction advances updatedAt and becomes eligible.
      if (i.stage === "TERMINAL" && i.updatedAt < input.baselineAt) continue;
      const side = action === "ENTRY" ? (c.positionSide === "LONG" ? "BUY" : "SELL")
        : (c.positionSide === "LONG" ? "SELL" : "BUY");
      const cancelledEntryAt = cancelledV4EntryAt(leg, i, journal);
      out.add({ runner: "V4", strategyId: "V12_V4", sourceSha: input.sourceSha,
        identitySourceSha: identities[0], symbol: c.symbol, clientOrderId, action, side,
        reduceOnly: action !== "ENTRY", quantity: c.quantity, notBefore: i.createdAt, notBeforeClock: "LOCAL",
        ownerUpdatedAt: i.updatedAt,
        ...(cancelledEntryAt === undefined ? {} : { cancelledEntryAt }),
        expectedOrderType: typeFor(action),
        ...(action === "STOP" || action === "TAKE_PROFIT" ? { expectedStopPrice: c.price } : {}),
        ...(venueOrderId === undefined ? {} : { venueOrderId }), legId, sequence,
        evidence: ["V4_DURABLE_INTENT"],
      });
    } catch (error) { issues.push({ runner: "V4", ...caught(error), clientOrderId }); }
  }
  return { candidates: out.values(), issues };
}

function validateCandidate(c: RecoveryOrderCandidate) {
  requireEvidence(c && (c.runner === "HYPE" || c.runner === "V4") && SHA.test(c.sourceSha)
    && SHA.test(c.identitySourceSha) && typeof c.symbol === "string" && SYMBOL.test(c.symbol)
    && ACTIONS.includes(c.action) && positive(c.quantity) && timestamp(c.notBefore)
    && (c.notBeforeClock === undefined || c.notBeforeClock === "LOCAL" || c.notBeforeClock === "POLICY")
    && c.reduceOnly === (c.action !== "ENTRY") && c.expectedOrderType === typeFor(c.action)
    && (c.side === "BUY" || c.side === "SELL") && Array.isArray(c.evidence) && c.evidence.length > 0,
  "INVALID_RECOVERY_CANDIDATE");
  if (c.runner === "HYPE") {
    const entryTs = hypeEntryTs(c.positionId);
    requireEvidence(c.strategyId === "HYPE_LONG" && c.symbol === "HYPEUSDT"
      && c.identitySourceSha === c.sourceSha && c.action !== "TAKE_PROFIT"
      && typeof c.planSha256 === "string" && HASH.test(c.planSha256)
      && c.clientOrderId === hypeId(c.sourceSha, c.positionId!, c.action)
      && c.side === (c.action === "ENTRY" ? "BUY" : "SELL")
      && c.notBefore >= (c.action === "EXIT" ? entryTs + 48 * HOUR : entryTs), "INVALID_HYPE_CANDIDATE");
  } else {
    requireEvidence(c.strategyId === "V12_V4" && typeof c.legId === "string" && c.legId.length > 0
      && Number.isInteger(c.sequence) && Number(c.sequence) >= 0
      && c.clientOrderId === v4Id(c.identitySourceSha, c.legId, c.action, c.sequence!), "INVALID_V4_CANDIDATE");
  }
  if (c.action === "STOP" || c.action === "TAKE_PROFIT")
    requireEvidence(positive(c.expectedStopPrice), "INVALID_STOP_CANDIDATE");
  if (c.confirmedEntryQuantity !== undefined) requireEvidence(c.runner === "HYPE" && c.action === "ENTRY"
    && positive(c.confirmedEntryQuantity) && c.confirmedEntryQuantity === c.quantity, "INVALID_CONFIRMED_ENTRY_QUANTITY");
  if (c.ownerUpdatedAt !== undefined) requireEvidence(timestamp(c.ownerUpdatedAt)
    && c.ownerUpdatedAt >= c.notBefore, "INVALID_OWNER_UPDATE_TIME");
  if (c.venueOrderId !== undefined) orderId(c.venueOrderId, "INVALID_CANDIDATE_ORDER_ID");
}

export function buildRecoveredTradeFillEvent(candidate: RecoveryOrderCandidate,
  signedOrder: unknown, input: RecoveryClock, signedTrades?: unknown): RecoveryFillResult {
  try {
    clock(input); validateCandidate(candidate);
    const o = row(signedOrder, "SIGNED_ORDER_MISSING");
    const triggeredV4Stop = candidate.runner === "V4" && candidate.action === "STOP"
      && candidate.venueOrderId !== undefined && o.type === "MARKET"
      && o.origType === "STOP_MARKET" && o.status === "FILLED";
    requireEvidence(o.symbol === candidate.symbol && o.clientOrderId === candidate.clientOrderId
      && o.side === candidate.side && o.reduceOnly === candidate.reduceOnly
      && (o.type === candidate.expectedOrderType || triggeredV4Stop), "SIGNED_ORDER_IDENTITY_MISMATCH");
    requireEvidence(o.positionSide === undefined || o.positionSide === "BOTH", "SIGNED_ORDER_POSITION_SIDE_MISMATCH");
    const venueOrderId = orderId(o.orderId, "SIGNED_ORDER_ID_INVALID");
    requireEvidence(candidate.venueOrderId === undefined || candidate.venueOrderId === venueOrderId,
      "SIGNED_ORDER_ID_MISMATCH");
    if (candidate.expectedStopPrice !== undefined) {
      const trigger = numeric(o.stopPrice, "SIGNED_STOP_PRICE_INVALID");
      requireEvidence(trigger > 0 && Math.abs(trigger - candidate.expectedStopPrice)
        <= Math.max(1e-8, candidate.expectedStopPrice * 1e-8), "SIGNED_STOP_PRICE_MISMATCH");
    }
    const requested = numeric(o.origQty, "SIGNED_ORDER_QUANTITY_INVALID");
    const executed = numeric(o.executedQty, "SIGNED_ORDER_QUANTITY_INVALID");
    const tolerance = quantityTolerance(candidate.quantity);
    requireEvidence(requested > 0 && executed >= 0 && executed <= requested + tolerance
      && executed <= candidate.quantity + tolerance, "SIGNED_ORDER_QUANTITY_MISMATCH");
    if (candidate.confirmedEntryQuantity === undefined) {
      requireEvidence(requested <= candidate.quantity + tolerance, "SIGNED_ORDER_QUANTITY_MISMATCH");
    } else {
      // A terminal partial entry can request three units, fill two, and install
      // STOP8 for those two. The STOP/journal proves two executed units; it does
      // not claim the original order requested only two units.
      requireEvidence(Math.abs(executed - candidate.confirmedEntryQuantity) <= tolerance,
        "SIGNED_CONFIRMED_ENTRY_QUANTITY_MISMATCH", true);
    }
    const updatedAt = numeric(o.updateTime, "SIGNED_ORDER_TIME_INVALID");
    let earliestUpdate = candidate.notBefore
      - (candidate.notBeforeClock === "LOCAL" ? LOCAL_ORDER_CLOCK_SKEW_MS : 0);
    // A local submit timestamp may follow the fixed logical boundary by less
    // than two seconds. Its allowance must never relax that policy boundary.
    if (candidate.runner === "HYPE") earliestUpdate = Math.max(earliestUpdate,
      hypeEntryTs(candidate.positionId) + (candidate.action === "EXIT" ? 48 * HOUR : 0));
    requireEvidence(timestamp(updatedAt) && updatedAt >= earliestUpdate, "SIGNED_ORDER_TIME_INVALID", true);
    requireEvidence(updatedAt <= input.nowMs, "SIGNED_ORDER_TIME_IN_FUTURE", true);
    if (o.time !== undefined) {
      const createdAt = numeric(o.time, "SIGNED_ORDER_TIME_INVALID");
      // Venue creation/update fields can cross by milliseconds. Allow only a
      // bounded ordering skew; neither timestamp may lie in the future, and
      // updateTime remains the exact fill timestamp and baseline reference.
      requireEvidence(timestamp(createdAt) && createdAt <= updatedAt + VENUE_ORDER_TIME_SKEW_MS
        && createdAt <= input.nowMs,
        "SIGNED_ORDER_TIME_INVALID", true);
    }
    requireEvidence(typeof o.status === "string", "SIGNED_ORDER_STATUS_INVALID", true);
    const status = o.status;
    const terminal = ["FILLED", "CANCELED", "EXPIRED", "REJECTED"].includes(status);
    if (status === "NEW" || status === "PENDING_NEW" || status === "REJECTED") {
      requireEvidence(executed === 0, "SIGNED_ORDER_STATUS_QUANTITY_CONFLICT", true);
      return { kind: "skip", reason: "NO_CONFIRMED_FILL", terminal };
    }
    requireEvidence(["FILLED", "PARTIALLY_FILLED", "CANCELED", "EXPIRED"].includes(status),
      "SIGNED_ORDER_STATUS_UNRESOLVED", true);
    if (executed === 0) {
      requireEvidence(status === "CANCELED" || status === "EXPIRED", "SIGNED_ORDER_STATUS_QUANTITY_CONFLICT", true);
      return { kind: "skip", reason: "NO_CONFIRMED_FILL", terminal };
    }
    if (status === "FILLED") requireEvidence(Math.abs(executed - requested) <= tolerance,
      "SIGNED_ORDER_STATUS_QUANTITY_CONFLICT", true);
    if (status === "PARTIALLY_FILLED") requireEvidence(executed < requested,
      "SIGNED_ORDER_STATUS_QUANTITY_CONFLICT", true);
    if (status === "CANCELED" || status === "EXPIRED") requireEvidence(executed < requested,
      "SIGNED_ORDER_STATUS_QUANTITY_CONFLICT", true);
    if (updatedAt < input.baselineAt) return { kind: "skip", reason: "BEFORE_BASELINE", terminal };
    const averagePrice = numeric(o.avgPrice, "SIGNED_FILL_PRICE_INVALID");
    requireEvidence(averagePrice > 0, "SIGNED_FILL_PRICE_MISSING", true);
    const rawQuote = o.cumQuote === undefined ? 0 : numeric(o.cumQuote, "SIGNED_FILL_QUOTE_INVALID");
    requireEvidence(rawQuote >= 0, "SIGNED_FILL_QUOTE_INVALID");
    const computedQuote = averagePrice * executed;
    requireEvidence(Number.isFinite(computedQuote) && computedQuote > 0, "SIGNED_FILL_QUOTE_INVALID");
    const quoteQuantity = rawQuote || computedQuote;
    const roundingTolerance = executed * displayedPriceQuantum(o.avgPrice);
    requireEvidence(Math.abs(quoteQuantity - computedQuote)
      <= Math.max(1e-6, quoteQuantity * 1e-8, roundingTolerance * (1 + 1e-8)),
      "SIGNED_FILL_PRICE_QUOTE_MISMATCH", true);
    const verifiedTradeCount = triggeredV4Stop
      ? verifyTriggeredV4StopTrades(candidate, o, signedTrades, updatedAt, executed, quoteQuantity, input.nowMs)
      : undefined;
    const event: RecoveredTradeFillEvent = {
      schemaVersion: 1, strategyId: candidate.strategyId,
      eventType: candidate.action === "ENTRY" ? "ENTRY_FILL" : "EXIT_FILL",
      symbol: candidate.symbol, side: candidate.side, reduceOnly: candidate.reduceOnly,
      status: status as RecoveredTradeFillEvent["status"],
      requestId: candidate.clientOrderId, orderId: venueOrderId, clientOrderId: candidate.clientOrderId,
      executedQuantity: executed, averagePrice, quoteQuantity, executedAt: new Date(updatedAt).toISOString(),
      reason: `${candidate.strategyId}_${candidate.action}_FILL_RECOVERED`,
      metadata: {
        recoverySource: triggeredV4Stop ? "SIGNED_GET_ORDER_AND_USER_TRADES" : "SIGNED_GET_ORDER",
        ...(verifiedTradeCount === undefined ? {} : { verifiedTradeCount }), runner: candidate.runner,
        sourceSha: candidate.sourceSha, identitySourceSha: candidate.identitySourceSha,
        action: candidate.action, rawOrderStatus: status,
        timestampSource: "ASTER_ORDER_UPDATE_TIME", evidence: [...candidate.evidence],
        ...(candidate.positionId === undefined ? {} : { positionId: candidate.positionId }),
        ...(candidate.planSha256 === undefined ? {} : { planSha256: candidate.planSha256 }),
        ...(candidate.legId === undefined ? {} : { legId: candidate.legId }),
      },
    };
    return { kind: "event", event, terminal };
  } catch (error) { return { kind: "error", ...caught(error) }; }
}
