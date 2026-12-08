import copy
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_h48_stop8_permit_renewal as renewal


class H48PermitRenewalTests(unittest.TestCase):
    def setUp(self):
        self.before = {"approvedSha": renewal.CAPACITY_HYPE, "scope": "HYPE_TREND_LONG",
                       "ordersEnabled": True, "certificateSha256": "b" * 64,
                       "issuedAt": 1000, "expiresAt": 9000}
        self.after = {**self.before, "issuedAt": 3000, "expiresAt": 12000}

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


if __name__ == "__main__":
    unittest.main()
