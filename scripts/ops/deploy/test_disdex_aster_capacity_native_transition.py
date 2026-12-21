import unittest
import stat
from types import SimpleNamespace
from unittest.mock import patch

import disdex_aster_capacity_native_transition as native


class NativeTransitionTests(unittest.TestCase):
    def test_public_evidence_accepts_only_root_owned_deploy_readonly_directory(self):
        path = native.EVIDENCE
        for uid, gid, mode, symlink, resolved, valid in (
            (0, 1000, 0o750, False, path, True),
            (1000, 1000, 0o750, False, path, False),
            (0, 1001, 0o750, False, path, False),
            (0, 1000, 0o770, False, path, False),
            (0, 1000, 0o777, False, path, False),
            (0, 1000, 0o750, True, path, False),
            (0, 1000, 0o750, False, path / 'redirect', False),
        ):
            with self.subTest(uid=uid, gid=gid, mode=mode, symlink=symlink, resolved=resolved):
                meta = SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=stat.S_IFDIR | mode)
                with (patch.object(native.Path, 'lstat', return_value=meta),
                      patch.object(native.Path, 'is_symlink', return_value=symlink),
                      patch.object(native.Path, 'resolve', return_value=resolved)):
                    if valid:
                        native.verify_v4_destination_parent(path)
                    else:
                        with self.assertRaisesRegex(ValueError, 'CAPACITY_V4_EVIDENCE_DIRECTORY_UNTRUSTED'):
                            native.verify_v4_destination_parent(path)

    def test_other_parents_keep_the_existing_root_group_requirement(self):
        other = native.Path('/etc/disdex/v12-v4-time-stop-approvals')
        with patch.object(native.gate, 'trusted_dir') as trusted:
            native.verify_v4_destination_parent(other)
        trusted.assert_called_once_with(other)

    def test_preflight_checks_every_public_destination_without_publishing(self):
        with (patch.object(native, 'verify_v4_destination_parent') as verify,
              patch.object(native, 'restore_one') as write):
            native.verify_v4_destination_parents()
        self.assertEqual({c.args[0] for c in verify.call_args_list},
                         {p.parent for p in native.v4_public_paths(native.V4).values()})
        write.assert_not_called()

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

    def test_guard_successor_preserves_research_and_rejects_pending_entry(self):
        from disdex_hype_guard_prepared_cutover import PREVIOUS, SOURCE

        journal = {"schema": "disdex-h48-native-execution-journal/v1", "sourceSha": PREVIOUS,
                   "revision": 43, "mode": "FLAT", "pending": None, "position": None, "reviewReason": None,
                   "research": {"sourceSha": PREVIOUS, "lastEvaluatedEntryTs": 1797595200000,
                                "nextBaseEligibleTs": 1797616800000}}
        result = native.rebind_hype_journal(journal, PREVIOUS, SOURCE)
        self.assertEqual(result, {**journal, "sourceSha": SOURCE,
                                 "research": {**journal["research"], "sourceSha": SOURCE}})
        self.assertEqual(journal["research"]["sourceSha"], PREVIOUS)
        with self.assertRaisesRegex(ValueError, "CAPACITY_HYPE_JOURNAL_NOT_FLAT"):
            native.rebind_hype_journal({**journal, "pending": {"clientOrderId": "fixture"}}, PREVIOUS, SOURCE)

    def test_market_read_successor_preserves_flat_research_and_rejects_open_state(self):
        previous = "83a59606dbd20a216017b8eb10e2c7ecae40bfa0"
        source = "6bce028ec5c3b2becb1f969cca8efacc316377bd"
        journal = {"schema": "disdex-h48-native-execution-journal/v1", "sourceSha": previous,
                   "revision": 42, "mode": "FLAT", "pending": None, "position": None, "reviewReason": None,
                   "research": {"sourceSha": previous, "lastEvaluatedEntryTs": 1797595200000,
                                "nextBaseEligibleTs": 1797616800000}}
        result = native.rebind_hype_journal(journal, previous, source)
        self.assertEqual(result, {**journal, "sourceSha": source,
                                  "research": {**journal["research"], "sourceSha": source}})
        with self.assertRaisesRegex(ValueError, "CAPACITY_HYPE_JOURNAL_NOT_FLAT"):
            native.rebind_hype_journal({**journal, "mode": "OPEN", "position": {"qty": 1}}, previous, source)
        with self.assertRaisesRegex(ValueError, "CAPACITY_HYPE_LINEAGE_NOT_APPROVED"):
            native.rebind_hype_journal(journal, previous, "a" * 40)

    def test_v4_transfer_requires_the_fresh_exact_authority_set(self):
        expected = native.v4_public_paths(native.V4)
        self.assertEqual(len(expected), 9)
        self.assertEqual(expected["certificate"].as_posix(), "/etc/disdex/v12-v4-production-certification.json")
        self.assertIn(native.V4, expected["time37"].as_posix())
        self.assertIn(native.V4, expected["refreshLease"].as_posix())


if __name__ == "__main__":
    unittest.main()
