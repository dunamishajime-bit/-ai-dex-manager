# Trade fill notification recovery — 2026-12-08

## Objective and production scope

The owner requested restoration of entry/exit email delivery after restoring the
seven trading Runners. Five existing Runners already write the common notification
inbox. The pinned HYPE and V4 releases have missing/disabled notification paths.

This change upgrades the single common mail consumer and installs a separate
notification collector for HYPE and V4. It does not switch `current`, restart a
Runner, modify Runner environment/dropins, enable order authority, place or cancel
orders, change STOPs, or alter HOLD, risk, margin, permits, or boot restoration.

The collector uses the existing Aster client and shared nonce/rate budget. Its
transport permits only signed `GET https://fapi.asterdex.com/fapi/v3/order` and
rejects redirects. It receives no callable mutation API. Durable source ownership
and the signed order must agree before a positive execution is queued.

## Notification coverage

| Source | Entry | Exit | Protective exit |
| --- | --- | --- | --- |
| FET / IDLE / PENGU / Q102 / V52 | Existing producer | Existing producer | Existing producer |
| HYPE | Journal / STOP8 ownership + signed order | TIME48 deterministic CID + signed order | STOP8 intent + signed order |
| V4 | Durable owned intent + signed order | Durable owned intent + signed order | STOP / TAKE_PROFIT intent + signed order |

HYPE/V4 positive partial fills preserve their venue status, including `CANCELED`
and `EXPIRED`. They are not relabeled as `FILLED`. Known mislabeled FET STOP fills
are corrected only when strategy, reason, symbol, side, reduce-only flag, event
kind and deterministic CID pattern all match.

## State and historical boundary

The immutable initial baseline is **2026-12-08 10:56:36 JST**
(`2026-12-08T01:56:36Z`). A terminal V4 intent already finalized before that time
is excluded after validation. An older nonterminal order remains eligible for a
new execution. Signed executions older than the baseline do not generate mail.

Existing inbox, version-1 consumer state, UTF-16 cursor and sent identities are
preserved. Collector state is separate at
`/var/lib/disdex/shared/trade-fill-notifications/recovery-state.json`.
The collector syncs the queue before checkpointing. If it crashes between those
steps, the consumer's existing identity check suppresses duplicate queue records.

This is durable retry with deduplication, not a promise of transactional
exactly-once SMTP delivery: a process loss after provider acceptance but before
the consumer's checkpoint can still require reconciliation. Provider rejection
does not advance that event's cursor or sent identity.

An HYPE scheduled-exit CID derived only from a STOP8 intent may never exist after
an earlier STOP exit. Repeated signed `-2013` responses back off to at most six
hours without marking that CID terminal. New journal evidence changes its
fingerprint and makes it immediately eligible again. Actual pending orders keep
the normal bounded retry interval.

## Delivery and deployment

The existing `disdex-trade-fill-notifier.timer` remains the only SMTP consumer.
The separate, disabled Python fill dispatcher must remain disabled; it would
consume the same inbox with incompatible cursor/deduplication semantics.

Production source is immutable under
`/home/deploy/disdex-trading/notification-releases/<exact-git-sha>`. The notification
workflow requires its source check, the owner actor, master and the existing
`disdex-production` Environment. It does not claim a Runner-LIVE owner goal or
change existing Environment protection. Its installer restricts mutation to the
notification release and notification units/configuration.

Before apply, independently verify current/previous releases, seven Runner
PIDs and unit/dropin hashes, boot-restore plan, HOLD, shared risk, pending exposure,
margin/rate locks, and signed venue positions/open orders/STOPs. The existing
boot-restoration helper is invoked only in `preflight` mode after its installed
source provenance is checked. No `execute` or `boot` mode is used.

The consumer timer is paused briefly and an in-flight send is allowed to finish
before changing its executable. Existing queue producers can continue appending.
The upgraded consumer starts before the new collector. Postflight must show the
same seven Runner PIDs/configuration, release pointers, HOLD and boot plan, plus
healthy notification timer/service results.

## Rollback

Stop the new collector first. Do not reset either cursor or sent identities and
do not remove inbox records. Preserve the upgraded consumer if any new
`CANCELED`/`EXPIRED` records have been queued: the old consumer cannot parse those
records. Reverting only the consumer at that point can block delivery. An
automatic rollback before collector activation may restore the backed-up
notification override; after activation, retain the compatible consumer and
investigate the collector with signed reads only.

## Verification

Offline tests cover ownership, all HYPE/V4 action mappings, partial and terminal
fills, price precision, baseline boundaries, queue/checkpoint failure, restart
deduplication, legacy FET identities, input validation, request restrictions and
bounded retries. The focused TypeScript configuration checks the collector,
consumer, CLI and tests with their real dependencies.

Deployment validation must distinguish SMTP/provider acceptance and mailbox
receipt from an actual trade notification. A labeled connection-check email can
verify delivery without creating a trade. A future real fill is needed to observe
the complete production trade-to-mail path; no test order is part of this change.
