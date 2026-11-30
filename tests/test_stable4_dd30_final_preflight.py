import unittest
from pathlib import Path

from scripts.research.stable4_dd30_final_preflight import run


class Stable4Dd30FinalPreflightTest(unittest.TestCase):
    def test_candidate_is_explicitly_blocked_and_monitor_only(self):
        result = run(Path(__file__).resolve().parents[1])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["ordersEnabled"])
        self.assertFalse(result["orderAuthority"])
        self.assertFalse(result["formalWorkflowExecuted"])
        self.assertIn("Q102_STRICT_DEADLINE_EXIT_UNRESOLVED", result["blockers"])


if __name__ == "__main__":
    unittest.main()


