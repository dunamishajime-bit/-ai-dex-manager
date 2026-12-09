from contextlib import contextmanager
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

import disdex_aster_capacity_runner_swap as swap


class RunnerSwapTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.units = Mock(spec=swap.RunnerCohort)
        for name in ("before_is_active", "successor_is_inactive", "stop_before",
                     "both_are_inactive", "start_successor", "successor_is_active", "stop_successor",
                     "restore_before"):
            getattr(self.units, name).side_effect = lambda name=name: self.events.append(name)

        @contextmanager
        def lease():
            self.events.append("lease")
            holder = Mock(spec=("assert_held", "release"))
            holder.release.side_effect = lambda: self.events.append("release")
            yield holder
            self.events.append("lease exit")

        self.open_lease = lease
        self.safety = self.record("signed flat")
        self.rollback_flat = None
        self.snapshot = self.record("snapshot")
        self.prepare = self.record("prepare")
        self.audit = self.record("audit candidate")
        self.commit = self.record("commit", {"status": "CAPACITY_JOINT_AUTHORITY_COMMITTED"})
        self.restore = self.record("restore files")
        self.safe_to_revert = self.record("no exposed candidates", True)

    def record(self, event, result=None):
        def callback(*_):
            self.events.append(event)
            return result
        return Mock(side_effect=callback)

    def execute(self):
        return swap.switch_runner_cohort(
            self.units, self.open_lease, signed_flat=self.safety, capture=self.snapshot,
            prepare=self.prepare, verify_cycles=self.audit, publish=self.commit,
            restore=self.restore, rollback_allowed=self.safe_to_revert, rollback_flat=self.rollback_flat,
        )

    def test_scoped_swap_refuses_to_change_an_unrelated_runner(self):
        before = json.loads(Path(__file__).with_name("stable4-pinned-restart-20261208.json").read_bytes())
        scope = "V52"
        after = {"runners": [{**row, "sha": "b" * 40, "unit": row["unit"].replace(row["sha"], "b" * 40)}
                             if row["scope"] == scope else dict(row) for row in before["runners"]]}
        cohort = swap.RunnerCohort(before, after, scopes=[scope])
        self.assertEqual(set(cohort.before), {scope})
        next(row for row in after["runners"] if row["scope"] != scope)["unrelated"] = True
        with self.assertRaisesRegex(ValueError, "CAPACITY_COHORT_UNRELATED_PEER_CHANGED"):
            swap.RunnerCohort(before, after, scopes=[scope])

    def test_exclusive_stop_start_and_commit(self):
        self.assertEqual(self.execute()["status"], "CAPACITY_JOINT_AUTHORITY_COMMITTED")
        self.assertLess(self.events.index("signed flat"), self.events.index("stop_before"))
        self.assertLess(self.events.index("both_are_inactive"), self.events.index("snapshot"))
        self.assertLess(self.events.index("release"), self.events.index("prepare"))
        self.assertLess(self.events.index("start_successor"), self.events.index("audit candidate"))
        self.assertLess(self.events.index("audit candidate"), self.events.index("commit"))
        self.assertEqual(self.events.count("release"), 2)
        self.restore.assert_not_called()

    def test_failure_during_start_stops_all_candidates_and_restores_prior_state(self):
        self.units.start_successor.side_effect = RuntimeError("start failed")
        with self.assertRaisesRegex(RuntimeError, "start failed"):
            self.execute()
        self.commit.assert_not_called()
        self.assertLess(self.events.index("stop_successor"), self.events.index("restore files"))
        self.assertLess(self.events.index("restore files"), self.events.index("restore_before"))

    def test_peer_failure_during_final_check_restores_after_separate_signed_flatness(self):
        self.safety.side_effect = [None, ValueError("peer stopped")]
        self.rollback_flat = self.record("signed rollback flat")
        with self.assertRaisesRegex(ValueError, "peer stopped"):
            self.execute()
        self.commit.assert_not_called()
        self.assertLess(self.events.index("signed rollback flat"), self.events.index("stop_successor"))
        self.assertEqual(self.events[-3:], ["restore files", "restore_before", "release"])
        self.assertEqual(self.events.count("release"), 2)

    def test_signed_rollback_failure_keeps_new_authority_disabled_without_restore(self):
        self.audit.side_effect = ValueError("peer stopped")
        self.rollback_flat = Mock(side_effect=ValueError("unsafe venue state"))
        with self.assertRaisesRegex(ValueError, "unsafe venue state"):
            self.execute()
        self.commit.assert_not_called()
        self.units.stop_successor.assert_not_called()
        self.restore.assert_not_called()
        self.assertEqual(self.events.count("release"), 1)

    def test_nonflat_signed_rollback_keeps_candidate_held_but_releases_coordinator(self):
        self.audit.side_effect = ValueError("peer stopped")
        self.rollback_flat = Mock(side_effect=swap.gate.FlatAccountRequired("SCOPED_ORDER_ENABLE_REQUIRES_FLAT_ACCOUNT"))
        with self.assertRaisesRegex(ValueError, "SCOPED_ORDER_ENABLE_REQUIRES_FLAT_ACCOUNT"):
            self.execute()
        self.commit.assert_not_called()
        self.units.stop_successor.assert_not_called()
        self.restore.assert_not_called()
        self.units.restore_before.assert_not_called()
        self.assertEqual(self.events.count("release"), 2)

    def test_successor_boot_pointer_changed_keeps_candidate_exit_wiring(self):
        self.commit.side_effect = lambda _lease: {"status": "CAPACITY_JOINT_AUTHORITY_AUDIT_REQUIRED"}
        result = self.execute()
        self.assertEqual(result["status"], "CAPACITY_JOINT_AUTHORITY_AUDIT_REQUIRED")
        self.assertEqual(self.events.count("release"), 1)
        self.units.stop_successor.assert_not_called()
        self.restore.assert_not_called()

    def test_signed_get_error_before_stop_leaves_all_services_intact(self):
        self.safety.side_effect = ValueError("signed GET rejected")
        with self.assertRaisesRegex(ValueError, "signed GET rejected"):
            self.execute()
        self.units.stop_before.assert_not_called()
        self.units.start_successor.assert_not_called()
        self.assertEqual(self.events.count("release"), 1)

    def test_visible_authority_prevents_roll_back_to_predecessor(self):
        self.commit.side_effect = ValueError("commit outcome unknown")
        self.safe_to_revert.side_effect = [True, True, False]
        with self.assertRaisesRegex(ValueError, "CAPACITY_COHORT_ROLLBACK_REQUIRES_RECONCILIATION"):
            self.execute()
        self.units.stop_successor.assert_not_called()
        self.restore.assert_not_called()
        self.assertEqual(self.events.count("release"), 1)


if __name__ == "__main__":
    unittest.main()
