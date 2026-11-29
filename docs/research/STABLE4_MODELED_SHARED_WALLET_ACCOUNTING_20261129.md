# Offline modeled shared-wallet accounting, 2026-11-29

The isolated accounting component accepts explicitly modeled opens, exits, full marks and funding for each remaining open position on a strictly increasing timeline. It computes round-trip fees as half of the nominated 10/30 bps rate on each executed notional, realized/unrealized PnL, cumulative account and per-runner contribution DD, and marked gross exposure against the common equity denominator. Five synthetic fixtures pass, including a seven-runner common-wallet scenario, missing mark/funding refusal, owner mismatch, repeated IDs, incomplete terminal positions, and time reversal.

This is not a full portfolio simulator. The fixtures are constructed input, not generated signals. Gross excess is reported rather than enforced. Entry quantities are inputs rather than automatically sized; simple/compound sizing, native selection, same-timestamp admission/priority, route-specific execution and stop/exit simulation remain separate. Funding at an exit boundary must already be represented in a preceding open-position mark frame; no arbitrary missing funding is silently assumed. No live source is accessed and no signed provenance is constructed. Account contribution DD is not standalone sleeve capital DD. No annual/synthetic strategy PnL, complete market coverage, or release approval is established.

## Accounting refinement (later offline checkpoint)

Eight synthetic unit tests passed. Exit events now require explicit modeled
funding, credited exactly once to their owner. The FIXED_INITIAL and
CURRENT_EQUITY modes convert externally supplied gross requests into modeled
quantities, using a common pre-entry mark for all simultaneous opens.
The four fee/sizing combinations are tested. The fee scenario is a
round-trip rate, split in half on each leg's executed notional.
The 12-decimal round-down is a research convention, not an exchange lot rule.
The earlier limitation regarding exit-boundary funding is superseded.

No trade selection, risk admission, venue action, real source certification,
complete native signal/exit integration, or annual/artificial portfolio
performance is asserted. Gross breaches remain reported, not enforced.

## Offline gross consistency audit

Ten accounting regression tests passed. An opt-in gross audit now rejects
a supplied synthetic entry batch if the marked wallet is already above
the normal 3.0x crypto / 4.0x stock / 4.25x total caps, or the complete
batch would leave the marked wallet above these caps after entry fees.
A mark-only breach is recorded without inventing a liquidation. This is
a consistency check on an externally supplied model tape, not a candidate
allocator, priority policy, dynamic gross governor or live risk admission.
The older non-auditing mode remains available for historical comparisons.
No production configuration, native strategy, real account, or order
authority is changed. Full native seven-runner replay remains incomplete.
