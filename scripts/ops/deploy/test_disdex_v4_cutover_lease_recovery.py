import json
import sys
import types
import unittest

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4))

import disdex_v4_cutover_lease_recovery as recovery


class V4CutoverLeaseRecoveryTest(unittest.TestCase):
    def test_only_the_verified_expired_empty_lease_is_eligible(self):
        meta = {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": recovery.LOCK_SHA}
        document = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                    "ownerId": "STABLE4_ASTER_CAPACITY:" + recovery.ORIGIN_RUN, "reservations": [], "expiresAt": 1}
        recovery.validate_lease(meta, json.dumps(document), 2)
        for altered in ({"ownerId": "STABLE4_ASTER_CAPACITY:99"}, {"reservations": [{"status": "RESERVED"}]},
                        {"expiresAt": 2}, {"accountScope": "OTHER"}):
            with self.subTest(altered=altered), self.assertRaisesRegex(ValueError, "V4_ORPHAN_LEASE_NOT_EXPIRED_AND_EMPTY"):
                recovery.validate_lease(meta, json.dumps({**document, **altered}), 2)
        with self.assertRaisesRegex(ValueError, "V4_ORPHAN_LEASE_BYTES_UNVERIFIED"):
            recovery.validate_lease({**meta, "sha256": "0" * 64}, json.dumps(document), 2)


if __name__ == "__main__":
    unittest.main()
