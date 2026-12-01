# STABLE4 DD30 Final Integration Design

## Goal

Produce a reviewable, fail-closed STABLE4 DD30 integration candidate that restores the adopted V4 causal repair, exposes the adopted QAON7 observation path without order authority, and records the remaining evidence gates for HYPE, DD30, MTM, V52, and the seven-runner backtests. This task does not grant LIVE order authority.

## Architecture

- Start from the latest verified research tree, but selectively copy only source fixes and evidence validators into an integration candidate.
- Preserve existing runner state, resident STOP, Shared Risk, Gross, Kill Switch, and order-enable boundaries.
- Treat research artifacts and proxy backtests as evidence, not as production authorization.
- Keep every new observation adapter explicitly `orderAuthority: false` until a separate signed release and Owner/Root gate exists.

## Adopted integration scope

1. V4: accept the causal `SECOND_PASS_REPAIR_FILTER` rejection as a normal filtered outcome; retain fail-closed behavior for missing, duplicate, or contradictory outcomes.
2. Q102: add the QAON7 causal observation kernel as an observation-only module. It must use matured labels, contiguous bars, fixed 40-neighbor KNN, one-slot/24-hour spacing metadata, and model-only exits. It must not import an executor or historical selected rows.
3. HYPE: keep the H48 STOP8 contract unchanged. Record the four research priority exits as an explicit contract conflict until a separately signed, ownership-proven reducer exists.
4. DD30: retain sticky cumulative DD state and classify entry-cost crossings; do not claim a hard 30% equity ceiling.
5. Evidence: reject unsigned or incomplete official MTM, distinguish V52 reference data from native L2, and preserve missing-data counts.

## Non-goals and safety boundaries

- No order, cancel, position, STOP, Kill Switch, GLOBAL HOLD, or production service mutation.
- No whole-branch merge from the 608-commit-diverged research branch.
- No re-running already sealed annual/synthetic research when pinned evidence is available.
- No conversion of proxy evidence into a release recommendation or Owner approval.

## Verification contract

Focused TypeScript tests, evidence-validator tests, and repository typecheck must pass. The final manifest must state exact source SHAs, data evidence status, `orderAuthority: false`, and any blockers. Formal CI, Root preflight, and production cutover remain blocked unless a trusted candidate release and required approvals are independently available.


