# STABLE4 DD30 formal integration repair (2026-12-01)

This checkpoint repairs the implementation gap identified in PR #685 (`a227cceeea4c521a95d120cf915d6825bb5266d1`).  The repaired tree keeps the research lineage at `2f18e00f540c49173ab9330e1c69a6e7b32fe1f1` and leaves all order authority disabled.

## What is now connected

- QAON7 replays closed AVAX/BTC H1 data through `Qaon7Observer`, excludes immature labels, and exposes the actual prediction/cutoff instead of a fixed `null`.
- R21 is part of the V4 lifecycle: adopted identity, one-slot reservation, M5 deadline exit, actual final-fill clock, and the 12-hour symbol cooldown are checked by the formal lifecycle.
- R26 selection is enforced in the restored Idle runner before its formal bridge boundary.
- P91 is selected by the restored PENGU runner and must carry the closed ASTER M5 confirmation before the formal entry plan is recorded.
- H48 uses the restored native coordinator and supporting lifecycle, monitor, executor, journal, restart, resident STOP8, and retirement modules.  The formal bridge receives its actual position/exit boundary; no order seam is called.
- V4, Q102, PENGU, FET, IDLE, HYPE, and the combined V52 supervisor each cross `Stable4FormalRunnerBridge`.  Each report carries decision, entry-plan, position reconciliation, exit-plan, cumulative-DD state, and `orderAuthority:false`.

## Verification

The following checks were run from the repair tree:

- `tsc -p tsconfig.stable4-final.json --noEmit`: PASS.
- Formal seven-runner cycle: PASS; all seven entry plans exercised, `ordersSent=0`.
- QAON7 history runtime: PASS; matured training count 867 and a non-null prediction were produced from the fixture history.
- R21 adopted lifecycle: 7/7 PASS.
- P91 adopted lifecycle: 4/4 PASS.
- Restored H48 native/STOP8 suites: coordinator 37/37, lifecycle 4/4, monitor 5/5, executor 9/9, resident STOP8 8/8, protected restart 6/6, production gates 6/6, STOP8 policy 4/4, retirement 6/6, all PASS.
- QAON7 deadline/observation, runner cumulative-DD, Idle live path/parity, HYPE priority-exit, Q102 runtime wiring, and PENGU scheduling suites: PASS.
- `stable4-dd30-feature-loss-audit.ts`: 14/14 source integration checks PASS.  The machine-readable result is `stable4-dd30-feature-loss-audit.json` in the external research output directory.

## BT evidence

`scripts/research/stable4-dd30-integrated-bt.ts` was executed against the repaired formal boundary (not by rebinding `native-contract-replay.json`).  It completed four annual conditions (10/30 bps × simple/compound) and 24 synthetic conditions (six regimes × 10/30 bps × simple/compound).  The result is stored under:

`C:\Users\dis\Desktop\DisDex_AI_Files\01_BT_Research\2026-12-01_stable4-dd30-final-integration\stable4-dd30-integrated-formal-plan-replay.json`

The replay asserts `ordersSent=0`, `cancelsSent=0`, and `positionChangesSent=0` for every condition.  Simple mode uses fixed initial-capital sizing; compound mode uses current-equity sizing.

## Explicit limits

This is an implementation and formal plan-replay checkpoint.  It is not a signed ASTER execution/MTM certificate, does not authenticate proxy marks as fills, and does not manufacture unavailable V52 native L2 history, IDLE TAO H1 history, or official Runner ownership.  LIVE authorization, GLOBAL HOLD transitions, and real orders remain outside this change.
