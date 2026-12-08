import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

deploy = Path(__file__).resolve().parent
sys.path.insert(0, str(deploy))
import disdex_aster_capacity_cutover_preflight as cutover


class CutoverPreflightTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((deploy / "stable4-aster-capacity-cutover-inputs-20261208.json").read_bytes())
        self.previous = json.loads((deploy / "stable4-pinned-restart-20261208.json").read_bytes())

    def test_plan_binds_all_seven_scopes_and_no_optional_reservation(self):
        cutover.validate(self.plan, self.previous)
        dropin = cutover.closed_cache_dropin(self.plan)
        self.assertIn(b"DISDEX_ASTER_SHARED_CLOSED_BARS_DIR=/var/lib/disdex/shared/", dropin)
        self.assertNotIn(b"GLOBAL_RATE_BUDGET", dropin)

    def test_manifest_cannot_collapse_hype_into_peers_or_enable_reservations(self):
        changed = copy.deepcopy(self.plan)
        changed["releases"]["hype"]["scopes"] = ["V52"]
        with self.assertRaisesRegex(RuntimeError, "CAPACITY_RUNNER_SCOPE_CHANGED"):
            cutover.validate(changed, self.previous)
        changed = copy.deepcopy(self.plan)
        changed["config"]["reserveSafetyCapacity"] = True
        with self.assertRaisesRegex(RuntimeError, "CAPACITY_POLICY_CHANGED"):
            cutover.validate(changed, self.previous)

    def test_candidate_paths_must_be_relative_and_confined(self):
        changed = copy.deepcopy(self.plan)
        changed["releases"]["hype"]["files"]["../outside"] = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "CAPACITY_SOURCE_PATH_INVALID"):
            cutover.validate(changed, self.previous)

    def test_history_phase_cannot_be_shadowed_by_existing_dropin(self):
        changed = copy.deepcopy(self.plan)
        changed["historyTimer"]["file"] = cutover.HISTORY_TIMER_PATH + ".d/50-aster-background-phase.conf"
        with self.assertRaisesRegex(RuntimeError, "CAPACITY_HISTORY_DROPIN_INVALID"):
            cutover.validate(changed, self.previous)
        self.assertGreater(cutover.HISTORY_PHASE_PATH, cutover.HISTORY_INTERVAL_PATH)

    def test_staging_cannot_produce_a_live_enable_receipt(self):
        with patch.object(cutover, "read_current", return_value=self.previous), \
                patch.object(cutover.boot, "verify_shared"), \
                patch.object(cutover.boot, "inspect_units", return_value={
                    scope: {"ActiveState": "active", "SubState": "running", "MainPID": "7",
                            "OrderPermitCurrent": scope != "HYPE_TREND_LONG"}
                    for scope in cutover.boot.TAGS
                }), patch.object(cutover, "stage_status", return_value="VERIFIED"), \
                patch.object(cutover, "verify_reservation_off"), patch.object(cutover, "verify_current_history"), \
                patch.object(cutover.boot, "_safe_flat_get", return_value={"positions": 0, "orders": 0}), \
                patch.object(cutover.boot, "verify_cycles") as cycles:
            result = cutover.preflight(self.plan)
        self.assertEqual(result["status"], "CAPACITY_READONLY_ASSESSMENT")
        self.assertEqual(result["nextReleasePermissions"], "NOT_VERIFIED")
        self.assertFalse(result["activationPerformed"])
        self.assertFalse(result["existingHypePermitCurrent"])
        self.assertEqual(result["historyTimer"], "EXISTING_SOURCE_AND_TIMER_VERIFIED")
        cycles.assert_not_called()

    def test_six_predecessor_permissions_must_be_current_to_prepare_replacements(self):
        with patch.object(cutover, "read_current", return_value=self.previous), \
                patch.object(cutover.boot, "verify_shared"), \
                patch.object(cutover.boot, "inspect_units", return_value={
                    scope: {"ActiveState": "active", "SubState": "running", "MainPID": "7",
                            "OrderPermitCurrent": scope != "V52"}
                    for scope in cutover.boot.TAGS
                }):
            with self.assertRaisesRegex(RuntimeError, "ORDER_AUTHORITY_NOT_CURRENT:V52"):
                cutover.preflight(self.plan)


if __name__ == "__main__":
    unittest.main()
