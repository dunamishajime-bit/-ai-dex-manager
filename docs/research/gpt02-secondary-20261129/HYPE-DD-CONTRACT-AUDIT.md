# HYPE DD contract audit — 2026-11-30

Fixed source 41a7674285f6db85714d7030beac9c7c458655ff. Offline regression only; no live changes, approval or order authority.

- lib/hype-h48-allrunner-risk-precheck.ts checks portfolio currentDrawdownPct >=30, and H48NativeStop8Coordinator calls this before its entry handoff. It does not consume the per-runner cumulative DD state.
- lib/disdex-runner-cumulative-dd.ts evaluates maximumDd >0.30 (fraction), sticky across recovery/days, against release-bound fresh state. At this frozen source, its entry evaluator is referenced by stable4-seven-runner-dryrun-gate.ts, not the H48 coordinator.
- tests/gpt02-hype-dd-contract-audit.test.ts reproduces the four divergent DD-only outcomes: unrelated losses, recovered own breach, exact 30%, own loss masked by other profits. Also verifies agreement below/above threshold, stale/missing/wrong-SHA/corrupt state rejected, and unchanged GLOBAL HOLD / margin holds.
- Local regression 22/22 PASS (8 new, 6 native H48 precheck, 8 existing runner DD). Fabricated test-only input records, not signed evidence.
- No production patch: changing an entry safety contract requires separate scope review, genuine reconciled ledger and signed account marks, monotonic persisted state, exact release binding, and all independent Owner/Root/Gross/margin/Shared Risk/STOP8 gates. No authorization by either test or a DD-only PASS. H48 quantity also remains externally supplied, not determined by the 1.5x ceiling.

Integration status: GPT04 commit d1193efba16cb4ed5f286055afafdeba1ffd8aca adds common PENGU/Q102 six-runner BULL diagnostics; V52 remains separate. GPT03 latest commit e3c0fdd53e23050dc2603256a2298ad21b8523d9 updates common handoff integrity CI, not new historical TAO/L2 evidence. Do not claim unavailable history resolved.
