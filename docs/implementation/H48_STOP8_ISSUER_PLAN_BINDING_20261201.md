# STOP8 issuer and runtime plan binding

Source-only research change; no VPS or approval mutation.

The certificate contains copied notional, slippage and expiration fields. Verifying the signed plan digest without comparing those fields is insufficient. The shared plan validator now checks the actual immutable plan bytes at issuance and runtime readback, including the exact TTL. The future issuer must install the canonical plan as <sourceSha>.plan.json in the STOP8 certificate directory. Missing/altered plan fails closed. UI displays CERTIFICATE ONLY, not order enablement, for this operation.

No production candidate is registered. The protected issuer, native runtime, reviewed immutable plan, official approval, and CI still require completion. Existing TIME_ONLY certificates are not converted.
