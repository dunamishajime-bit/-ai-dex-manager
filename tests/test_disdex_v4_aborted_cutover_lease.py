import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_aborted_cutover_lease as repair


class V4AbortedLeaseTests(unittest.TestCase):
    def test_requires_the_expired_empty_lease_from_the_failed_run(self):
        lease = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                 "ownerId": "STABLE4_ASTER_CAPACITY:" + repair.PLAN["repairRunId"],
                 "expiresAt": 100, "reservations": []}
        repair.validate_expired_lease(lease, 101)
        for alternate in ({"expiresAt": 101}, {"ownerId": "STABLE4_ASTER_CAPACITY:123"},
                          {"reservations": [{"status": "PENDING"}]}, {"accountScope": "OTHER"}):
            with self.assertRaisesRegex(RuntimeError, "V4_ABORTED_LEASE_INELIGIBLE"):
                repair.validate_expired_lease({**lease, **alternate}, 101)

    def test_verified_snapshot_backs_up_and_matches_all_twelve_paths(self):
        prior = {"sha256": repair.digest(b"baseline"), "uid": 1000, "gid": 1000, "mode": 0o600}
        files = [{"path": "/fixture/file-" + str(index), "previous": prior} for index in range(12)]
        manifest = json.dumps({"schema": "disdex-aster-capacity-rollback/v1", "files": files}).encode()

        def data(path, _):
            return manifest if path.name == "manifest.json" else b"baseline"

        with patch.dict(repair.PLAN, {"rollbackManifestSha256": repair.digest(manifest)}):
            with patch.object(repair.gate, "trusted_dir", Mock()), patch.object(repair, "root_bytes", data):
                with patch.object(repair, "read_known_file", return_value=(prior, b"baseline")) as read:
                    repair.verify_rollback_files(Path("/fixture"))
                    self.assertEqual(read.call_count, 12)
                    read.return_value = (None, None)
                    with self.assertRaisesRegex(RuntimeError, "V4_ABORTED_ROLLBACK_FILE_CHANGED"):
                        repair.verify_rollback_files(Path("/fixture"))
