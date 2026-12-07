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

    def test_requires_three_explicit_no_mutation_rounds(self):
        proof = {"status": "VERIFY_ONLY_PASS", "rounds": 3, **dict.fromkeys(recovery.COUNTERS, 0)}
        recovery.validate_receipt(proof, False)
        for updates in ({"rounds": 2}, {"ordersSent": 1}, {"positionChangesSent": False},
                        {"status": "NO_EXPOSURE_PENDING_RECOVERED"}):
            with self.assertRaisesRegex(ValueError, "Q102_REPAIR_RECEIPT_INVALID"):
                recovery.validate_receipt({**proof, **updates}, False)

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
