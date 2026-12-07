from pathlib import Path
import shlex
import sys
import unittest
from unittest.mock import ANY, MagicMock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_companion_monitor as monitor


class V4MonitorTest(unittest.TestCase):
    old = "a" * 40
    target = "b" * 40

    def test_repin_preserves_other_runner_authority_and_release_lineages(self):
        pins = {"runners": {monitor.RUNNER: {
            "sha": self.old,
            "serviceUnit": monitor.unit(self.old),
            "releaseRoot": str(monitor.cutover.BASE / self.old),
            "monitorOnly": False,
        }, "HYPE_TREND_LONG": {"sha": "c" * 40, "monitorOnly": True}}}
        plan = {"ordersEnabled": False, "sourceSha": "d" * 40,
                "runners": {monitor.RUNNER: self.old, "HYPE_TREND_LONG": "c" * 40}}
        next_pins, next_plan = monitor.repin(pins, plan, self.old, self.target)
        self.assertEqual(next_pins["runners"]["HYPE_TREND_LONG"], pins["runners"]["HYPE_TREND_LONG"])
        self.assertEqual(next_plan["sourceSha"], plan["sourceSha"])
        self.assertEqual(next_plan["runners"]["HYPE_TREND_LONG"], "c" * 40)
        self.assertEqual(plan["runners"][monitor.RUNNER], self.old)
        self.assertEqual(next_plan["runners"][monitor.RUNNER], self.target)
        self.assertIs(next_pins["runners"][monitor.RUNNER]["monitorOnly"], True)
        with self.assertRaisesRegex(ValueError, "V4_MONITOR_CURRENT_LINEAGE_MISMATCH"):
            monitor.repin(pins, plan, self.target, self.old)
        with self.assertRaisesRegex(ValueError, "V4_MONITOR_CURRENT_LINEAGE_MISMATCH"):
            monitor.repin(pins, {**plan, "ordersEnabled": True}, self.old, self.target)

    def test_tick_requires_exact_process_and_a_new_completed_cycle(self):
        tick = {"runtimeSha": self.target, "serviceUnit": monitor.unit(self.target),
                "tickStartedAt": 1000, "tickCompletedAt": 1500, "newOrdersAllowed": False}
        self.assertIsNone(monitor.completed_tick(tick, self.target, 1001, 0, 3000))
        self.assertIsNone(monitor.completed_tick(tick, self.target, 1000, 1500, 3000))
        self.assertIsNone(monitor.completed_tick(tick, self.old, 1000, 0, 3000))
        self.assertIsNone(monitor.completed_tick(tick, self.target, 1000, 0, 1499))
        self.assertEqual(monitor.completed_tick(tick, self.target, 1000, 0, 3000), 1500)
        with self.assertRaisesRegex(ValueError, "V4_MONITOR_TICK_AUTHORITY_MISMATCH"):
            monitor.completed_tick({**tick, "newOrdersAllowed": True}, self.target, 1000, 0, 3000)

    def test_candidate_never_starts_if_exclusive_mask_cannot_be_installed(self):
        old_unit = monitor.unit(self.old)

        class Denied:
            name = old_unit

            def symlink_to(self, *_):
                raise FileExistsError()

        with patch.object(monitor.cutover, "run") as command:
            with self.assertRaises(FileExistsError):
                monitor.mask_old(Denied(), old_unit)
            command.assert_not_called()

    def test_effective_launch_must_match_reviewed_no_order_entrypoint(self):
        dropin = monitor.cutover.dropin_text(monitor.RUNNER, self.target, monitor.unit(self.target))
        launch = next(line.removeprefix("ExecStart=") for line in dropin.splitlines()
                      if line.startswith("ExecStart=/usr/bin/env"))
        effective = "{ path=/usr/bin/env ; argv[]=" + " ".join(shlex.split(launch)) + " ; ignore_errors=no ; }"
        monitor.validate_launch(effective, dropin)
        for invalid in (effective.replace("--monitor-only ", ""), effective + effective,
                        effective.replace("V12_V4_ORDERS_ENABLED=false", "V12_V4_ORDERS_ENABLED=true")):
            with self.assertRaisesRegex(ValueError, "V4_MONITOR_EFFECTIVE_LAUNCH_MISMATCH"):
                monitor.validate_launch(invalid, dropin)

    def test_failed_prestart_stops_only_candidate_units_and_preserves_pins(self):
        root = MagicMock()
        mask = root.__truediv__.return_value
        mask.name = monitor.unit(self.old)
        mask.is_symlink.return_value = True
        cutover = monitor.cutover
        snapshot = {cutover.PINS: (True, b"other-pins", (0, 0, 0o644))}
        with (patch.object(monitor, "SYSTEMD_ROOT", root),
              patch.object(cutover, "write_atomic") as write,
              patch.object(cutover, "run") as run,
              patch.object(cutover, "unit_property", return_value="loaded"),
              patch.object(cutover, "stop_unit") as stop,
              patch.object(cutover, "restore_paths") as restore,
              patch.object(monitor, "quiescent") as check_stopped,
              patch.object(monitor.os, "readlink", return_value="/dev/null")):
            with self.assertRaisesRegex(ValueError, "V4_MONITOR_OLD_MASK_NOT_EFFECTIVE"):
                monitor.switch_monitor(self.target, self.old, "hold", "margin", "stamp",
                                       "inventory", {}, {}, snapshot)
        mask.symlink_to.assert_called_once_with("/dev/null")
        mask.unlink.assert_called_once_with()
        write.assert_called_once_with(cutover.dropin_path(monitor.unit(self.target)), ANY, (0, 0, 0o644))
        self.assertEqual(stop.call_args_list, [call(monitor.unit(self.target)),
                         call(f"disdex-v4-rate-budget-broker@{self.target}.service")])
        self.assertEqual(run.call_args_list, [call(monitor.SYSTEMD, "daemon-reload", timeout=30)] * 2)
        restore.assert_called_once_with(snapshot)
        check_stopped.assert_called_once_with(monitor.unit(self.old))
