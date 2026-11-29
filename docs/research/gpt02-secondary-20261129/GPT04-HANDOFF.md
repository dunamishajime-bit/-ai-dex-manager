# GPT02 → GPT04 integration handoff (2026-11-30 JST)

Fixed research base: `41a7674285f6db85714d7030beac9c7c458655ff`. Offline only; no production change, no order authority.

## Integration contract

- Annual evaluation: 2025-10-01T00:00:00Z through 2026-10-01T00:00:00Z exclusive.
- Initial 10000 JPY, fees 10/30 bps independently, simple and compound independently. Crypto 3x, stock 4x, total 4.25x. Cumulative DD30 by runner; portfolio DD is a metric, not a global DD30 entry latch.
- Artificial: six regimes, 10 days warmup + 365 days evaluation, seed 202611272401. GPT03 shared legacy H1/M5 native arrays exact for all 8 GPT02 symbols; six complete replay outputs byte-identical. NPY H1 aggregate volumes have harmless floating-point differences but use manifest-pinned original H1 JSON for exact parity. No synthetic funding.
- `integration-tapes/manifest.json`: annual 887 candidate records (IDLE 849/FET 11/HYPE 27), 54020 observations, 8522 public modeled funding events, 525600 V52 coverage rows. Coverage rows are not trade candidates. Join crypto records by symbol+entryTs per runner. Preserve all rejects, not just admitted fills. Real IDLE retained 197 archived, 51 retained candidates remain unknown under latest TAO gate; do not admit UNKNOWN as PASS.
- `aligned-synthetic-handoff/manifest.json`: 16107 crypto candidates, 324120 decisions. Use `gpt03-shared-market-manifest.json` and `gpt03-shared-replay-proof.json` to bind shared data inputs.
- `annual-wallet-v2-summary.json`: 16 diagnostic cases; runner-only DD. NOT all-seven wallet. `gpt01-aligned-wallet-summary.json`: 24 artificial diagnostic cases. No assumptions that excluded peers were actually flat.
- `v52-annual-synthetic-summary.json`: 6 zero-basis control cases, 24 explicit synthetic basis/book stress cases. Separate from annual real data and shared baseline. No real stock L2 replacement. `v52-early-close-study-summary.json`: 24 research-only counterfactuals, cross-session trades 22→0. Not adopted, do not silently merge into baseline.
- `handoff-verified.json`: committed gzip+decoded digest and clock/join verification. Re-run `python -B scripts/research/gpt02-handoff-verify.py` from repo.

## FET lineage decision

Frozen `config/fetBrk48Runtime.ts`: lookbackHours=48, holdHours=24, postExitCooldownHours=24, hardStopPct=.05, floor +5%→+3%, trailing +8% giveback 4pp, maxGross=1.0, minResidualGross=.05. The Q102 `FET|BRK24_H48_V1.2` is a different route, not residual FET. `docs/implementation/H48_NON_HYPE_RESEARCH_CHECKPOINT_20261121.md`: no adoption of TIME_ONLY48 FET; MAX_HOLD48 did not shorten any of the 8 original modeled FET trades. `config/stable4-dd30-h48-plan.json` H48 scope HYPE_TREND_LONG only. Preserve frozen FET24 exit, do not invent H48 or independent trend gate. Later owner adoption, if claimed, must be separately pinned. `docs/research/STABLE4_FET_CANDIDATE_VS_PRODUCTION_TARGET_CHECK_20261128.md`: current production target absent. Candidate parity 11/11 does not certify installed live.

## Blockers, not completion claims

V52 annual paired ASTER L2/reference with seconds history and actual stock sessions; historical HYPE tick and sizing authority; IDLE 60 latest-gate unknown including 51 archived retained; separate FET trend/H48 adoption if any; seven-runner causal peer admission, preemption, pending, margin, official fills/funding/MTM. Do not label this full native seven-runner BT or production eligible. Current GitHub CI checks offline source fixtures and committed evidence; external archives and signed venue receipts are not supplied to CI.
