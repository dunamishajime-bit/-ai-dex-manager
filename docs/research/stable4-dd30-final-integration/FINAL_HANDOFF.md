# STABLE4 DD30 final integration handoff

Candidate source base: `master@97ef8e69500e5e875228f062ecd2d94cc1f830cf`.
The earlier local comparison snapshot `5f1dfb6487259514c561dc400036aae31b75f0b1` is retained only as provenance; it is not the PR base.
Latest verified research reference: `research/dd30-verified-offline-20261130@2f18e00f540c49173ab9330e1c69a6e7b32fe1f1`.

Selective integration is complete for the V4 causal repair, QAON7 observation kernel/adapter, cumulative runner-DD ledger, HYPE priority-exit conflict gate, official-MTM intake gate, V52 evidence gate, and pinned annual/synthetic report validators. The research branch was not merged wholesale.

The candidate remains fail-closed. `ordersEnabled=false`, `orderAuthority=false`, no formal workflow was executed, and no VPS, venue, position, STOP, Kill Switch, or GLOBAL HOLD mutation was performed.

Open gates: Q102 strict deadline exits, H48 sizing and priority ownership, native V52 L2 history, official MTM owner join, IDLE TAO history, and DD30 hard-ceiling/risk-outcome proof. HYPE's four priority rows are represented as a separate contract conflict and are not wired into H48 STOP8.

The annual and six-scenario synthetic reports are pinned evidence summaries, not full-native seven-runner certification. Their large DD overshoots and proxy/native limitations are retained. Formal CI/Owner/Root approval and production cutover must be a later, separately scoped operation after these gates are resolved.

