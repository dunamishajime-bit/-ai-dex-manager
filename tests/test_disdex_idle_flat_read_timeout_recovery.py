import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_idle_flat_read_timeout_recovery as repair


class IdleFlatReadRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.state = {
            "schema": "disdex-idle-priority-state/v2", "runtimeSha": repair.RUNTIME,
            "positions": [], "pending": None, "manualReview": repair.REVIEW,
            "updatedAt": 12345, "lastAcceptedBySymbol": {"TESTUSDT": 100},
            "lastDecision": {"status": "example"}, "failures": [{"message": "original"}],
        }

    def test_clears_only_the_observed_read_timeout(self):
        self.assertEqual(repair.recoverable_state(self.state), {**self.state, "manualReview": None})
        self.assertEqual(self.state["manualReview"], repair.REVIEW)

    def test_unresolved_execution_or_any_owned_exposure_blocks_recovery(self):
        for change in ({"positions": [{}]}, {"pending": {}}, {"runtimeSha": "x" * 40},
                       {"manualReview": "IDLE_EXIT_UNKNOWN"}, {"manualReview": None}):
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, "IDLE_EXACT_FLAT_READ_TIMEOUT_REQUIRED"):
                    repair.recoverable_state({**self.state, **change})
