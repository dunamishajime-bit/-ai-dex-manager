import unittest
from unittest.mock import patch
from scripts.ops.deploy import disdex_stable4_live_dd_prepare as dd


class CarryWriterTest(unittest.TestCase):
    def test_new_runtime_binds_existing_accounting_without_restarting_writer(self):
        writer = "a" * 40
        target = "b" * 40
        goal_id = "8b007d5a-f46c-4752-9f71-70d3967712c0"
        working_directory = str(dd.BASE / writer)
        with patch.object(dd, "run", return_value=working_directory + "\n") as systemctl, \
             patch.object(dd, "observe_writer", return_value=(0, [100, 200, 300])) as observe, \
             patch.object(dd, "bind_live_dd_source", return_value={"resetsAccounting": False}) as bind:
            out = dd.preserve_running_writer(dd.writer_unit(writer).encode(), target, goal_id, 123)
        systemctl.assert_called_once_with("/usr/bin/systemctl", "show", dd.UNIT,
                                        "--property=WorkingDirectory", "--value")
        observe.assert_called_once_with(writer, 123)
        self.assertEqual({x.args[1] for x in bind.call_args_list}, dd.DD_RUNNERS)
        self.assertTrue(all(x.args[0] == target and x.args[2] == goal_id for x in bind.call_args_list))
        self.assertEqual(out["writerSourceSha"], writer)
        self.assertEqual(out["processingTimes"], [100, 200, 300])
        self.assertFalse(out["ordersEnabled"])

    def test_unreviewed_writer_unit_cannot_supply_bindings(self):
        writer = "a" * 40
        with patch.object(dd, "run", return_value=str(dd.BASE / writer) + "\n"), \
             patch.object(dd, "bind_live_dd_source") as bind:
            with self.assertRaisesRegex(RuntimeError, "DD_WRITER_RELEASE_MIGRATION_REQUIRED"):
                dd.preserve_running_writer(b"unreviewed unit", "b" * 40, "goal", 123)
        bind.assert_not_called()
