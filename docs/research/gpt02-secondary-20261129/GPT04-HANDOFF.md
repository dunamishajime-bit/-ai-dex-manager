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

## HYPE post-period venue filter and GPT04 intake (2026-11-30)

`HYPE-postperiod-filter-audit.json` pins the archived 2026-11-11 ASTER exchangeInfo snapshot: HYPEUSDT tick 0.001, LOT_SIZE and MARKET_LOT_SIZE step 0.01, min notional 5 USD. Replaying all 27 historical H48 candidates with the native STOP8 ceiling rounds two modeled exit prices, changes no exit time/reason. This post-period snapshot is not historical filter proof; the model uses trade OHLC instead of MARK_PRICE. Exact authorized quantity still unknown; 1.5x is an owner-approved cap in draft evidence, not an allocation rule or signed authorization. The frozen H48 all-runner precheck also checks portfolio current DD >=30, unlike the research runner-only cumulative DD gate; distinguish this source-level conflict rather than claiming live parity.

GPT04 commit `33142315c7523ffd493425dbca470169059fbff2`, `docs/research/STABLE4_T15_ALIGNED_BULL_WALLET_20261130.json`, actually consumes GPT02 BULL candidate gzip (SHA256 7a4dbd76a88caf5a118413da374e0087e11682aaf9b1ee1d53b9f98c064aab82), 1503 IDLE, 44 FET, 46 HYPE. That is four-runner diagnostic only, not proof of full seven-runner intake. No other branch modified.

## V52 AMZN historical reference gate

`V52-AMZN-reference-audit.json` replays the frozen AMZN SHORT H1 gate over 753 source decision clocks, 751 reference-session clocks. Source status counts PASS 536 / BLOCK 211 / DATA_UNAVAILABLE 6; reference-session counts 535 / 210 / 6. Full archive versus confirmed prefix equality asserted at every clock. The 12 archived AMZN SHORT price-only selected candidates per fee case all pass; not actual L2 candidates. V11 archived envelope has 250 days, 87 possible price-only days and zero robust price candidates. Actual paired L2 remains missing. GPT04 latest f36a987c17481d2584a384905a0870c9db483430 adds seven-sleeve synthetic basis-stress matrix; not real annual L2 parity.
