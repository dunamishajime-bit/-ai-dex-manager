# STABLE4 DD30 final integration handoff

Candidate source base: `master@97ef8e69500e5e875228f062ecd2d94cc1f830cf`.
The earlier local comparison snapshot `5f1dfb6487259514c561dc400036aae31b75f0b1` is retained only as provenance; it is not the PR base.
Latest verified research reference: `research/dd30-verified-offline-20261130@2f18e00f540c49173ab9330e1c69a6e7b32fe1f1`.

Selective integration is complete for the V4 causal repair, QAON7 observation kernel/adapter, cumulative runner-DD ledger, HYPE priority-exit conflict gate, official-MTM intake gate, V52 evidence gate, and pinned annual/synthetic report validators. The research branch was not merged wholesale.

The candidate remains fail-closed. `ordersEnabled=false`, `orderAuthority=false`, no formal workflow was executed, and no VPS, venue, position, STOP, Kill Switch, or GLOBAL HOLD mutation was performed.

Open gates: Q102 strict deadline exits, H48 sizing and priority ownership, native V52 L2 history, official MTM owner join, IDLE TAO history, and DD30 hard-ceiling/risk-outcome proof. HYPE's four priority rows are represented as a separate contract conflict and are not wired into H48 STOP8.

The native Q102 runtime deadline contract itself is verified: fresh observed quote plus wall-clock deadline, hard-stop precedence, and no M5-volume dependency are covered by `tests/dd30-q102-native-deadline.test.ts` (3/3). The remaining Q102 blocker is the 34 historical annual exit records whose venue-executable price/owner evidence is absent; the unadopted overdue proxy is not promoted.

The H48 DD30 order-enable plan was corrected in the candidate after a source/config audit found stale caps. It now binds Crypto 3.0x, Stock 4.0x, Total 4.25x, HYPE 1.5x, V4 new-entry DD hold 30%, Shared Risk daily loss 7.5%, and requires a resident STOP8 while keeping the time-only policy's resident TP disabled. This is a plan-integrity correction only; it does not establish the missing source-bound targetGross, signed quantity receipt, or four priority-exit ownership proofs.

The annual and six-scenario synthetic reports are pinned evidence summaries, not full-native seven-runner certification. Their large DD overshoots and proxy/native limitations are retained. Formal CI/Owner/Root approval and production cutover must be a later, separately scoped operation after these gates are resolved.

The external-proof-free implementation pass is now integrated in the candidate. R21_ONE (OLD24/NEW48, gross 0.30, STOP8 and 12-hour cooldown), IDLE R26's 849/197 history gate, the P91 Binance-H1 plus ASTER-closed-M5 shadow bridge, the QAON7 durable observation path, H48 Native STOP8 observation coordinator with quantity normalization, and the seven-runner sticky cumulative-DD report are present under `lib/`. All paths return `orderAuthority=false` and `ordersEnabled=false`; no executor or permit was connected. `native-contract-replay.json` records the contract binding against the pinned annual and six-scenario synthetic evidence without upgrading proxy marks or synthetic MTM into venue certification.

