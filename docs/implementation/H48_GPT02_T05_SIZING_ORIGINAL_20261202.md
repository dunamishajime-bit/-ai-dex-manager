# GPT02 T05: H48 fixed allocation source audit (2026-12-02)

Base 94a38fe44013527bccc03f3c055c526b8e4c9cce; original research 2f18e00f540c49173ab9330e1c69a6e7b32fe1f1. Offline only. No order authority.

Original CSV bytes and SHA256 directly verified on owner PC against pinned research archive. Seven source pins (five legacy, native entry, Owner candidate) and eight CSV files matched. HYPE modeled rows: 5 per fee arm at 1.0x (Nov 14); 6 per fee arm at 1.5x in each Nov 26 study; 4 per fee arm at 1.5x in Nov 27 R21_ONE. All notional/equity ratios matched the archived gross, and all execution verification flags were False. These are modeled fills, not official execution records.

Reproduction: python scripts/research/gpt02-h48-verify-original-gross-20261202.py ARCHIVE_ROOT (owner archive root C:\tmp\disdex-bt-20251001-20261001). Requires original local archive and pinned git objects. No output files created by verifier.

Owner source at 41a7674285f6db85714d7030beac9c7c458655ff states GROSS_CAPS_ONLY, hypeGross 1.5, ordersEnabled false, isSignedHpApproval false. Historical archive formalTargetGross is null. Formal target allocation, maximum notional, slippage and certificate TTL are unverified; do not default to cap. Fixed caps as instructed: crypto 3.0, stock 4.0, total 4.25, HYPE 1.5; runner cumulative DD 30%, shared daily loss 7.5%.

The pinned 20261201 priority conflict archive contains eight modeled early priority exits across both fee arms, not a current STOP8 permission. Do not add a priority exit or manufacture a resident TP. Existing 48h / STOP8 / 6h grid contract remains unchanged.

T05 source audit PASS; independent formal authorization remains BLOCKED. No source, plan or runtime policy modified.
