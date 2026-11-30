import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "research" / "stable4_dd30_candidate_reconcile.py"


def load_module():
    spec = importlib.util.spec_from_file_location("stable4_dd30_candidate_reconcile", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class Stable4Dd30CandidateReconcileTest(unittest.TestCase):
    def test_reconcile_deduplicates_stable_candidate_keys_and_keeps_late_rows_non_retroactive(self):
        self.assertTrue(SCRIPT.is_file(), "candidate reconciler is not present")
        module = load_module()
        rows = [
            {"runner": "V4", "symbol": "BTCUSDT", "route": "R21_OLD24", "side": "LONG", "entryTs": 1000, "eventId": "a", "firstObservedTs": 1000},
            {"runner": "V4", "symbol": "BTCUSDT", "route": "R21_OLD24", "side": "LONG", "entryTs": 1000, "eventId": "a", "firstObservedTs": 1010},
            {"runner": "V4", "symbol": "ETHUSDT", "route": "R21_NEW48", "side": "SHORT", "entryTs": 2000, "eventId": "b", "firstObservedTs": 2010},
        ]
        result = module.reconcile_candidate_rows(rows)
        self.assertEqual(result["uniqueCount"], 2)
        self.assertEqual(result["duplicateCount"], 1)
        self.assertEqual(result["lateObservationCount"], 1)
        self.assertTrue(result["rows"][1]["lateObservation"])
        self.assertFalse(result["rows"][1]["retroactiveAdmission"])

    def test_report_preserves_v4_gap_counts_and_replaces_pengu_without_append(self):
        self.assertTrue(SCRIPT.is_file(), "candidate reconciler is not present")
        module = load_module()
        report = module.build_reconciliation_report(
            {
                "priorUniqueCandidates": 1464,
                "recoveredClocks": 81,
                "newObservationCount": 35,
                "recoveredUnique": 18,
                "additionalUnique": 17,
                "previousLateCandidateRecovered": 1,
                "unionUnique": 1481,
                "remainingPriorNativeErrorClocks": ["e1", "e2"],
                "candidateEntries": [],
            },
            previous_pengu_count=76,
            replacement_pengu_count=80,
        )
        self.assertEqual(report["v4"]["unionUniqueCandidates"], 1481)
        self.assertEqual(report["v4"]["newCandidates"], 17)
        self.assertEqual(report["v4"]["lateObservations"], 1)
        self.assertEqual(report["v4"]["nativeErrorsRetained"], 2)
        self.assertEqual(report["pengu"]["candidateCount"], 80)
        self.assertEqual(report["pengu"]["dedupeMode"], "replace")
        self.assertFalse(report["authority"]["venueFillCertified"])


if __name__ == "__main__":
    unittest.main()

