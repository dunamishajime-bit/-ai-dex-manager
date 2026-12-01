# STABLE4 DD30 real-tape BT and shared-DD design

## Goal

Turn the existing monitor-only STABLE4 replay into a reproducible, evidence-backed
annual and six-regime backtest while preserving the existing H48 restoration and
formal seven-runner boundary.  The smoke replay remains available, but it must not
be presented as the annual backtest.

## Evidence and scope

- Research source pin: `2f18e00f540c49173ab9330e1c69a6e7b32fe1f1`.
- Annual window: 2025-10-01T00:00:00Z (inclusive) through 2026-10-01T00:00:00Z
  (exclusive), initial capital 10,000, 10/30 bps, simple and compound modes.
- Synthetic input is the six pinned research tapes (same seed and full tape
  duration); no shortened 144-hour replacement is accepted.
- The execution mode is monitor-only.  No order, cancel, position mutation, or
  authentication action is permitted.
- Venue fills, signed MTM, native L2, and owner evidence remain explicitly
  unverified when the research source does not contain them.

## Architecture

1. `Stable4CumulativeDdLedger` owns one monotonic, restart-safe ledger for all
   seven runners.  It wraps the existing reconciled-DD functions and cannot be
   re-initialized per candidate or UTC day.  A persisted snapshot can be restored
   without resetting peak or maximum DD.
2. `Stable4FormalRunnerBridge` accepts the shared ledger as an optional dependency
   for backward compatibility.  A tick that lacks a valid DD state remains
   fail-closed; the bridge never grants order authority.
3. `stable4-dd30-real-bt.ts` loads pinned compressed candidate tapes, deduplicates
   IDs, processes entry/position/exit/funding/fee events chronologically, enforces
   slots and configured gross limits, and calls the same formal bridge for every
   runner decision.  It emits a manifest, counters, DD ledgers, and limitations.
4. `stable4-dd30-integrated-bt.ts` is retained as a smoke-test entry point and is
   renamed/documented as such; it is not used for annual or research claims.
5. QAON7 parity is a behavioral check against the pinned real-data evidence: the
   integrated adapter must report the 2,438 feature/prediction rows, 68 raw
   signals, and 54 selected rows, while preserving one-slot, pending, position,
   matured-label, and 24-hour interval rules.

## Invariants

- A DD gate is evaluated before an entry plan and uses the current shared ledger.
- Entry fees, exit fees, funding, and realized/mark changes are reconciled into
  runner PnL; the account delta must equal the sum of runner deltas.
- Existing positions can be protected/closed even when a new entry is blocked.
- Same-time events receive a deterministic sequence proof; replaying a proof or
  moving the clock backwards fails closed.
- Every report contains `ordersSent: 0`, `cancelsSent: 0`, and
  `positionChangesSent: 0`.
