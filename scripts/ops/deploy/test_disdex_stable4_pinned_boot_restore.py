import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

deploy = Path(__file__).resolve().parent
sys.path.insert(0, str(deploy))
import disdex_stable4_pinned_boot_restore as restore
import disdex_aster_capacity_cutover_preflight as capacity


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

    def test_boot_restore_still_rejects_an_expired_hype_permit(self):
        with patch.object(restore, "inspect_units", return_value={
            "HYPE_TREND_LONG": {"OrderPermitCurrent": False},
        }):
            with self.assertRaisesRegex(RuntimeError, "ORDER_AUTHORITY_NOT_CURRENT:HYPE_TREND_LONG"):
                restore.verify_units(self.plan())

    def test_hype_warmup_checks_private_permit_without_accepting_it_as_live(self):
        plan = self.plan()
        row = next(row for row in plan["runners"] if row["scope"] == "HYPE_TREND_LONG")
        permit = next(path for path, _ in row["artifacts"] if path.endswith(".order-enable.json"))
        document = {"approvedSha": row["sha"], "scope": row["scope"], "ordersEnabled": True,
                    "killSwitchSha256": plan["holdSha256"], "expiresAt": 1_000_000}
        raw = json.dumps(document).encode()
        expected_hashes = dict(row["artifacts"])
        expected_hashes[permit] = hashlib.sha256(raw).hexdigest()
        plan["runners"] = [{**row, "artifacts": list(expected_hashes.items())}]
        pins = {row["scope"]: {"sha": row["pin"][0], "serviceUnit": row["pin"][1]}}
        unit_files = [path for path in expected_hashes if path.endswith((".conf", ".service"))]
        status = {"LoadState": "loaded", "NeedDaemonReload": "no", "ActiveState": "active",
                  "WorkingDirectory": str(restore.RELEASES / row["sha"]), "DropInPaths": " ".join(unit_files[:-1]),
                  "FragmentPath": unit_files[-1]}
        with (patch.object(restore, "trusted"),
              patch.object(restore, "digest", side_effect=lambda path: expected_hashes[path.as_posix()]),
              patch.object(restore, "read_obj", side_effect=[{"runners": pins}] * 3 + [document]),
              patch.object(restore, "sysctl", return_value=row["unit"]),
              patch.object(restore, "run_state", return_value=status),
              patch.object(restore, "now", return_value=1),
              patch.object(Path, "read_text", return_value=row["sha"]),
              patch.object(Path, "exists", side_effect=[False, True]),
              patch.object(Path, "is_symlink", return_value=False)):
            observed = restore.inspect_units(plan, withheld_hype_permit=raw)
            self.assertFalse(observed[row["scope"]]["OrderPermitCurrent"])
            with self.assertRaisesRegex(RuntimeError, "HYPE_WARMUP_PERMIT_ALREADY_PRESENT"):
                restore.inspect_units(plan, withheld_hype_permit=raw)
            observed = restore.verify_units(plan)
            self.assertTrue(observed[row["scope"]]["OrderPermitCurrent"])



    def test_single_v4_recovery_checks_its_permit_and_starts_only_its_exact_unit(self):
        plan = self.plan()
        row = next(row for row in plan["runners"] if row["scope"] == "V12_V4")
        active = {"ActiveState": "active", "SubState": "running", "OrderPermitCurrent": True, "MainPID": "123"}
        states = {scope: active.copy() for scope in restore.TAGS}
        states["HYPE_TREND_LONG"]["OrderPermitCurrent"] = False
        states["V12_V4"].update(ActiveState="failed", SubState="failed", MainPID="0")
        with (patch.object(restore, "trusted"), patch.object(restore, "digest", return_value="same"),
              patch.object(restore, "inspect_units", side_effect=[states, states, {**states, "V12_V4": active}]),
              patch.object(restore, "verify_shared"), patch.object(restore, "_safe_flat_get", return_value={}),
              patch.object(restore, "sysctl") as ctl):
            result = restore.restore_existing_v4(plan, Path("plan.json"))
        ctl.assert_called_once_with("start", row["unit"])
        self.assertEqual(result["sourceSha"], row["sha"])

        states["V12_V4"]["OrderPermitCurrent"] = False
        with (patch.object(restore, "trusted"), patch.object(restore, "digest", return_value="same"),
              patch.object(restore, "inspect_units", return_value=states),
              patch.object(restore, "sysctl") as ctl):
            with self.assertRaisesRegex(RuntimeError, "ORDER_AUTHORITY_NOT_CURRENT:V12_V4"):
                restore.restore_existing_v4(plan, Path("plan.json"))
        ctl.assert_not_called()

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

    def test_rotation_refuses_a_different_installed_plan(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(restore, "INSTALL", Path(directory)), \
                patch.object(restore, "trusted"), patch.object(restore, "verify_units") as units:
            current = Path(directory) / "plan.json"
            current.write_bytes(b"previous")
            with self.assertRaisesRegex(RuntimeError, "BOOT_PLAN_PREDECESSOR_CHANGED"):
                capacity.rotate_boot_plan(b"candidate", expected_previous="0" * 64)
            self.assertEqual(current.read_bytes(), b"previous")
            units.assert_not_called()

    def test_rotation_keeps_old_plan_when_authority_validation_fails(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(restore, "INSTALL", Path(directory)), \
                patch.object(restore, "trusted"), patch.object(restore, "verify_shared"), \
                patch.object(restore, "verify_units", side_effect=RuntimeError("ORDER_AUTHORITY_NOT_CURRENT")):
            current = Path(directory) / "plan.json"
            current.write_bytes(b"previous")
            with self.assertRaisesRegex(RuntimeError, "ORDER_AUTHORITY_NOT_CURRENT"):
                capacity.rotate_boot_plan(json.dumps(self.plan()).encode(),
                                          expected_previous=hashlib.sha256(b"previous").hexdigest())
            self.assertEqual(current.read_bytes(), b"previous")

    def test_rotation_publishes_only_after_live_and_authority_validation(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(restore, "INSTALL", Path(directory)), \
                patch.object(restore, "trusted"), patch.object(restore, "verify_shared"), \
                patch.object(restore, "sysctl", return_value="enabled"), \
                patch.object(restore, "verify_units") as units, \
                patch.object(capacity, "fsync_directory"):
            current = Path(directory) / "plan.json"
            current.write_bytes(b"previous")
            units.return_value = {
                scope: {"ActiveState": "active", "SubState": "running", "MainPID": "10"}
                for scope in restore.TAGS
            }
            raw = json.dumps(self.plan()).encode()
            before = hashlib.sha256(b"previous").hexdigest()
            with patch.object(restore, "tick_at", return_value=200), \
                    patch.object(restore, "process_start_floor", return_value=150):
                capacity.rotate_boot_plan(raw, expected_previous=before)
                capacity.rotate_boot_plan(raw, expected_previous=before)
            self.assertEqual(current.read_bytes(), raw)
            self.assertEqual(units.call_count, 2)
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), ["plan.json"])


if __name__ == "__main__":
    unittest.main()
