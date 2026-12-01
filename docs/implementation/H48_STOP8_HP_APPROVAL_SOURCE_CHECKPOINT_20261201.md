# STOP8 HP approval source checkpoint (2026-12-01)

Source-only changes on research/h48-stop8-certificate-only-20261201, based on e6663dfc8c99b5c4f2ef44eb8071c713dbb5daf3. No deployment or approval issuance.

- Separate STOP8 operation registered in type/policy map. Publish, OTP signing and redemption independently reject all unregistered source/plan pairs. The reviewed pin list is intentionally empty. No guessed limits or current-master substitution.
- Certificate/receipt readback is separated from the permit readback; no permit or order authority is granted.
- The existing v2 approval token requires ordersEnabled=true for the certificate policy; this is NOT a permit. An independently protected, exact permit remains required. Do not reuse TIME_ONLY, generic HYPE restore, or six-runner approvals.
- Before registering a candidate: complete native runtime and protected issuer review, validate exact approved plan limits and source pins, review HP UI disclosure and request workflow, run full HP and H48 CI. No production approval request can be created with this checkpoint alone.
- Master and production untouched. No order or service mutations.
