import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_h48_stop8_permit_renewal as renewal


class H48PermitRenewalTests(unittest.TestCase):
    def setUp(self):
        self.before = {"approvedSha": renewal.CAPACITY_HYPE, "scope": "HYPE_TREND_LONG",
                       "ordersEnabled": True, "certificateSha256": "b" * 64,
                       "issuedAt": 1000, "expiresAt": 9000}
        self.after = {**self.before, "issuedAt": 3000, "expiresAt": 12000}

    def test_guard_release_lease_binds_the_verified_v4_runtime(self):
        with patch.object(renewal, "account_lease") as account:
            with renewal.renewal_lease("42", companion_v4=renewal.GUARD_V4):
                pass
        account.assert_called_once_with(renewal.GUARD_V4, "42")
        with self.assertRaisesRegex(ValueError, "H48_RENEWAL_V4_LEASE_IDENTITY_INVALID"):
            with renewal.renewal_lease("42", companion_v4="f" * 40):
                pass

    def test_only_time_window_changes(self):
        renewal.validate_extension(self.before, self.after, 4000)
        for changed in ({"ordersEnabled": False}, {"certificateSha256": "c" * 64},
                        {"expiresAt": 8999}, {"expiresAt": 90_000_000}, {"issuedAt": 5000}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                renewal.validate_extension(self.before, {**self.after, **changed}, 4000)
        with self.assertRaises(ValueError):
            renewal.validate_extension(self.before, self.after, 9000)

    def test_boot_rebind_changes_only_the_exact_permit_artifact(self):
        path = "/root/hype.order-enable.json"
        prior_digest = hashlib.sha256(b"old").hexdigest()
        next_digest = hashlib.sha256(b"new").hexdigest()
        boot = {"holdSha256": "a" * 64, "runners": [
            {"scope": "V12_V4", "sha": "a" * 40, "artifacts": []},
            {"scope": "HYPE_TREND_LONG", "sha": renewal.CAPACITY_HYPE, "artifacts": [[path, prior_digest]]},
        ]}
        expected = copy.deepcopy(boot)
        expected["runners"][1]["artifacts"][0][1] = next_digest
        self.assertEqual(renewal.rebind_boot(boot, path, prior_digest, next_digest), expected)
        self.assertEqual(boot["runners"][1]["artifacts"][0][1], prior_digest)
        with self.assertRaises(ValueError):
            renewal.rebind_boot(boot, path, next_digest, prior_digest)

    def test_releases_lease_after_success_and_settled_failure(self):
        for error in (None, ValueError("preflight"), renewal.RenewalUnsettled("rollback unknown")):
            with self.subTest(error=error), patch.object(renewal, "account_lease") as open_lease:
                lease = MagicMock()
                open_lease.return_value.__enter__.return_value = lease
                try:
                    with renewal.renewal_lease("87"):
                        if error is not None:
                            raise error
                except BaseException as observed:
                    self.assertIs(observed, error)
                if isinstance(error, renewal.RenewalUnsettled):
                    lease.release.assert_not_called()
                else:
                    lease.release.assert_called_once_with()

    def test_recovers_only_exact_expired_empty_orphan(self):
        lock = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                "ownerId": "STABLE4_ASTER_CAPACITY:" + renewal.ORPHAN_RUN,
                "reservations": [], "expiresAt": 1234}
        raw = json.dumps(lock).encode()
        with patch.object(renewal, "ORPHAN_DIGEST", hashlib.sha256(raw).hexdigest()):
            renewal.verify_orphan_lock(raw, 1235)
            with self.assertRaises(ValueError):
                renewal.verify_orphan_lock(raw, 1233)
            for field in ({"reservations": ["pending"]}, {"ownerId": "V12_V4_RUNNER"}):
                with self.assertRaises(ValueError):
                    renewal.verify_orphan_lock(json.dumps({**lock, **field}).encode(), 1235)


if __name__ == "__main__":
    unittest.main()
