# STABLE4 Pre-Authentication Stability Gates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make the six-Runner STABLE4 order-enable route fail closed unless service restart stability, fresh SHA-bound heartbeats, and a three-cycle post-activation audit all pass before the Owner token is consumed.

**Architecture:** Add read-only runtime/heartbeat validators to the Root bundle helper, call them in readiness and authenticated preflight, and run the same checks after installation inside the rollback-protected transaction. The GitHub workflow will require the post-activation audit result but will not bypass GLOBAL HOLD or venue mutation guards.

**Tech Stack:** Python unittest, Python Root deployment helper, GitHub Actions YAML, existing signed ASTER read-only diagnostic.

**Spec:** Existing STABLE4 six-Runner bundle manifest and formal order-enable workflow; no change to Runner economics, HYPE H48 scope, GLOBAL HOLD, STOP, or order authority.

## Global Constraints

- Exact Source SHA and plan binding remain immutable.
- GLOBAL HOLD remains active and byte-identical.
- ASTER signed GET remains read-only with positions/orders/mutations all zero.
- HYPE remains outside the six-Runner bundle.
- No test order, cancel, position change, STOP mutation, or Kill Switch clear is allowed.

## Review Focus

- Nullable shared Aster cooldown remains accepted while malformed non-null values fail closed.
- A stale or SHA-mismatched heartbeat blocks before approval redemption.
- A PID or NRestarts change across the three stability samples blocks and triggers rollback.
- Post-activation failure removes permits/drop-ins and restores the previous service wiring.
- Workflow cannot report success without three post-activation cycles and zero venue mutations.

### Task 1: Pre-auth runtime validation

**Files:**
- Modify: scripts/ops/deploy/disdex_runner_scoped_order_enable.py
- Test: scripts/ops/test_disdex_stable4_runner_bundle.py

- [ ] Add failing heartbeat freshness/SHA and three-sample restart-stability tests.
- [ ] Run the focused unittest and confirm the new tests fail because validators are absent.
- [ ] Implement strict heartbeat and service snapshot validators.
- [ ] Call them from readiness and authenticated bundle preflight.
- [ ] Run focused tests and the existing bundle test suite.

### Task 2: Rollback-protected post-activation audit

**Files:**
- Modify: scripts/ops/deploy/disdex_runner_scoped_order_enable.py
- Test: scripts/ops/test_disdex_stable4_runner_bundle.py

- [ ] Add a three-cycle post-activation result contract and test its output.
- [ ] Run the focused test red.
- [ ] Implement post-install checks for heartbeat/SHA/PID/NRestarts, GLOBAL HOLD digest, Shared Risk, and signed flat GET.
- [ ] Ensure any failure remains inside the existing rollback exception path.
- [ ] Run focused tests and mutation-zero regression tests.

### Task 3: Workflow contract and evidence

**Files:**
- Modify: .github/workflows/disdex-stable4-runner-bundle-order-enable.yml
- Test: scripts/ops/test_disdex_stable4_runner_bundle_workflow.py

- [ ] Add a failing static workflow test requiring postActivationCycles=3 and POST_ACTIVATION_STABILITY=PASS.
- [ ] Run the focused workflow test and confirm it fails.
- [ ] Assert the Root result contains the three-cycle audit and keep existing exact identity/mutation assertions.
- [ ] Run workflow contract tests and all required CI checks.

### Task 4: Release evidence

**Files:**
- Create: docs/production/STABLE4_PREAUTH_STABILITY_GATES_20261205.md

- [ ] Record the final source/plan, test runs, VPS read-only observations, and the exact condition for issuing a fresh approval request.
- [ ] Do not issue or redeem Owner authentication until Tasks 1-3 are merged and the exact candidate request is freshly published.
