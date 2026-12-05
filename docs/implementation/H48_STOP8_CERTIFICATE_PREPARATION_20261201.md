# H48 STOP8 certificate-only preparation checkpoint (2026-12-01)

Base: 72edb012e30c07f484b875b67b8e5f8ba22fb0c5. No production deployment or trading mutation.

The legacy TIME_ONLY issuer is not a STOP8 issuer. It pins an older SHA, sets residentStopRequired=false, and its workflow also arms GLOBAL HOLD. Do not run it for this task.

This branch adds a pure, offline preparation and verification contract. It accepts canonical immutable plan bytes and the exact HP-redeemed approval record plus an Owner-signed token and trusted public key. It checks the source SHA, plan digest, scope, operation, time, STOP8, caps and risk parameters before constructing the certificate and separate non-order receipt in memory. It invokes the existing runtime's cryptographic certificate and receipt validators. It has no file installation, HP API, signing, or permit issuance functionality.

Production blockers:
- Exact HYPE immutable release SHA: must come from actual HYPE runtime after the independent six-Runner work; not automatically the newest master.
- Owner-approved maxEntryNotionalUsd, maxSlippageBps (positive and <=30), and certificate lifetime: no defaults or guessed values. The test values are synthetic and never eligible for real use.
- HP does not yet recognize HYPE_STABLE4_H48_STOP8_LIVE. A reviewed request operation and exact SHA/plan allowlist, Owner approval and short-lived redemption are still required. Do not modify the approval store directly.
- A separately reviewed protected Root certificate installer must use trusted immutable release bytes, trusted public key, official HP record, single-writer lock and root-owned immutable output paths, independently attest readback, and refuse existing conflicting files. Do not create an order-enable permit or rearm GLOBAL HOLD in the certificate-only workflow.
- All LIVE authorization is separate.

The VPS inspection showed four old H48 TIME_ONLY certificates and no STOP8 certificate or issuance directory. This checkpoint does not claim a certificate has been issued.
