import unittest

from scripts.research.stable4_dd30_v52_data_gate import evaluate


class Stable4V52DataGateTest(unittest.TestCase):
    def test_pinned_reference_inventory_stays_blocked(self):
        result = evaluate({"verifiedRows": 22, "unavailableRows": 87578, "nativeL2Certified": False, "referenceModel": "YAHOO_REFERENCE_ONLY"})
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["verifiedRows"], 22)
        self.assertEqual(result["unavailableRows"], 87578)
        self.assertIn("V52_NATIVE_HISTORY_INCOMPLETE", result["blockers"])
        self.assertIn("V52_YAHOO_REFERENCE_ONLY", result["blockers"])
        self.assertFalse(result["orderAuthority"])


if __name__ == "__main__":
    unittest.main()


