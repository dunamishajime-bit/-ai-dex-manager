# STABLE4 DD30 Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build one auditable STABLE4 DD30 integration candidate from the four research checkpoints, verify the adopted lifecycle and risk boundaries without inventing missing evidence, and prepare (but do not grant) formal monitor-only production cutover.

**Architecture:** Start from current `master` and add a manifest-driven integration audit. Keep research artifacts immutable and classify every runner item as adopted, candidate-only, blocked, or unavailable. Apply only the V4 elapsed-observation repair after test-first proof; all other runner logic remains unchanged. Produce offline evidence and a monitor-only preflight record; no order authority, GLOBAL HOLD change, Kill Switch change, VPS patch, or test order is part of this plan.

**Tech Stack:** TypeScript/Node test runner via `tsx`, Python `unittest`/scripts, GitHub Actions, JSON manifests, existing DisDex production lifecycle and research validators.

**Spec:** `docs/superpowers/specs/2026-11-30-stable4-dd30-integration-design.md`

## Global Constraints

- Preserve V4 R21 OLD24/NEW48, one-slot, STOP8, TP, time exit, cooldown, pending/partial/settlement ownership rules.
- Preserve PENGU current adopted policy; replace old 76-candidate tape with the verified 80-candidate tape without duplicate append.
- Preserve Q102 ASTER-first evidence; keep 942 ready and 7818 unavailable clocks explicitly separated.
- Treat HYPE 1.5x as a gross cap, never as a fixed quantity; do not deploy the mock-only coordinator.
- Treat V52 Yahoo/reference data as non-L2 and non-executable.
- Preserve Crypto Gross 3.0x, Stock Gross 4.0x, Total Gross 4.25x, Shared Risk 7.5%, DD30 new-entry latch, existing STOP/exit protection and Fail Closed.
- Do not publish or enable order authority, clear GLOBAL HOLD, modify Kill Switch, alter real positions/orders, or patch VPS.
- Do not overwrite or delete prior research evidence; large BT output belongs under `DisDex_AI_Files\\01_BT_Research\\YYYY-MM-DD_<strategy>_<experiment>`.
- A missing private export, venue L2, or native proof remains a named blocker; it is never replaced by a guessed value.

## Review Focus

- Observation timestamp equal to or later than the 15-minute window: ordinary expiry becomes a bounded admission hold; reversed/stale journal time remains fail-closed. Test in Task 2.
- Quote/normalization/authority latency crossing expiry: no order intent is sent after expiry. Test in Task 2.
- Duplicate BTC recovery keys and late observations: union is deduplicated by stable identity and late rows are not retroactively admitted. Test in Task 3.
- Q102 strict deadline exit with unknown future equity: the ledger remains blocked and never reports a terminal return. Test in Task 4.
- HYPE quantity provenance and V52/Yahoo substitution: manifests report “candidate-only”/“reference-only”, never “adopted”. Test in Task 5.

---

### Task 1: Freeze Source and Evidence Manifest

**Files:**
- Create: `docs/research/stable4-dd30-integration/manifest.json`
- Create: `scripts/research/stable4_dd30_integration_manifest.py`
- Create: `tests/test_stable4_dd30_integration_manifest.py`

**Interfaces:**
- Consumes: current `master` SHA; GPT01 `2e15f95b0951748f0b1ae48c95c8be1303233014`; GPT02 `da2ba1fa537efb637d28495403086fbe82269cc4`; GPT03 `fd6ff9eeb46339e9a90e853fa65d7ee457e56852`; GPT04 `cc5c7715fb3235ad67f8460a76ff3508a198ec85`; design doc and GPT04 closure.
- Produces: deterministic manifest records with `sourceSha`, `artifactPath`, `classification` (`adopted`, `candidate-only`, `blocked`, `reference-only`), `reason`, and `sha256` where available.

- [ ] **Step 1: Write failing manifest tests.** Assert all four source SHAs, the five GPT04 blocker IDs, V4 recovered union count 1481, Q102 942 ready/7818 blocked, IDLE TAO missing 1338, V52 unavailable 87578, and `orderAuthority=false`.
- [ ] **Step 2: Run `python -m unittest tests/test_stable4_dd30_integration_manifest.py` and verify failure because the manifest/script do not exist.**
- [ ] **Step 3: Implement the manifest builder.** Read only pinned committed JSON/README evidence; do not read private exports or synthesize missing values. Sort keys and emit stable JSON.
- [ ] **Step 4: Run the focused test and verify PASS.**
- [ ] **Step 5: Commit** `docs: freeze STABLE4 DD30 integration evidence manifest`.

### Task 2: Repair V4 Observation Expiry with TDD

**Files:**
- Modify: `tests/v12-v4-production-lifecycle.test.ts`
- Modify: `tests/v12-v4-runner-engine.test.ts`
- Modify: `lib/v12-v4-production-lifecycle.ts`
- Modify: `lib/v12-v4-runner-engine.ts`

**Interfaces:**
- Consumes: existing `EntryPlanInput`, `planProductionEntry`, `V4TickResult`, and the exact candidate patch `STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.patch`.
- Produces: exported `assertV4EntryObservation(state, eligibleTs, observedAtMs, minimumObservedAtMs=eligibleTs): void`; ordinary expiry is `ENTRY_LIVE_OBSERVATION_EXPIRED`, stale/reversed observation is `ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED`.

- [ ] **Step 1: Add failing lifecycle tests** for (a) exactly 15 minutes accepted, (b) later observation rejected as expired, (c) future/older-than-journal rejected as stale/reversed, and (d) `planProductionEntry` uses the guard.
- [ ] **Step 2: Add failing engine tests** where quote normalization and authority delay crosses the window; assert `status:"blocked"`, reason `V4_ENTRY_ADMISSION_HOLD:ENTRY_LIVE_OBSERVATION_EXPIRED`, `orderEnabled:false), and zero dispatcher submissions.
- [ ] **Step 3: Run the two focused test files and confirm the new assertions fail against current master.**
- [ ] **Step 4: Implement the smallest patch.** Extract the guard exactly once in lifecycle; call it before normalization, before authority, and after authority. Preserve all existing ownership, STOP, Gross and Shared Risk checks.
- [ ] **Step 5: Run focused TypeScript tests and verify PASS.**
- [ ] **Step 6: Run existing V4 lifecycle/engine/monitor-only regression tests.**
- [ ] **Step 7: Commit** `fix: distinguish V4 elapsed expiry from reversed observation`.

### Task 3: Reconcile V4 and PENGU Candidate Ledgers

**Files:**
- Create: `scripts/research/stable4_dd30_candidate_reconcile.py`
- Create: `tests/test_stable4_dd30_candidate_reconcile.py`
- Create: `docs/research/stable4-dd30-integration/candidate-reconciliation.json`

**Interfaces:**
- Consumes: GPT01 `v4-single-btc-gap/T03-gap-reconciliation.json`, native timing/core audits, GPT01 P91 single-gap artifacts, and the immutable prior candidate index.
- Produces: stable-key deduplicated records with `runner`, `candidateId`, `eligibleEntryTs`, `sourceClass`, `exitStatus`, `fundingStatus`, `capitalLockStatus`, `ddStatus`, and `admissionStatus`.

- [ ] **Step 1: Write failing tests** for V4 union1481, 17 new IDs plus one late observation, no duplicate R21 rows, preservation of 34 native errors as blocked, PENGU 76-to-80 replacement without append, and late row non-retroactivity.
- [ ] **Step 2: Run focused Python tests and verify failure.**
- [ ] **Step 3: Implement stable-key reconciliation** using symbol/route/side/entry timestamp/event ID; never infer exits, Funding, or DD where the source is absent.
- [ ] **Step 4: Emit the reconciliation report under the research output root and run focused tests.**
- [ ] **Step 5: Commit** `research: reconcile STABLE4 V4 and PENGU candidate ledgers`.

### Task 4: Produce Honest Offline BT/Exit Audit

**Files:**
- Create: `scripts/research/stable4_dd30_offline_audit.py`
- Create: `tests/test_stable4_dd30_offline_audit.py`
- Create: `docs/research/stable4-dd30-integration/offline-audit.json`
- Output only: `DisDex_AI_Files\\01_BT_Research\\2026-11-30_stable4-dd30-integration\\`

**Interfaces:**
- Consumes: Task 1 manifest, Task 3 reconciliation, GPT01/GPT02/GPT04 existing annual/synthetic summaries, and fixed conditions (10k JPY, 2025-10-01 through 2026-10-01 UTC end-exclusive, 10/30bps, simple/compound, Gross 3.0/4.0/4.25).
- Produces: runner-level and account-level counts/metrics plus explicit `dataAvailability`, `terminalEquityStatus`, `ddLatchStatus`, `grossStatus`, and `productionApplicability`.

- [ ] **Step 1: Write failing tests** asserting no terminal return for strict Q102 unknown equity, DD overshoot is retained, no post-latch admissions, V52 is reference-only, and no independent-runner equity is summed as a shared wallet.
- [ ] **Step 2: Run focused Python tests and verify failure.**
- [ ] **Step 3: Implement a report assembler that reuses existing evidence and only recomputes missing joins.** Do not rerun completed annual research or fabricate private fills.
- [ ] **Step 4: Run focused tests and generate the run-specific manifest/README with source hashes, assumptions, and reproducibility state.**
- [ ] **Step 5: Commit the small report/validator files only; keep bulk outputs outside Git.**

### Task 5: Register Secondary-Runner and Private-Data Gates

**Files:**
- Create: `docs/research/stable4-dd30-integration/runner-gate-registry.json`
- Create: `tests/test_stable4_dd30_runner_gate_registry.py`

**Interfaces:**
- Consumes: GPT02 HYPE candidate/coordinator tests, GPT02 FINAL-CHECKPOINT, GPT03 T11 handoff, GPT04 T16 closure.
- Produces: per-runner gate status and exact blocker references for V52, HYPE, IDLE, FET, Q102.

- [ ] **Step 1: Write failing registry tests** for HYPE targetGross provenance, HYPE DD persistence, IDLE TAO missing H1, FET policy separation, V52 L2 missing, Q102 strict exit, and official MTM absence.
- [ ] **Step 2: Run focused Python tests and verify failure.**
- [ ] **Step 3: Implement a deterministic registry; preserve 61/61 HYPE mock PASS as `candidate-only`, not `adopted`.**
- [ ] **Step 4: Run focused tests and verify PASS.**
- [ ] **Step 5: Commit** `docs: register STABLE4 runner certification gates`.

### Task 6: Candidate CI and Monitor-Only Preflight

**Files:**
- Modify: `.github/workflows/disdex-stable4-dd30-monitor-cutover.yml` only if an existing check is demonstrably missing.
- Create: `docs/production/STABLE4_DD30_INTEGRATION_PREFLIGHT_20261130.json`
- Create: `tests/test_stable4_dd30_integration_preflight.py`

**Interfaces:**
- Consumes: Tasks 1–5, current master SHA, existing monitor-only workflow contracts.
- Produces: a signed-off-by-evidence preflight record with `ordersEnabled=false`, `orders=0`, `cancels=0`, `positionChanges=0`, Global HOLD unchanged, and explicit `liveOrderAuthority=false`.

- [ ] **Step 1: Write failing preflight tests** for exact source/plan hashes, seven-runner status classification, zero mutation counters, and fail-closed behavior when any blocker is missing.
- [ ] **Step 2: Run focused tests and verify failure.**
- [ ] **Step 3: Implement only missing read-only checks; do not add order-enable behavior or bypass approvals.**
- [ ] **Step 4: Run focused tests, TypeScript checks, Python tests, and existing monitor-only CI tests.**
- [ ] **Step 5: Commit** `test: add STABLE4 DD30 integration preflight evidence`.
- [ ] **Step 6: Run the formal workflow in `mode=preflight` only after CI is green; do not run `mode=execute` for order authority.**

### Task 7: Final Audit and Handoff

**Files:**
- Create: `docs/production/STABLE4_DD30_INTEGRATION_HANDOFF_20261130.md`
- Update: GitHub issue/PR only after all evidence is available.

**Interfaces:**
- Consumes: all task manifests, test results, CI run IDs, and read-only VPS audit if needed.
- Produces: final classification for implementation, offline verification, formal authorization, data shortage, specification uncertainty, risk unmet, and production applicability.

- [ ] **Step 1: Run the complete required test/CI set on the exact candidate SHA.**
- [ ] **Step 2: If VPS is inspected, read `docs/ops/DISDEX_VPS_SSH_ACCESS_20261012.md`, perform read-only audit first, and verify seven Runner SHA/heartbeat, Shared Risk, Margin Guard, STOP, GLOBAL HOLD, positions, orders, and no mutation.
- [ ] **Step 3: Write the handoff with all unresolved blockers and explicit `orderAuthority=false` unless a separate formal approval exists.**
- [ ] **Step 4: Commit/push the evidence and update the integration issue.**
- [ ] **Step 5: Do not report Production LIVE or order enablement; report monitor-only applicability separately.**

## Execution Boundary

This plan ends at an auditable monitor-only integration candidate. A later, separately scoped task may evaluate Runner-by-Runner LIVE order authority after the blockers are resolved and exact SHA/plan, Owner, GitHub Environment, Root, venue, STOP, Shared Risk and GLOBAL HOLD gates all pass. No legacy approval can be reused for a changed candidate.
