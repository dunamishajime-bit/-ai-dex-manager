import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import disdex_aster_capacity_lineage as lineage


class LineageTests(unittest.TestCase):
    def test_rolled_back_attempt_uses_distinct_backup_paths_on_retry(self):
        current = lineage.gate.BUNDLE_SOURCE_SHA
        target = lineage.gate.CAPACITY_V52_SOURCE_SHA
        venue = {"positions": 0, "orders": 0, "observedAt": 1_000}
        proof = {"status": "PASS"}
        with (patch.object(lineage, "verify_shared_predecessors",
                           return_value=({"QUALITY102_CAUSAL_V1": current}, target, target)),
              patch.object(lineage.gate, "_now_ms", return_value=1_001),
              patch.object(lineage.gate, "_migrate_v4_execution_lineage_if_needed", return_value=proof),
              patch.object(lineage.gate, "_migrate_flat_fet_state_if_needed", return_value=proof) as fet,
              patch.object(lineage.gate, "_migrate_idle_execution_lineage", return_value=proof) as idle,
              patch.object(lineage, "migrate_q102", return_value=proof) as q102):
            roots = [Path("/private/attempt-1"), Path("/private/attempt-2")]
            for root in roots:
                lineage.migrate_shared_lineage({}, {}, root, lambda: venue)
        self.assertEqual([c.kwargs["backup_path"] for c in fet.call_args_list],
                         [root / "fet-before.json" for root in roots])
        self.assertEqual([c.kwargs["backup_path"] for c in idle.call_args_list],
                         [root / name for root in roots for name in ("idle-before.json", "idle-residual-before.json")])
        self.assertEqual([c.args[2] for c in q102.call_args_list], [root / "quality102-before.json" for root in roots])

    def test_q102_uses_the_pinned_live_state_migrator_with_exact_shas(self):
        target = lineage.gate.CAPACITY_V52_SOURCE_SHA
        current = lineage.gate.BUNDLE_SOURCE_SHA
        before = {"runtimeCommitSha": current, "mode": "LIVE", "pending": None, "position": None,
                  "initialDaemonReconciliation": {"runtimeCommitSha": current, "completedAt": 123},
                  "cooldownUntil": 456}
        after = {**before, "runtimeCommitSha": target,
                 "initialDaemonReconciliation": {**before["initialDaemonReconciliation"], "runtimeCommitSha": target}}
        raw = lineage.gate.canonical(before)
        backup = Path("/approved-private-snapshot/quality102-before.json")
        result = {"status": "QUALITY102_STATE_MIGRATION_PASS",
                  "fromRuntimeSha": current, "toRuntimeSha": target, "positionPresent": False,
                  "pendingPresent": False, "ordersSent": 0, "positionChangesSent": 0}
        issuer = Mock(return_value=Mock(returncode=0, stdout=lineage.gate.canonical(result)))
        with (patch.object(lineage.gate, "_validate_tsx_runtime_for_release", return_value=Path("/reviewed/tsx")),
              patch.object(lineage, "immutable_bytes", return_value=b"reviewed immutable migrator") as immutable,
              patch.object(lineage, "read_known_file", side_effect=[
                  ({}, raw), ({}, lineage.gate.canonical(after)), ({}, raw),
              ]),
              patch.object(lineage.subprocess, "run", issuer)):
            self.assertEqual(lineage.migrate_q102(current, target, backup), result)
        self.assertEqual(immutable.call_args.kwargs["release_digest"], lineage.Q102_MIGRATOR_SHA)
        arguments = issuer.call_args.args[0]
        self.assertEqual(arguments[-6:], ["--from-sha", current, "--to-sha", target, "--backup-path", str(backup)])

    def test_q102_pending_or_wrong_owner_never_calls_the_migrator(self):
        current = lineage.gate.BUNDLE_SOURCE_SHA
        target = lineage.gate.CAPACITY_V52_SOURCE_SHA
        for row in ({"runtimeCommitSha": current, "pending": {"status": "REVIEW"}, "mode": "LIVE"},
                    {"runtimeCommitSha": "f" * 40, "pending": None, "mode": "LIVE"}):
            with (patch.object(lineage, "read_known_file", return_value=({}, lineage.gate.canonical(row))),
                  patch.object(lineage.subprocess, "run") as run,
                  self.assertRaisesRegex(ValueError, "CAPACITY_Q102_PREDECESSOR_NOT_FLAT")):
                lineage.migrate_q102(current, target, Path("/approved-private-snapshot/quality102-before.json"))
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
