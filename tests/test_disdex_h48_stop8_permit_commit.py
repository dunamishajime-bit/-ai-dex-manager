import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.ops.deploy import disdex_h48_stop8_permit_commit as commit


SHA = "a" * 40
PLAN = "b" * 64
HOLD = "c" * 64
GOAL = "11111111-2222-3333-4444-555555555555"


class H48PermitCommitTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        stubs = {
            "check_readiness": HOLD,
            "verify_native_process": (321, 0),
            "check_flat_journal": None,
            "wait_cycles": [10, 20, 30],
            "require_no_permit": None,
        }
        for name, value in stubs.items():
            mock = self.enterContext(patch.object(commit, name, return_value=value))
            self.calls.append((name, mock))
        self.by_name = dict(self.calls)
        self.publish = self.enterContext(patch.object(commit, "publish", return_value={"permitSha256": "d" * 64}))

    def test_commit_waits_for_cycles_and_rechecks_readiness_and_process(self):
        result = commit.commit(SHA, PLAN, {}, GOAL, "42", b"token")
        self.assertEqual(result["completedCycleTimestamps"], [10, 20, 30])
        self.assertEqual(result["killSwitchSha256"], HOLD)
        self.assertEqual(self.by_name["verify_native_process"].call_count, 2)
        self.assertEqual(self.by_name["check_readiness"].call_count, 2)
        self.assertEqual(self.by_name["check_flat_journal"].call_count, 2)
        self.publish.assert_called_once_with(SHA, PLAN, GOAL, "42", HOLD, b"token")

    def test_process_restart_blocks_commit(self):
        self.by_name["verify_native_process"].side_effect = [(321, 0), (322, 1)]
        with self.assertRaisesRegex(ValueError, "H48_NATIVE_PROCESS_RESTARTED"):
            commit.commit(SHA, PLAN, {}, GOAL, "42", b"token")
        self.publish.assert_not_called()

    def test_invalid_venue_or_stop_attestation_blocks_publish(self):
        self.by_name["check_readiness"].side_effect = [HOLD, ValueError("SIGNED_ACCOUNT_CHANGED")]
        with self.assertRaisesRegex(ValueError, "SIGNED_ACCOUNT_CHANGED"):
            commit.commit(SHA, PLAN, {}, GOAL, "42", b"token")
        self.publish.assert_not_called()

    def test_existing_permit_cannot_be_replaced(self):
        self.by_name["require_no_permit"].side_effect = ValueError("H48_PERMIT_ALREADY_PRESENT")
        with self.assertRaisesRegex(ValueError, "H48_PERMIT_ALREADY_PRESENT"):
            commit.commit(SHA, PLAN, {}, GOAL, "42", b"token")
        self.publish.assert_not_called()

    def test_private_preparation_does_not_publish_or_start_a_runner(self):
        with patch.object(commit, "inspect_capacity_stage", return_value=HOLD) as inspect, \
             patch.object(commit, "prepare", return_value=(b"sealed", "d" * 64, 1234)), \
             patch.object(commit, "current_hold_digest", return_value=HOLD), \
             patch.object(commit, "store_private_capacity_packet") as store, \
             patch.object(commit.gate, "systemctl") as systemctl:
            receipt = commit.prepare_capacity_packet(SHA, PLAN, {"sourceSha": "e" * 40}, GOAL, "42", b"token")
        self.assertFalse(receipt["ordersEnabled"])
        self.assertFalse(receipt["orderPermitIssued"])
        self.assertEqual(receipt["permitSha256"], "d" * 64)
        self.assertEqual(receipt["companionV4Sha"], "e" * 40)
        inspect.assert_called_once()
        store.assert_called_once_with(SHA, "42", b"sealed", receipt)
        systemctl.assert_not_called()
        self.publish.assert_not_called()

    def test_guard_permit_preparation_uses_existing_live_predecessor(self):
        old_unit = commit.hype_unit(commit.CAPACITY_HYPE)
        proof = {"sourceSha": commit.GUARD_V4}
        old_journal = {"schema": "disdex-h48-native-execution-journal/v1", "sourceSha": commit.CAPACITY_HYPE,
                       "mode": "FLAT", "position": None, "pending": None, "reviewReason": None}
        with (
            patch.object(commit, "inspect_capacity_sources"),
            patch.object(commit, "active_units", return_value={old_unit}),
            patch.object(commit, "running_snapshot", return_value=(333, "running")) as running,
            patch.object(commit.gate, "read_json", return_value=(old_journal, b"{}")),
            patch.object(commit, "assert_inactive") as inactive,
            patch.object(commit, "require_no_permit"),
            patch.object(commit, "native_dropin"),
            patch.object(commit, "current_hold_digest", return_value=HOLD),
            patch.object(commit.gate, "_validate_shared_safety"),
            patch.object(commit.gate, "_wait_for_live_dd_observer"),
            patch.object(commit.gate, "_safe_flat_get"),
        ):
            self.assertEqual(commit.inspect_capacity_stage(commit.GUARD_HYPE, PLAN, proof), HOLD)
        self.assertEqual(running.call_count, 2)
        running.assert_called_with(old_unit, commit.CAPACITY_HYPE)
        inactive.assert_called_once_with(commit.hype_unit(commit.GUARD_HYPE))

    def test_capacity_inspection_accepts_only_read_only_staging_metadata_and_exact_bytes(self):
        payload = b"trusted"
        staged = SimpleNamespace(st_uid=0, st_gid=1000, st_mode=stat.S_IFREG | 0o444)
        with patch.object(commit.Path, "lstat", return_value=staged), \
             patch.object(commit.Path, "resolve", autospec=True, side_effect=lambda pending: pending), \
             patch.object(commit.Path, "read_bytes", return_value=payload), \
             patch.object(commit.gate, "_validate_candidate_source_for_readiness") as readiness:
            proof = {"sourceSha": commit.CAPACITY_V4, "files": {
                path: commit.gate.sha256(payload) for path in commit.V4_FILES
            }}
            commit.inspect_capacity_sources(commit.CAPACITY_HYPE, proof)
            self.assertEqual(readiness.call_count, 2)
            staged.st_mode |= 0o020
            with self.assertRaisesRegex(ValueError, "H48_CAPACITY_V4_SOURCE_UNTRUSTED"):
                commit.inspect_capacity_sources(commit.CAPACITY_HYPE, proof)

    def test_only_guard_renewal_accepts_the_new_exact_v4_companion(self):
        payload = b"trusted"
        staged = SimpleNamespace(st_uid=0, st_gid=1000, st_mode=stat.S_IFREG | 0o444)
        with patch.object(commit.Path, "lstat", return_value=staged), \
             patch.object(commit.Path, "resolve", autospec=True, side_effect=lambda path: path), \
             patch.object(commit.Path, "read_bytes", return_value=payload), \
             patch.object(commit.gate, "_validate_candidate_source_for_readiness"):
            for source in (commit.V4_DD_REJECTION_REPAIR, commit.V4_ENTRY_HOLD_RECOVERY):
                with self.subTest(source=source):
                    proof = {"sourceSha": source,
                             "files": {path: commit.gate.sha256(payload) for path in commit.V4_FILES}}
                    commit.inspect_capacity_sources(commit.GUARD_HYPE, proof, renewing=True)
                    with self.assertRaisesRegex(ValueError, "H48_CAPACITY_PAIR_INVALID"):
                        commit.inspect_capacity_sources(commit.GUARD_HYPE, proof)
                    with self.assertRaisesRegex(ValueError, "H48_CAPACITY_PAIR_INVALID"):
                        commit.inspect_capacity_sources(commit.CAPACITY_HYPE, proof, renewing=True)
