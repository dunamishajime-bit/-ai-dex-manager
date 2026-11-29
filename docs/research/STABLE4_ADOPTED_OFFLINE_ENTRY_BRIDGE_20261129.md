# Adopted offline entry bridge — 2026-11-29

Research/BT candidate observations only. This does not replace any existing
runtime entry path, authorize trades, infer a fill from positive volume,
or establish a complete native shared-wallet BT.

PENGU: the existing 1344 H1 public-market reconstruction, native Binance
trigger, ASTER 5m close, P91 candidate selection and native ASTER base signal
are called directly. Review at the exact +5m boundary; no prior-bar open fill.
Mode flags and cooldown must be explicit. The flat and invalid-input adapter
fixtures pass. The separately tested P91 positive fixture is not a complete
dual-venue native-trigger replay. Existing-position exits remain separate.

Q102: current V4 selector (including D126) receives closed H1 history and
current open only; exact V4 clock, one slot and explicit universe inputs.
The small BTC/FET fixture is not a full-universe market run. The caller must
supply the actual adopted universe, source provenance and occupancy.
All review results are non-authoritative model candidates, not fills.
No annual/synthetic seven-runner PnL or signed MTM is asserted.
