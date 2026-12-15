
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



    def test_account_lease_is_released_on_commit_and_verified_rollback(self):
        for failure in (None, ValueError("rollback completed"), repair.AccountingRollbackUnsettled("rollback pending")):
            with patch.object(repair, "account_lease") as open_lease:
                lease = open_lease.return_value.__enter__.return_value
                if failure is None:
                    with repair.settled_account_lease("123"):
                        pass
                else:
                    with self.assertRaises(type(failure)):
                        with repair.settled_account_lease("123"):
                            raise failure
                self.assertEqual(lease.release.call_count, 0 if isinstance(failure, repair.AccountingRollbackUnsettled) else 1)

    def test_only_the_expired_unreserved_committed_lease_can_be_archived(self):
        lease = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                 "ownerId": "STABLE4_ASTER_CAPACITY:" + repair.ORPHAN_PLAN["repairRunId"],
                 "reservations": [], "expiresAt": 100}
        repair.validate_expired_trade_window_lease(lease, 101)
        for wrong in ({"expiresAt": 102}, {"reservations": [{"status": "RESERVED"}]},
                      {"ownerId": "STABLE4_ASTER_CAPACITY:4321"}, {"accountScope": "OTHER"}):
            with self.assertRaisesRegex(RuntimeError, "DD_WINDOW_ORPHAN_LEASE_INELIGIBLE"):
                repair.validate_expired_trade_window_lease({**lease, **wrong}, 101)


if __name__ == "__main__":
    unittest.main()
