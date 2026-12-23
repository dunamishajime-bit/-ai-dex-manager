import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import mock_open, patch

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

    def test_recover_v4_inspects_the_proved_held_idle_peer_without_changing_the_boot_plan(self):
        plan = self.plan()
        scope = "IDLE_PRIORITY_SHORT"
        old = next(row for row in plan["runners"] if row["scope"] == scope)
        sha = "8496943e5a50c091c98b01f41e61b2517ecb8fd0"
        unit = f"disdex-idle-priority-short@{sha}.service"
        staged = {**old, "sha": sha, "unit": unit, "pin": [sha, unit]}
        proof = {"schema": "disdex-v4-recovery-staged-idle/v1", "installedBootSha256": "same",
                 "predecessorUnit": old["unit"], "stagedRunner": staged}
        idle = {"OrderPermitCurrent": True, "ActiveState": "active", "SubState": "running", "MainPID": "123"}
        def tick(row, pid, floor, *, capture):
            capture[scope] = {"newOrdersAllowed": False}
            return 5

        with (patch.object(restore, "trusted"), patch.object(restore, "digest", return_value="same"),
              patch.object(restore, "read_obj", return_value=proof),
              patch.object(restore.Path, "exists", return_value=False),
              patch.object(restore.Path, "is_symlink", new=lambda p: p.name == old["unit"]),
              patch.object(restore.os, "readlink", return_value="/dev/null"),
              patch.object(restore, "run_state", return_value={"ActiveState": "inactive", "MainPID": "0"}),
              patch.object(restore, "inspect_units", return_value={scope: idle}),
              patch.object(restore, "tick_at", side_effect=tick)):
            running = restore.staged_idle_view(plan, Path("boot"), Path("staged"))
            self.assertIn(staged, running["runners"])
            self.assertIn(old, plan["runners"])
            idle["OrderPermitCurrent"] = False
            with self.assertRaisesRegex(RuntimeError, "V4_RESTORE_IDLE_STAGE_NOT_HELD"):
                restore.staged_idle_view(plan, Path("boot"), Path("staged"))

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

    def test_v4_recovery_requires_the_exact_installed_plan_before_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installed = root / "plan.json"
            installed.write_text(json.dumps(self.plan()))
            (root / "deployment-execution.lock").touch()
            with (patch.object(restore, "OPS", root), patch.object(restore, "INSTALL", root),
                  patch.object(restore, "trusted"), patch.object(restore.os, "geteuid", return_value=0),
                  patch.object(restore, "restore_existing_v4") as start,
                  patch.object(sys, "argv", ["restore", "--mode", "recover-v4", "--plan", str(installed),
                                              "--expected-boot-sha", "0" * 64])):
                with self.assertRaisesRegex(RuntimeError, "V4_RESTORE_EXPECTED_BOOT_DIGEST_MISMATCH"):
                    restore.main()
                start.assert_not_called()
                start.return_value = {"phase": "V4_EXISTING_AUTHORITY_RESTORE_PASS"}
                sys.argv[-1] = restore.digest(installed)
                with patch("builtins.print"):
                    restore.main()
                start.assert_called_once_with(self.plan(), installed)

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


class BootFreshnessRegressionTests(unittest.TestCase):
    def test_controller_only_repair_keeps_running_units_and_never_checks_flats(self):
        plan_sha = "a" * 64
        path = restore.INSTALL / "plan.json"
        controller = restore.INSTALL / "restore.py"
        plan = {"runners": [{"scope": scope} for scope in restore.TAGS]}
        active = {scope: {"ActiveState": "active", "SubState": "running", "MainPID": str(i)}
                  for i, scope in enumerate(restore.TAGS, 1)}
        before = ({"uid": 0, "gid": 0, "mode": 0o444}, b"old")
        argv = ["restore.py", "--mode", "repair-current-boot", "--plan", str(path),
                "--expected-boot-sha", plan_sha]
        with patch.object(sys, "argv", argv), patch.object(restore.os, "geteuid", return_value=0, create=True), \
                patch.object(Path, "open", mock_open()), patch.object(restore.fcntl, "flock"), \
                patch.object(restore, "trusted"), patch.object(restore, "digest", return_value=plan_sha) as digest, \
                patch.object(restore, "load_plan", return_value=plan), \
                patch("disdex_aster_capacity_recovery_files.read_known_file", return_value=before), \
                patch.object(restore, "boot_freshness_candidate", return_value=b"new"), \
                patch.object(restore, "verify_units", return_value=active), \
                patch.object(restore, "verify_shared") as shared, \
                patch.object(restore, "_safe_flat_get") as signed, \
                patch.object(restore, "sysctl", return_value="enabled") as systemd, \
                patch.object(restore, "apply_boot_freshness") as apply, patch("builtins.print"):
            restore.main()
            shared.assert_called_once_with(plan)
            apply.assert_called_once_with(path, plan_sha, controller, before, b"new")
            signed.assert_not_called()
            systemd.assert_called_once_with("is-enabled", restore.BOOT_UNIT)
            digest.return_value = "b" * 64
            apply.reset_mock()
            with self.assertRaisesRegex(RuntimeError, "CURRENT_RESTORE_BOOT_DIGEST_MISMATCH"):
                restore.main()
            apply.assert_not_called()

    def test_boot_waits_for_shared_risk_value_error_then_checks_signed_flatness(self):
        plan = {"runners": [{"scope": "V12_V4", "sha": "a" * 40}]}
        with patch.object(restore, "verify_units", return_value={"V12_V4": {}}), \
                patch.object(restore, "verify_shared", side_effect=[ValueError("SHARED_RISK_STALE"), None]) as shared, \
                patch.object(restore, "_safe_flat_get", return_value={"positions": 0, "orders": 0}) as signed, \
                patch.object(restore.time, "monotonic", return_value=1), patch.object(restore.time, "sleep") as wait:
            self.assertEqual(restore.check_recovery_state(plan, boot_deadline=150)[1], {"positions": 0, "orders": 0})
            self.assertEqual(shared.call_count, 2)
            wait.assert_called_once_with(5)
            signed.assert_called_once()

    def test_boot_does_not_retry_on_invalid_hold_or_after_deadline(self):
        for error, deadline, elapsed in ((ValueError("GLOBAL_HOLD_MISMATCH"), 150, 1),
                                         (ValueError("SHARED_RISK_STALE"), 150, 150),
                                         (ValueError("SHARED_RISK_STALE"), None, 1)):
            with self.subTest(error=error, deadline=deadline), \
                    patch.object(restore, "verify_units", return_value={}), \
                    patch.object(restore, "verify_shared", side_effect=error), \
                    patch.object(restore.time, "monotonic", return_value=elapsed), \
                    patch.object(restore.time, "sleep") as wait, patch.object(restore, "_safe_flat_get") as signed:
                with self.assertRaisesRegex(ValueError, str(error)):
                    restore.check_recovery_state({}, boot_deadline=deadline)
                wait.assert_not_called()
                signed.assert_not_called()

    def test_installed_boot_repair_changes_only_the_reviewed_exception_handler(self):
        old = b'            except RuntimeError as exc:\n                if args.mode != "boot":\n'
        new = old.replace(b"RuntimeError", b"(RuntimeError, ValueError)")
        with patch.object(restore, "BOOT_FRESHNESS_PREDECESSOR", hashlib.sha256(old).hexdigest()), \
                patch.object(restore, "BOOT_FRESHNESS_SUCCESSOR", hashlib.sha256(new).hexdigest()):
            self.assertEqual(restore.boot_freshness_candidate(old), new)
            self.assertEqual(restore.boot_freshness_candidate(new), new)
            with self.assertRaisesRegex(RuntimeError, "BOOT_CONTROLLER_CHANGED"):
                restore.boot_freshness_candidate(old + b"changed")


@unittest.skipUnless(os.environ.get("DISDEX_BOOT_CONTROLLER_PREDECESSOR"), "requires pinned boot artifact")
class InstalledBootControllerTests(unittest.TestCase):
    def test_pinned_boot_waits_only_for_transient_readiness_before_start(self):
        old = Path(os.environ["DISDEX_BOOT_CONTROLLER_PREDECESSOR"]).read_bytes()
        patched = restore.boot_freshness_candidate(old)
        cases = (
            ("legacy failure", old, 3, "SHARED_RISK_STALE", "SHARED_RISK_STALE", 0),
            ("fresh after boot", patched, 3, "SHARED_RISK_STALE", None, 5),
            ("fresh near the limit", patched, 145, "SHARED_RISK_STALE", None, 145),
            ("never fresh", patched, 151, "SHARED_RISK_STALE", "SHARED_RISK_STALE", 150),
            ("hold mismatch", patched, 3, "GLOBAL_HOLD_MISMATCH", "GLOBAL_HOLD_MISMATCH", 0),
        )
        for label, source, ready_at, reason, failure, expected_time in cases:
            with self.subTest(label=label):
                controller = ModuleType("installed_boot_controller")
                exec(compile(source, "restore.py", "exec"), vars(controller))
                clock = SimpleNamespace(elapsed=0)
                steps = []
                rows = [{"scope": scope, "sha": "a" * 40, "unit": f"{tag}.service"}
                        for scope, tag in controller.TAGS.items()]
                plan = {"holdSha256": "b" * 64, "runners": rows}
                states = {r["scope"]: {"ActiveState": "inactive"} for r in rows}

                def verify_shared(_):
                    if clock.elapsed < ready_at:
                        raise ValueError(reason)

                def advance(seconds):
                    clock.elapsed += seconds

                def read_signed_flat(_):
                    steps.append(("signed-flat", clock.elapsed))
                    return {"positions": 0, "orders": 0}

                def start_units(*_):
                    steps.append(("start", clock.elapsed))

                controller.time = SimpleNamespace(monotonic=lambda: clock.elapsed, sleep=advance)
                controller.os = SimpleNamespace(geteuid=lambda: 0)
                argv = ["restore.py", "--mode", "boot", "--plan", "plan.json"]
                with patch.object(sys, "argv", argv), patch.object(Path, "open", mock_open()), \
                        patch.object(controller.fcntl, "flock"), patch.object(controller, "trusted"), \
                        patch.object(controller, "load_plan", return_value=plan), \
                        patch.object(controller, "verify_units", return_value=states), \
                        patch.object(controller, "verify_shared", side_effect=verify_shared), \
                        patch.object(controller, "_safe_flat_get", side_effect=read_signed_flat) as signed, \
                        patch.object(controller, "sysctl", side_effect=start_units) as systemd, \
                        patch.object(controller, "now", return_value=1), \
                        patch.object(controller, "process_start_floor", return_value=1), \
                        patch.object(controller, "verify_cycles", return_value={}) as cycles, patch("builtins.print"):
                    if failure:
                        with self.assertRaisesRegex(ValueError, failure):
                            controller.main()
                        signed.assert_not_called()
                        systemd.assert_not_called()
                        cycles.assert_not_called()
                    else:
                        controller.main()
                        signed.assert_called_once_with(controller.RELEASES / ("a" * 40))
                        systemd.assert_called_once_with("start", "--no-block", *(r["unit"] for r in rows))
                        cycles.assert_called_once_with(plan, dict.fromkeys(states, 1))
                self.assertEqual(steps, [] if failure else [("signed-flat", expected_time), ("start", expected_time)])
                self.assertEqual(clock.elapsed, expected_time)


if __name__ == "__main__":
    unittest.main()
