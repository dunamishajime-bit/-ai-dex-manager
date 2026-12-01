# Plan: STABLE4 DD30 real BT, QAON7 parity, and shared DD ledger

**Goal:** Complete T01–T04 from the 2026-12-01 request without changing order
authority, H48 safety, or production state.

**Architecture:** Pinned research tapes are source evidence; a chronological
monitor-only engine drives the existing formal seven-runner bridge; one persisted
cumulative-DD ledger is shared across all runners and all candidates.

**Tech stack:** TypeScript/Node (`tsx`), existing formal runner contracts, gzip
JSON research tapes, Vitest-compatible focused tests, and the existing integrated
CI workflow.

**Design:** `docs/superpowers/specs/2026-12-01-stable4-dd30-real-bt-design.md`.

## Work sequence

1. **Separate smoke and real tape inputs.** Copy only the pinned compressed annual,
   six synthetic, and QAON7 evidence files from the research SHA into the existing
   research evidence tree. Add a source manifest with blob hashes and a real-tape
   loader. First test: a malformed/missing tape fails closed; then test duplicate
   IDs and full-period bounds.
2. **Implement the shared DD ledger.** Add monotonic update, snapshot/restore, and
   bridge integration. First test: a loss crosses DD, a restart/day boundary keeps
   `maximumDd`, and a later entry is blocked; exits remain processable.
3. **Implement the real monitor-only BT.** Drive the formal bridge from tape entry,
   position, exit, funding, and fee events. First test a small real tape slice for
   slot/gross/DD/fee invariants, then run annual 4 conditions and synthetic 24
   conditions to external output-root files.
4. **Connect QAON7 parity.** Add a runtime parity adapter and behavioral test using
   pinned real-data evidence, asserting 2,438 feature/prediction rows, 68 raw
   signals, and 54 selected rows plus one-slot/24-hour/pending semantics.
5. **Replace feature-loss-only integration checks.** Add execution-result assertions
   for runner calls, trigger/skip reasons, gross, slots, partial/STOP/time exits,
   fees, funding, and DD. Keep unavailable venue/MTM evidence labeled
   `UNVERIFIED`.
6. **Run focused tests, typecheck, and the integrated CI workflow locally.** Store
   reports only under `DisDex_AI_Files/01_BT_Research/...`; commit the logical code,
   tests, source manifest, and workflow changes once verified. Do not run live,
   order-enable, VPS, or authentication workflows.

## Completion gates

- The smoke script is still callable but is clearly labeled smoke-only.
- Annual and six-regime reports are generated from pinned tapes, not sine waves or
  fixed entry prices.
- The DD ledger is initialized once per run, never per candidate, and survives
  restore/day boundaries.
- QAON7 parity and execution-path tests pass with real evidence counts.
- All mutation counters remain zero and external evidence gaps are explicit.
