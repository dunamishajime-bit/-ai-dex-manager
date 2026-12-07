# HP ↔ VPS data linkage — UI unchanged

Date: 2026-12-07 JST
Scope: backend data readers, official history retention, and candidate verification.

## Objective and boundaries

Connect the existing HP views to the actual pinned VPS Runner observations and the canonical saved official fill history. Preserve the deployed frontend, routes' authentication checks, trading engines, Root certificates/permits, order and nonce clients, STOP, GLOBAL HOLD, DD baselines, Runner processes, and the trading current link.

Dedicated branch: `fix/hp-vps-data-link-20261207`.
HP source baseline: `6bd90fcf897b9b5d37b68626624a5a31afc73bb9`.
This is the source of the observed HP service, not an assumption based on trading `current`.

No production mutation or approval claim is made by this PR. The candidate CI has no deployment job or production credentials. The current owner-goal and protected environment mechanisms remain unchanged.

## Observed problems

1. Fresh common heartbeat files still report a legacy monitor mode while native Runner-owned tick/state files report the actual execution state. Old FET monitor state and Q102 read-only assumptions hide current data.
2. PENGU and Q102 decision records normally advance on an H1 boundary. Decision age and process liveness must be validated separately.
3. HP endpoints disagree on the history source: the operation summary reads the canonical VPS file, while trade-history/performance can issue separate signed requests or use old cwd data. A UI consumer expects `historySource`, which was absent.
4. The existing history sync replaces previous fills with the latest per-symbol API window, including a successful empty response.
5. The observed history timer runs hourly, while the HP correctly requires history no older than 15 minutes for current daily totals. This leaves stale intervals between syncs.

Canonical official snapshot:
`/home/deploy/ai-dex-manager/data/trade-history-git.json`.

The UI cwd's legacy history contains 13 rows. It is not automatically reclassified or merged as official history. The observed canonical snapshot contained 0 rows; this PR does not claim to recover the missing historical fills.

## Backend changes

- Validate current pin, release marker, systemd MainPID, cgroup membership, cwd, native tick identity/time, and state schema.
- Use five-minute liveness validation independently of the 65-minute H1 decision deadline for PENGU/Q102.
- Keep blocked, stale, unrecognized and manual-review states non-positive. A legacy common heartbeat cannot replace a failed native validation.
- Preserve existing V4 and HYPE shadow contracts.
- Add H48 native display support using the real entrypoint, exact journal schema and an audited source-content contract. The observer reads no Root authorization and issues no authority.
- Read the same bounded, validated official snapshot in trade-history, performance and operation-summary. Keep the actual acquisition timestamp and the existing 15-minute freshness requirement.
- Preserve same-order partial fills and symbol-scoped fill identity. Reject conflicting same-identity evidence.
- Retain previously valid official fills after a successful empty or limited-window fetch. Failures preserve the prior snapshot.
- Add adopted HYPE/IDLE symbols through existing policies.
- Keep `positionVerified=false` for historical fills; current positions are still handled by existing current-position readers.
- Add `historySource` as a compatible backend response alias. No frontend file changes are required.

## Read-only VPS replay

At 2026-12-07 12:50:04 JST (03:50:04Z), the first native-adapter candidate was bundled and passed to Node on stdin as the existing UI service user. It installed no VPS source and changed no service or runtime state.

- PENGU/Q102/FET: current pin/process/native evidence matched; Runner-reported LIVE was observed.
- V52: current LIVE process with market closed; positive order availability was not inferred.
- IDLE: manual review; no positive LIVE inference.
- V4: current monitor state matched.
- HYPE: the then-pinned old service was stopped while the independent Codex transition was progressing. This was not presented as a successful native activation.

The H48 entrypoint in runtime sources `83e0e60b73f7722e5956d24ddc28f75c512f6ab5` and `a8808a1f5b9295ca4bbb00d3fb16c4faefe89084` has the same Git blob:
`68543fb54efe6eada9d7930f5f1023ef6a17f864`.
The adapter validates content instead of substituting a controller/master SHA for the actual runtime pin. Unknown modified contracts remain non-positive.

## Verification and delivery

Candidate tests cover history retention/freshness/partial fills and current native evidence, including stale or foreign identities and H48 native contract handling.

`scripts/ops/disdex_hp_data_link_source_guard.py` compares complete Git trees against the deployed HP baseline. It rejects all changes outside the explicit backend/test/document/CI allowlist, and requires clean exact-SHA checkouts. Hidden Git index flags and unexpected ignored build inputs are rejected. The ignored Next-generated `next-env.d.ts` is accepted only when its entire content matches the unchanged dependency's known declaration generator; its hash is recorded separately. Thus frontend, auth source, trading source, dependency manifests, and other production workflows must remain identical.

`.github/workflows/disdex-hp-vps-data-link-ci.yml` runs the tests, existing UI regression guard and existing approval selftest, builds the exact candidate, rechecks source cleanliness, and publishes a standalone review artifact plus a source manifest. It also checks out the exact deployed history-worker source, overlays only the two approved library files, tests that worker, builds its separate bundle and publishes an overlay/transport manifest. It does not deploy.

The read-only observer can be built with esbuild from:
`scripts/ops/disdex-hp-vps-data-observer.ts`.
It emits runtime lineage and bounded history metadata only. No signed exchange requests are made by this observer.

The complete reader candidate was replayed again at **2026-12-07 13:02:54 JST** as the UI user, including history readers. The canonical file was readable; snapshot, history API and analytics each returned 0 official fills and the identical acquisition timestamp `2026-12-07T03:47:51.592Z`. The 15-minute freshness test correctly returned false at this observation. HYPE's then-pinned old service still reported stopped. No successful native activation or recovered historical rows was inferred.

At **13:19:03 JST**, a fresh service inventory found native HYPE `a8808a1f5b9295ca4bbb00d3fb16c4faefe89084` active while the registry still pinned the stopped `faa64802...` unit. The adapter therefore distinguishes an active sibling/pin mismatch from a stopped Runner, without promoting the sibling to a certified pin or mutating the registry. At **13:23:19 JST**, an explicitly labeled candidate-source diagnostic read the native source/journal/tick as the UI user and matched the actual native process, `FLAT` journal and Runner-reported `newOrdersAllowed=true`. The same diagnostic separately recorded `registeredPinMatchesCandidate=false`; it is not proof that the public registry or HP was switched.

The integrated replay at **13:30:25 JST** confirmed the public-reader shape reports HYPE as `processActive=true`, `runtimeSha=a8808a1f...`, `expectedSha=faa64802...`, `safetyState=PIN_MISMATCH`, `matchesCurrent=false`, and `liveEnabled=false`. It no longer describes the active sibling as a stopped Runner. The final local integrated suite passed **73/73**, and the source-guard suite passed **8/8**.

## Required production integration after the Codex transition

Use the existing authorized protected deployment process after the active Codex production operation is resolved. Do not create a parallel approval/Root gate or modify Codex's worktree.

Before mutation, refresh all production state required by root `AGENTS.md` and the SSH runbook, including current/previous, pins, service/PID state, fresh signed venue/STOP/pending observations, HOLD/shared risk/Margin Guard/locks, and rollback target. Hold the existing common deployment lock during the bounded cutover:
`/var/lib/disdex/unified-deploy/deployment-execution.lock`.
Fail without mutation if another deployment owns it or expected state has changed.

HP candidate:
- Verify successful exact-candidate CI and artifact digest.
- Require that the running HP source still equals the source-manifest baseline.
- Stage the candidate in a new UI release, keeping shared data and existing auth configuration.
- Switch the HP release selector only. Do not recreate approval keys, rewrite auth env files, change nginx, or restart trading Runners.

History worker:
- The actual observed sync source is `7688ed7c93a1918d8b44837339b7da5584a868f5`, not the HP source.
- Its Aster client/nonce and rate-budget sources differ from 6bd. A full 6bd sync bundle would introduce unrelated transport changes and must not be used.
- Keep the exact 7688 worker tree, entrypoint and dependencies, overlaying only `lib/disdex-aster-trade-history-sync.ts` and `lib/aster-official-history-snapshot.ts` in a new isolated artifact. Existing immutable releases remain untouched.
- HYPE/IDLE policies and the referenced stock universe contract were verified compatible with that worker source.
- Prevent overlap with a running sync; stop only its timer during the bounded switch, recheck that the service is inactive, and preserve the original unit/timer configuration for rollback.
- Change the read-only sync interval from one hour to five minutes with at most 30 seconds jitter, retaining the HP's 15-minute freshness rule.
- Run/observe one actual successful sync and verify the canonical output schema, retention, freshness and effective service/timer configuration before declaring the history linkage deployed.

Acceptance:
- Existing public homepage remains HTTP 200; unauthenticated owner-only probe remains HTTP 401.
- Actual HP source equals the candidate and protected source hashes still match.
- A read-only observer replay as the UI user validates current native Runner data and matching history timestamps/counts.
- No Runner PID/restart, pin, trading current, auth artifact, STOP/HOLD or DD setting was changed by this task.
- Any unavailable authenticated browser verification is reported as unverified, never replaced by a forged owner session.

Rollback restores only the saved HP release selector and this task's sync/timer changes. It does not overwrite shared runtime data, restore stale fill snapshots, undo Codex changes, or touch trading authority.
