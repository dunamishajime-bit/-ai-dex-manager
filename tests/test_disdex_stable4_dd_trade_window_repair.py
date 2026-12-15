
from pathlib import Path, PurePosixPath
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

import disdex_stable4_dd_trade_window_repair as repair


class TradeWindowRepairTest(unittest.TestCase):
    def test_pinned_unit_only_changes_runtime_path_and_pin(self):
        with patch.object(repair, "BASE", PurePosixPath("/home/deploy/disdex-trading/releases")):
            old = repair.pinned_unit(repair.PLAN["priorWriterRuntimeSha"])
            new = repair.pinned_unit(repair.PLAN["writerRuntimeSha"])
        self.assertEqual(repair.digest(old), repair.PLAN["priorUnitSha256"])
        self.assertEqual(old.replace(repair.PLAN["priorWriterRuntimeSha"].encode(),
                                     repair.PLAN["writerRuntimeSha"].encode()), new)
        self.assertIn(b"/run/disdex-stable4-live-dd/writer.lock", new)

    def test_different_plan_is_rejected_before_reading_or_changing_services(self):
        with patch.object(repair, "checked_release") as checked:
            with self.assertRaisesRegex(RuntimeError, "DD_WINDOW_EXACT_PLAN_REQUIRED"):
                repair.repair_trade_windows(
                    {**repair.PLAN, "changesOrderAuthority": True},
                    None, "1234", "approval", preview=False, reauthorize=None,
                )
            checked.assert_not_called()

    def test_existing_runner_maximum_drawdown_and_baseline_are_preserved(self):
        state = {"releaseSha": repair.PLAN["accountingSourceSha"], "updatedAt": 1000,
                 "runners": {"V4": {"maximumDd": 0.31}, "Q102": {"maximumDd": 0.1}}}
        recovered = {**state, "updatedAt": 2000,
                     "runners": {"V4": {"maximumDd": 0.31}, "Q102": {"maximumDd": 0.15}}}
        repair.validate_continuity(state, recovered)
        for broken in ({**recovered, "releaseSha": "a" * 40}, {**recovered, "updatedAt": 1000},
                       {**recovered, "runners": {"V4": {"maximumDd": 0.0}, "Q102": {"maximumDd": 0.15}}}):
            with self.assertRaisesRegex(RuntimeError, "DD_WINDOW_CUMULATIVE_HISTORY_CHANGED"):
                repair.validate_continuity(state, broken)


if __name__ == "__main__":
    unittest.main()
