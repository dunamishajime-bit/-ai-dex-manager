import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

deploy = Path(__file__).resolve().parent
sys.path.insert(0, str(deploy))
import disdex_stable4_pinned_boot_restore as restore


class RecoveryTests(unittest.TestCase):
    def plan(self):
        return json.loads((deploy / "stable4-pinned-restart-20261208.json").read_bytes())

    def test_plan_fixes_seven_distinct_current_units_and_preserves_hype_override(self):
        with patch.object(restore, "trusted"):
            plan = restore.load_plan(deploy / "stable4-pinned-restart-20261208.json")
        self.assertEqual({row["scope"] for row in plan["runners"]}, set(restore.TAGS))
        hype = next(row for row in plan["runners"] if row["scope"] == "HYPE_TREND_LONG")
        self.assertNotEqual(hype["pin"][1], hype["unit"])
        self.assertTrue(any("/h48-stop8/" in path for path, _ in hype["artifacts"]))

    def test_missing_scope_is_rejected(self):
        plan = self.plan()
        plan["runners"].pop()
        with tempfile.TemporaryDirectory() as directory, patch.object(restore, "trusted"):
            path = Path(directory) / "plan.json"
            path.write_text(json.dumps(plan))
            with self.assertRaisesRegex(RuntimeError, "RESTORE_SCOPE"):
                restore.load_plan(path)

    def test_old_tick_and_future_tick_are_not_counted(self):
        row = self.plan()["runners"][0]
        for begin, end in [(100, 125), (160, 220)]:
            with patch.object(restore, "read_obj", return_value={"tickStartedAt": begin, "tickCompletedAt": end}), \
                    patch.object(restore, "now", return_value=200):
                self.assertIsNone(restore.tick_at(row, 50, 150))

    def test_shared_hold_uses_the_existing_owner_contract_and_keeps_exact_digest(self):
        plan = self.plan()
        with patch.object(restore, "_read_hold", return_value=({}, b"", "0"*64)) as check, \
                patch.object(restore, "_validate_shared_safety") as shared:
            with self.assertRaisesRegex(RuntimeError, "GLOBAL_HOLD_MISMATCH"):
                restore.verify_shared(plan)
        check.assert_called_once()
        shared.assert_not_called()
    def test_hour_boundary_runners_keep_their_live_cadence(self):
        self.assertEqual({scope for scope, count in restore.MINIMUM_TICKS.items() if count == 1},
                         {"PENGU_V8", "QUALITY102_CAUSAL_V1"})
        self.assertEqual(restore.TICK_MAX_AGE_MS["PENGU_V8"], 3_900_000)
        self.assertEqual(restore.TICK_MAX_AGE_MS["QUALITY102_CAUSAL_V1"], 3_900_000)
        self.assertEqual(restore.MINIMUM_TICKS["V12_V4"], 3)

    def test_active_runner_reuses_its_actual_start_clock(self):
        state = {"ActiveState":"active", "ExecMainStartTimestampMonotonic":"9000000"}
        with patch.object(restore.time, "monotonic_ns", return_value=10_000_000_000), \
                patch.object(restore, "now", return_value=20_000):
            self.assertEqual(restore.process_start_floor(state, 19_000), 18_000)
            self.assertEqual(restore.process_start_floor({"ActiveState":"inactive"}, 19000), 19000)
    def test_wrong_runner_instance_is_rejected(self):
        plan = self.plan()
        pins = {r["scope"]: {"sha": r["pin"][0], "serviceUnit": r["pin"][1]} for r in plan["runners"]}
        with patch.object(restore, "trusted"), patch.object(restore, "read_obj", return_value={"runners": pins}), \
                patch.object(restore, "sysctl", return_value="disdex-v12-v4@" + "0"*40 + ".service loaded active running"):
            with self.assertRaisesRegex(RuntimeError, "CONFLICTING_RUNNER_INSTANCE"):
                restore.verify_units(plan)

    def test_preflight_declares_only_flat_read_and_no_systemd_start(self):
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d) / "deployment-execution.lock"
            lock.touch()
            plan = self.plan()
            with patch.object(restore, "OPS", Path(d)), patch.object(restore, "trusted"), \
                    patch.object(restore.os, "geteuid", return_value=0), \
                    patch.object(restore, "load_plan", return_value=plan), \
                    patch.object(restore, "verify_units", return_value={}), patch.object(restore, "verify_shared"), \
                    patch.object(restore, "_safe_flat_get", return_value={"positions":0,"orders":0}), \
                    patch.object(restore, "sysctl") as systemctl, \
                    patch.object(sys, "argv", ["restore", "--mode", "preflight", "--plan", "plan.json"]):
                restore.main()
            systemctl.assert_not_called()


if __name__ == "__main__":
    unittest.main()
