# Three research exit model/accounting bridge fixture

This test invokes existing R21, FET and HYPE offline exit models with
explicit synthetic entry prices and M5 bars. It passes their returned
modeled exit timestamps and prices to the common-wallet accounting test.
The four 10/30bps and fixed/current-equity cases match independently
calculated terminal balances. The fixture verifies conservative ambiguous
STOP-first behavior and FET's floor only after the completed prior bar.

The three entry events, gross values, HYPE protection parameters and zero
funding are fixture inputs, not adopted full-runtime entry decisions.
HYPE's static model is not proof of full H48 lifecycle parity. There is no
source-generated seven-runner market replay, production authority, venue
fill, signed MTM, or investment performance claim. No production or
adopted source code was changed.
