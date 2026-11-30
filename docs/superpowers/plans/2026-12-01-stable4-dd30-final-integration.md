# Plan: STABLE4 DD30 final integration and residual-gate closure

**Goal:** Selectively integrate the adopted GPT-6.2 fixes and produce a fail-closed candidate with complete evidence accounting for STABLE4 DD30.
**Architecture:** Master-compatible integration candidate; observation-only research adapters; immutable evidence manifest; no order authority.
**Tech Stack:** TypeScript/Node test runner, Python evidence scripts, existing GitHub Actions and Root gate contracts.
**Spec:** `docs/superpowers/specs/2026-12-01-stable4-dd30-final-integration-design.md`

## Global constraints

- Do not merge the diverged research branch wholesale.
- Preserve STABLE4 DD30 values, STOP/exit behavior, Shared Risk, Gross, Margin Guard, Kill Switch, GLOBAL HOLD, and fail-closed order gates.
- Do not use historical selected trades as runtime signals.
- Do not fabricate missing venue, MTM, L2, funding, or owner evidence.
- No test orders or production/VPS mutations.
- Keep research, implementation candidate, formal authorization, and LIVE status separate.

## Review focus

- Source parity and no old-runner overwrite.
- V4 repair distinguishes policy filtering from integrity failure.
- QAON7 is causal and observation-only.
- HYPE priority-exit conflict is blocked rather than silently reused.
- DD overshoot, official MTM, V52 L2, IDLE data, and Q102 deadline gaps remain visible.

## Tasks

1. **T01 — Source parity manifest**
   - Files: `scripts/research/stable4_dd30_final_integration_manifest.py`, `tests/test_stable4_dd30_final_integration_manifest.py`, `docs/research/stable4-dd30-final-integration/source-manifest.json`.
   - Compare master, prior Codex candidate, GPT01–04, and latest research SHAs. Record selective files and divergence; do not copy the branch wholesale.
   - Test first with a deliberately diverged manifest, then implement deterministic SHA/file checks.

2. **T02 — V4 native core repair**
   - Files: `lib/v12-v4-core-candidate.ts`, `tests/v12-v4-core-candidate-repair.test.ts`.
   - Add the normal `SECOND_PASS_REPAIR_FILTER` branch and retain throws for contradictory/missing evidence. Keep all order flags disabled.
   - RED test: valid policy rejection currently throws. GREEN test: rejection is filtered; malformed outcomes still throw.

3. **T03 — QAON7 observation connection**
   - Files: `lib/disdex-q102-qaon7-observation.ts`, an observation adapter under `lib/`, and focused tests.
   - Connect only to the Q102 observation boundary; preserve causal bars, matured labels, one-slot/24-hour metadata, state sequence, and `orderAuthority:false`. No executor or historical tape import.
   - RED test for an adapter without matured labels and non-sequential state; GREEN test for causal prediction metadata and disabled authority.

4. **T04 — HYPE priority-exit contract gate**
   - Files: `lib/stable4-hype-priority-exit-contract.ts`, `tests/stable4-hype-priority-exit-contract.test.ts`, evidence manifest.
   - Represent the four adopted research rows and reject them for production until signed ownership/reduce-only/STOP8 proof exists. Do not reuse HYPE/ZEC code.

5. **T05 — cumulative DD diagnostic**
   - Files: existing cumulative-DD adapter only if needed, validator/test, evidence output.
   - Prove sticky DD, entry-cost crossing classification, and no post-crossing admission. Explicitly preserve “not a hard ceiling” status; no strategy rewrite.

6. **T06 — official MTM intake gate**
   - Files: `scripts/research/stable4_dd30_official_mtm_gate.py`, tests, evidence output.
   - Require signed owner-certified raw rows and string-safe IDs; reject missing/incomplete owner joins. Never write private raw exports to Git.

7. **T07 — V52 data gate**
   - Files: validator/test and evidence output.
   - Pin the verified 22 rows and 87,578 unavailable rows; label Yahoo/reference data separately from native L2. No runtime changes.

8. **T08 — annual BT audit**
   - Files: `docs/research/stable4-dd30-final-integration/annual-report.json`, validator/test.
   - Consolidate pinned annual evidence and metrics without re-running sealed research. Include runner counts, DD overshoot, proxy/native/official flags, and blockers.

9. **T09 — synthetic BT audit**
   - Files: `docs/research/stable4-dd30-final-integration/synthetic-report.json`, validator/test.
   - Consolidate six-market/24-arm evidence and MTM row count where present; label calculation PASS separately from risk certification.

10. **T10 — final manifest, preflight, and handoff**
    - Files: final manifest, fail-closed preflight, handoff note, focused CI configuration if needed.
    - Require exact candidate SHA, source/evidence hashes, `orderAuthority:false`, zero mutation counters, and explicit blockers. Do not run formal LIVE workflow or VPS mutation.

## Definition of done

The integration candidate is testable and auditable, with all adopted source fixes selectively integrated, all residual evidence gates explicit, and no path to LIVE order authority without a later formal release/Owner/Root preflight. Production readiness is not claimed while the official MTM, H48 sizing/priority ownership, V52 L2, IDLE data, strict Q102 exits, or risk-outcome gates remain open.


