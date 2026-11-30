# H48 sizing / cumulative DD connection candidate

Status: OFFLINE_CONNECTED_CANDIDATE_TESTED / NOT_AUTHORIZED / NOT_DEPLOYED

Frozen baseline: 41a7674285f6db85714d7030beac9c7c458655ff. Existing production library and deployment files are unchanged. This candidate lives under scripts/research. It is not a service, LIVE adapter, order permit or authorization.

## Proposed explicit sizing contract

- The independently approved, source-bound allocation policy must supply targetGross. No default is inferred from the approved 1.5x HYPE cap and no legacy TREND allocation is assumed. Missing or out-of-cap target is blocked.
- Candidate formula: requested raw quantity = targetGross * reconciled account equity USD / exact entry reference price. Apply the frozen ASTER integer floor to the smaller of raw quantity and venue maximum quantity; require exact venue-normalized output, step, minimum quantity and minimum notional. No independent risk-notional estimate or silent one-step undersize is accepted.
- Require normalized notional = normalized quantity * reference price, identical to requestedHypeNotionalUsd in the seven-runner risk observation. Use the same reconciled equity as DD. Enforce 1.5x against both reconciled equity and wallet balance; keep the existing aggregate hard-cap precheck (crypto 3, stock 4, total 4.25, HYPE 1.5), pending exposure, canonical HOLD, daily 7.5% and margin checks.
- Receipt binds account scope, strategy scope, release SHA, plan SHA256, explicit allocation policy digest, entry time/reference, account observation time, DD proof ID, normalized quantity and risk observation. Freshness for the receipt/account/reference is at most 30s; cumulative DD freshness remains at most 120s.
- HYPE maximum cumulative contribution DD uses the existing evaluateRunnerDdEntry, strict >0.30 plus existing numerical tolerance, not a daily reset or current drawdown substitute. All seven attribution rows and net MTM amounts are checked for validity. Existing portfolio-DD precheck remains an additional independent guard; it is not silently removed. If a different global DD policy is adopted separately, that change needs its own formal review.
- A separately trusted verifier must authenticate receipt bytes, issuer, approved allocation policy, account and quote/filter provenance, and persisted non-reset DD continuity. Missing verifier or rejection stops before Root attestation or ENTRY_PENDING. A string label, mock proof ID or this candidate's return value is not a signature or authorization.

## Connection boundary

The candidate coordinator calls the combined quantity/DD check after causal BASE-before-WSIG clock checkpoint and before Root position attestation and ENTRY intent. Quantity comes only from that check. No independent requestedQuantity input remains. Existing restart/ownership protections are retained. OPEN positions continue through the unchanged STOP8-protected 48h reduce-only exit path without requiring new-entry sizing evidence. The existing native executor's independent Root grant, fresh Shared Risk, STOP, margin, venue quantity and single-writer checks remain mandatory.

Files:
- scripts/research/gpt02-h48-entry-sizing-dd-candidate.ts
- scripts/research/gpt02-h48-connected-coordinator.ts
- tests/gpt02-h48-connected-coordinator.test.ts

## Verification

Local Node/tsx suite: 61/61 PASS across the new candidate and existing native coordinator, sizing consistency, seven-runner risk and cumulative DD tests. Fixtures explicitly mock Root and order handoff; no signed live data or real order transport is used. Candidate tests cover missing/expired/wrong-pin receipts, unverified issuer, DD proof/equity/ledger/freshness, sticky maximum after recovery, exact 30% boundary, other-runner DD independence, cap/normalization/notional mismatches (including one step undersize), pending/portfolio safety, and protected exit.

## Formal completion blockers

This is a proposed quantity formula and an offline connected implementation, NOT evidence of the actual adopted allocation value or a production connection. Need authoritative targetGross policy/source and verified signer/receipt producer from the protected reconciled seven-runner MTM ledger; durable DD continuity and restart/rollover verification with real evidence; fresh pre-submit revalidation with the same binding under the real executor lease and formal Root/Owner approval for the new immutable release. No automatic release migration, order permission, deployment or modification of existing safety gates.
