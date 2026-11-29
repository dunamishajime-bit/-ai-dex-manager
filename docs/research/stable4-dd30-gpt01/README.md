# GPT01 checkpoint — offline research only

Base: 41a7674285f6db85714d7030beac9c7c458655ff. No native strategy changes.

T02 annual standalone R21: 8760 H1 decision clocks; 390 unique candidates (307 OLD24, 83 NEW48), all 378 archived expected candidates reproduced. 12 additional late-period candidates are retained independently of model exit availability. At equal symbol/time the native source order is preserved (OLD24 before NEW48). 115 admitted, 114 closed, one open at the end. All four fee/sizing models saved independently. Model entry/exit, quantity, funding and MTM are not venue execution evidence. 70 clocks passed the native quality condition for all 13 symbols simultaneously; per-symbol quality blocks are retained, not bypassed. Funding archive has 1095 scheduled observations for each of 13 symbols; last closed M5 mark is a proxy. Exact entry/exit funding boundaries excluded. Initial 10000 JPY. No forced period-end exit.

Input archive: C:/tmp/disdex-d126-crossrunner-research-20261126/R21_TS_RAW_INPUT_20261127; ASTER funding: C:/tmp/disdex-bt-20251001-20261001/aster-public-funding. Input byte hashes and source Git/working byte hashes in T02-summary.json.

Reproduce from repository root: node --import tsx scripts/research/gpt01-r21-annual-model.ts INPUT_ARCHIVE FUNDING_ARCHIVE OUTPUT_DIRECTORY

T02 remaining: independent continuous synthetic execution under the same replay, complete raw archive provenance and integration with V4 other-route priority. Existing 24-case 72-day synthetic evidence remains separate, not annual evidence. T03/T04/T05 remain incomplete; do not treat this checkpoint as complete or ready for LIVE. No private input archives included, only derived modeled evidence.

Next: T02 synthetic, then T03 full native entry replay; T04 full P91 dual-venue history and M5 exits; T05 full-universe Q102 monthly cache and selected model replay.


## T02 annual artificial checkpoint
Six annual regimes, one existing seed per regime (202611272401), four fee/sizing models each. Original SHA-verified market function extracted without executing other archived code; unmodified generator extended from 72 to 375 days including 10-day warmup. Same native R21 replay, no synthetic funding by design, no data substitution in real market. DD30 overshoot retained. See synthetic/T02-synthetic-summary.json and per-case candidate/admission/trade/MTM tapes. T02 standalone annual real and artificial replays saved; raw archive provenance and V4 portfolio priority remain unresolved. T03 native candidate replay started, not yet certified.

DD peak observation includes pre-admission equity at each clock, then the fee-debited post-admission equity. The MTM tape records the latter; the independent audit reconstructs the former from sizing and fee.

## T03 native annual entry checkpoint
8,760 hourly clocks, 8,645 observed, 81 H1-gap blocks (one invalid BTC source bar), 34 native core reconciliation blocks. 2,537 candidate observations, 1,464 distinct candidate identities across 32 routes including R21, one first observed after eligible clock (not retroactively fillable). Adopted R21 attachment removes only legacy Y06 SHORT. All 41 original route exit specifications recorded, no claim all routes fire. 499 closed H1 lookback is an explicit historical response convention. Twelve monthly candidate/filtered ledgers, source and archive SHA256, rejected input rows, deduplicated candidate ledger and status summary saved in v4-entry/. T03 exit replay, synthetic V4 replay and shared portfolio admission remain incomplete; T04 and T05 remain incomplete.
