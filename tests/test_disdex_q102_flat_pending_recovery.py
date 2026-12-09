import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_q102_flat_pending_recovery as recovery


class Q102FlatPendingRecoveryTest(unittest.TestCase):
    runtime = recovery.gate.PINNED_SOURCE_BY_RUNNER[recovery.RUNNER]

    def setUp(self):
        self.state = {"strategyId": recovery.RUNNER, "mode": "LIVE", "runtimeCommitSha": self.runtime,
                      "pending": {"phase": "manual_review", "reduceOnly": False, "side": "SELL",
                                  "lastError": "Q102_RECONCILED_RESULT_IDENTITY_MISMATCH"}}
        self.raw = json.dumps(self.state).encode()
        self.plan = {"schema": recovery.SCHEMA, "runner": recovery.RUNNER, "runtimeSha": self.runtime,
                     "ordersEnabled": False, "pendingStateSha256": recovery.digest(self.raw),
                     "killSwitchSha256": "a" * 64,
                     "sourceSha256": dict.fromkeys(recovery.SOURCE_FILES, "b" * 64)}

    def test_no_order_plan_binds_the_exact_stopped_incident(self):
        self.assertEqual(recovery.load_plan(json.dumps(self.plan)), self.plan)
        recovery.require_pending(self.raw, self.plan)
        with self.assertRaisesRegex(ValueError, "Q102_REPAIR_STATE_CHANGED"):
            recovery.require_pending(self.raw + b" ", self.plan)
        for field, value in (("ordersEnabled", True), ("runtimeSha", "c" * 40), ("runner", "V12_V4")):
            with self.assertRaisesRegex(ValueError, "Q102_REPAIR_PLAN_INVALID"):
                recovery.load_plan(json.dumps({**self.plan, field: value}))

    def test_reduce_only_and_local_position_are_never_flat_entry_repair(self):
        for state in ({**self.state, "position": {"quantity": 1}},
                      {**self.state, "pending": {**self.state["pending"], "reduceOnly": True}}):
            raw = json.dumps(state).encode()
            with self.assertRaisesRegex(ValueError, "Q102_REPAIR_INCIDENT_NOT_CURRENT"):
                recovery.require_pending(raw, {**self.plan, "pendingStateSha256": recovery.digest(raw)})

    def test_current_incident_requires_matching_book_and_preserves_existing_authority(self):
        plan = {**self.plan, "runtimeSha": recovery.GUARD_RUNTIME, "schema": recovery.GUARD_SCHEMA,
                "runnerPlanSha256": "1" * 64, "bundlePlanSha256": "2" * 64,
                "permitSha256": "3" * 64, "activationSha256": "4" * 64}
        self.assertEqual(recovery.load_plan(json.dumps(plan)), plan)
        raw = json.dumps({**self.state, "runtimeCommitSha": recovery.GUARD_RUNTIME,
                          "pending": {**self.state["pending"], "symbol": "FETUSDT",
                                      "reservationId": "uncertain"}}).encode()
        with self.assertRaisesRegex(ValueError, "Q102_REPAIR_INCIDENT_NOT_CURRENT"):
            recovery.require_pending(raw, {**plan, "pendingStateSha256": recovery.digest(raw)})
        with self.assertRaisesRegex(ValueError, "Q102_REPAIR_PLAN_INVALID"):
            recovery.load_plan(json.dumps({**plan, "activationSha256": ""}))

    def test_requires_three_explicit_no_mutation_rounds(self):
        proof = {"status": "VERIFY_ONLY_PASS", "rounds": 3, **dict.fromkeys(recovery.COUNTERS, 0)}
        recovery.validate_receipt(proof, False)
        for updates in ({"rounds": 2}, {"ordersSent": 1}, {"positionChangesSent": False},
                        {"status": "NO_EXPOSURE_PENDING_RECOVERED"}):
            with self.assertRaisesRegex(ValueError, "Q102_REPAIR_RECEIPT_INVALID"):
                recovery.validate_receipt({**proof, **updates}, False)

    def test_root_diagnostics_do_not_expose_secret_paths_or_payloads(self):
        self.assertEqual(recovery.failure_code(ValueError("approval target mismatch")),
                         "Q102_REPAIR_APPROVAL_TARGET_MISMATCH")
        self.assertEqual(recovery.failure_code(ValueError("PERMIT_KILL_BINDING_INVALID:confidential detail")),
                         "PERMIT_KILL_BINDING_INVALID")
        self.assertEqual(recovery.failure_code(FileNotFoundError(2, "missing", "/private/secret")),
                         "Q102_REPAIR_MISSING_ROOT_INPUT")
        self.assertEqual(recovery.failure_code(BlockingIOError(11, "locked")),
                         "Q102_REPAIR_DEPLOYMENT_LOCK_BUSY")

    def test_waits_for_transient_failed_daemon_before_suppressing_restart(self):
        unit = "disdex-quality102-causal-v1@" + self.runtime + ".service"
        with (patch.object(recovery, "read_trusted", return_value=self.raw),
              patch.object(recovery.monitor, "unit_state",
                           side_effect=[("active", "running"), ("activating", "auto-restart")]),
              patch.object(recovery.monitor, "unit_property", return_value="0"),
              patch.object(recovery.monitor, "stop_unit") as stop,
              patch.object(recovery.time, "sleep") as delay):
            recovery.quiesce_failed_unit(unit, self.plan)
        delay.assert_called_once()
        stop.assert_called_once_with(unit)

    def test_never_quiesces_after_local_state_changes(self):
        with (patch.object(recovery, "read_trusted", return_value=b"changed"),
              patch.object(recovery.monitor, "stop_unit") as stop):
            with self.assertRaisesRegex(ValueError, "Q102_REPAIR_STATE_CHANGED"):
                recovery.quiesce_failed_unit("test.service", self.plan)
        stop.assert_not_called()

    def test_can_resume_only_after_the_bound_archive_and_exact_recovery_transition(self):
        archived_state = {**self.state, "lastProcessedReferenceTs": 800, "updatedAt": 1000,
                          "pending": {**self.state["pending"], "createdAt": 1000,
                                      "referenceTs": 950, "idempotencyKey": "original-entry"}}
        archive = json.dumps(archived_state).encode()
        plan = {**self.plan, "pendingStateSha256": recovery.digest(archive)}
        recovered = {key: value for key, value in archived_state.items() if key != "pending"}
        recovered.update(lastCompletedIdempotencyKey="original-entry", lastProcessedReferenceTs=950,
                         lastReconciledAt=1050, updatedAt=1050)
        raw = json.dumps(recovered).encode()
        recovery.require_recovered_state(raw, archive, plan)
        for change in ({"pending": archived_state["pending"]}, {"position": {"quantity": 1}},
                       {"lastCompletedIdempotencyKey": "other"}, {"lastProcessedReferenceTs": 960},
                       {"runtimeCommitSha": "f" * 40}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "RECOVERED_STATE_MISMATCH"):
                recovery.require_recovered_state(json.dumps({**recovered, **change}).encode(), archive, plan)
        with self.assertRaisesRegex(ValueError, "STATE_CHANGED"):
            recovery.require_recovered_state(raw, archive + b" ", plan)

    def test_resume_waits_for_a_real_reconciled_mark_but_never_retries_changed_hold(self):
        with (patch.object(recovery, "existing_authority",
                           side_effect=[ValueError("LIVE_DD_LEDGER_NOT_RECONCILED"), ("permit", "bundle")]) as check,
              patch.object(recovery.time, "sleep") as delay):
            self.assertEqual(recovery.authority_after_recovery(self.runtime, "unit", "hold"), ("permit", "bundle"))
            self.assertEqual(check.call_count, 2)
            delay.assert_called_once_with(2)
            delay.reset_mock()
            check.side_effect = ValueError("Q102_REPAIR_HOLD_CHANGED")
            with self.assertRaisesRegex(ValueError, "Q102_REPAIR_HOLD_CHANGED"):
                recovery.authority_after_recovery(self.runtime, "unit", "hold")
            delay.assert_not_called()
