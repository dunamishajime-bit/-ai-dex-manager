import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from disdex_aster_capacity_account_lease import LeaseSession, lease_program


ROOT = Path(__file__).resolve().parents[3]
TSX = ROOT / "node_modules/.bin/tsx"


@unittest.skipUnless(os.name == "posix" and TSX.is_file(), "Requires Linux and the repository tsx runtime")
class AccountLeaseTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.folder) / "account-order.lock"

    def open(self, run):
        return LeaseSession([str(TSX), "--eval", lease_program(self.path), run], cwd=ROOT)

    def test_incumbent_and_candidate_share_the_real_account_exclusion(self):
        with self.open("91") as incumbent:
            original = json.loads(self.path.read_bytes())
            self.assertEqual(original["accountScope"], "ASTER_FUTURES")
            with self.assertRaisesRegex(RuntimeError, "CAPACITY_ACCOUNT_LEASE_BUSY"):
                with self.open("92"):
                    self.fail("overlapping leases")
            self.assertEqual(json.loads(self.path.read_bytes()), original)
            incumbent.assert_held()
            incumbent.release()
        with self.open("92") as successor:
            successor.assert_held()
            self.assertNotEqual(json.loads(self.path.read_bytes())["leaseId"], original["leaseId"])
            successor.release()
        self.assertFalse(self.path.exists())

    def test_uncertain_exit_leaves_account_closed(self):
        with self.assertRaisesRegex(ValueError, "stop failed"):
            with self.open("93") as lease:
                lease.assert_held()
                raise ValueError("stop failed")
        self.assertTrue(self.path.exists())
        with self.assertRaisesRegex(RuntimeError, "CAPACITY_ACCOUNT_LEASE_BUSY"):
            with self.open("94"):
                self.fail("the interrupted lease was silently cleared")

    def test_successor_cannot_release_another_owner(self):
        with self.open("95") as lease:
            replacement = json.loads(self.path.read_bytes())
            replacement["ownerId"] = "different-owner"
            self.path.write_text(json.dumps(replacement), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "CAPACITY_ACCOUNT_LEASE_LOST"):
                lease.release()
        self.assertEqual(json.loads(self.path.read_bytes()), replacement)

    def test_waits_for_a_normal_long_running_owner_to_release(self):
        with self.open("96") as incumbent:
            release = threading.Timer(3.2, incumbent.release)
            release.start()
            try:
                command = [str(TSX), "--eval", lease_program(self.path, maximum_wait_ms=6000), "97"]
                with LeaseSession(command, cwd=ROOT, acquire_timeout=8) as next_owner:
                    next_owner.assert_held()
                    next_owner.release()
            finally:
                release.join()
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
