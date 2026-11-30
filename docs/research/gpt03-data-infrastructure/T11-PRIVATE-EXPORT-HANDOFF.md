# GPT03 T11 final handoff — 2026-11-30

## Status: BLOCKED_EXTERNAL_PRIVATE_SOURCE

Research/offline only. No production, order, cancellation, certificate or permission changes.

Prior signed GET aggregate receipts report 11 requested windows, 57 symbol trade queries, 193 official trade rows and 560 income rows (190 commission, 93 realized PnL, 145 funding, 132 rebate). The 193 classifications are candidates, not owner attestation. 26 funding rows and 132 rebates remain unresolved; ETH mixed commission remains unverified. No new signed GET or raw historical account rows obtained by this GPT03 checkpoint. Prior exact private-evidence path is not available. Existing production SSH preflight documents a restricted forced-command path, not a general-purpose export; do not bypass it. Public funding/BT results are not account cash flow proof.

## Offline handoff

The existing raw intake, exact order/owner reconciliation and one-way USDT MTM modules are linked by `scripts/research/stable4_gpt03_mtm_linked_review.py`. It verifies captured file hashes and previous capture counts, derives private normalized trade/order/income rows directly from the raw bytes, preserves IDs and decimal values, rejects duplicate economic identities, and checks all supplied timeline fill/Funding/rebate identities and amounts against raw source. No inference from prefixes. It does not certify the supplied owner evidence, signature origin, starting balances/positions, mark snapshots, completeness, external flows or commission/PnL deduplication.

Required input: authorized export of the original private raw capture, with manifest schema `gpt03-private-aster-raw-capture/v1` as defined in `stable4_gpt03_mtm_raw_intake.py`. Private source and normalized review must be outside the Git working tree. Optional owner-evidence JSON has `rawManifestSha256` and `ownerEvidence` list; optional timeline JSON follows `stable4_gpt03_mtm_timeline.py` and adds `rawManifestSha256`. Both are independently supplied, never generated from guesses.

Run from the GPT03 worktree (replace placeholders with authorized local paths):

```powershell
python -B scripts/research/stable4_gpt03_mtm_linked_review.py --manifest <private-manifest> --root <private-raw-directory> --private-output <private-review-json> --aggregate-output <aggregate-review-json>
```

Add `--owner-evidence <private-owner-evidence-json>` and `--timeline <private-timeline-json>` only when available. Outputs are new files only. No account identities or monetary amounts in aggregate output. Never Push private input or private output. Review any aggregate output before publishing. New capture with different counts requires distinct evidence/contract, not retroactively filling original archive.

## Peer snapshots observed at checkpoint

- GPT01 60af123f162e3f10382092f65e4b6528eadf28fe: V4/P91 loss attribution.
- GPT02 d71e51947dee5ac09775099d3359579d60549639: HYPE sizing provenance.
- GPT04 b308a639d4801f465cf25a0103a5738a742de4d3: aggregate entry-headroom sensitivity.
- GPT03 previous 38fcdce54d38cc1ade0713d7cc6886b79b2efb5e: public funding raw lineage CI 46351136480 SUCCESS.

No duplicate peer simulations. T01/T12 and public-data model workflows remain complete at their documented scopes. User-approved Yahoo V52 and mixed ASTER/Binance Q102 are reference models; no native annual L2 or formal MTM certification. T11 actual raw/owner/MTM remains blocked, not passed. Do not issue a certificate or enable trading based on this checkpoint.
