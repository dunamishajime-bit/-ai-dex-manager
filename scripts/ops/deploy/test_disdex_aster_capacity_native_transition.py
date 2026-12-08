import unittest

import disdex_aster_capacity_native_transition as native


class NativeTransitionTests(unittest.TestCase):
    def test_h48_flat_migration_keeps_the_research_clock(self):
        before = {
            "schema": "disdex-h48-native-execution-journal/v1", "sourceSha": native.OLD_HYPE,
            "revision": 42, "mode": "FLAT", "pending": None, "position": None, "reviewReason": None,
            "research": {"schema": "disdex-h48-r4-wsig-research-sequence/v1", "sourceSha": native.OLD_HYPE,
                         "lastEvaluatedEntryTs": 1796709600000, "nextBaseEligibleTs": 1796709600000},
        }
        after = native.rebind_hype_journal(before, native.OLD_HYPE, native.HYPE)
        self.assertEqual(after["research"]["lastEvaluatedEntryTs"], before["research"]["lastEvaluatedEntryTs"])
        self.assertEqual(after["revision"], 42)
        self.assertEqual(after["research"]["sourceSha"], native.HYPE)
        self.assertEqual(before["sourceSha"], native.OLD_HYPE)
        before["position"] = {"qty": 1}
        with self.assertRaisesRegex(ValueError, "CAPACITY_HYPE_JOURNAL_NOT_FLAT"):
            native.rebind_hype_journal(before, native.OLD_HYPE, native.HYPE)

    def test_v4_transfer_requires_the_fresh_exact_authority_set(self):
        expected = native.v4_public_paths(native.V4)
        self.assertEqual(len(expected), 9)
        self.assertEqual(expected["certificate"].as_posix(), "/etc/disdex/v12-v4-production-certification.json")
        self.assertIn(native.V4, expected["time37"].as_posix())
        self.assertIn(native.V4, expected["refreshLease"].as_posix())


if __name__ == "__main__":
    unittest.main()
