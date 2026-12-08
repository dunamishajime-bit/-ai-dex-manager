import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import disdex_aster_capacity_publication as publication


@unittest.skipUnless(os.name == "posix", "Uses Linux atomic file operations")
class PairedAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan = "a" * 64
        self.source = "b" * 40
        self.hold = "c" * 64
        self.hype = self.folder / "h48" / (self.source + ".order-enable.json")
        self.marker = self.folder / "six" / "bundles" / (self.plan + ".active.json")
        self.hype.parent.mkdir()
        self.marker.parent.mkdir(parents=True)
        self.boot = self.folder / "plan.json"
        self.before = b"old boot"
        self.boot.write_bytes(self.before)
        self.documents = {
            self.hype: publication.gate.canonical({
                "schema": "disdex-h48-stop8-scoped-order-permit/v2",
                "policy": "H48_R4_RESIDENT_STOP8",
                "scope": "HYPE_TREND_LONG", "approvedSha": self.source, "ordersEnabled": True,
                "killSwitchSha256": self.hold,
            }),
            self.marker: publication.gate.canonical({
                "schema": "disdex-runner-bundle-activation/v1", "active": True,
                "executionPlanSha256": self.plan, "killSwitchSha256": self.hold,
            }),
        }
        self.next = publication.gate.canonical({"holdSha256": self.hold, "runners": [
            {"scope": "HYPE_TREND_LONG", "sha": self.source, "artifacts": [
                [self.hype.as_posix(), publication.gate.sha256(self.documents[self.hype])],
            ]},
            *[{"scope": scope, "artifacts": [
                [self.marker.as_posix(), publication.gate.sha256(self.documents[self.marker])],
            ]} for scope in publication.gate.RUNNER_SPECS],
        ]})
        self.lease = Mock(spec=("assert_held", "release"))
        for module, name, value in (
            (publication, "H48_AUTHORITY", self.hype.parent),
            (publication.gate, "PERMIT_ROOT", self.marker.parent.parent),
            (publication.capacity.boot, "INSTALL", self.folder),
            (publication.gate, "trusted_dir", Mock()),
            (publication.gate, "root_immutable", Mock()),
            (publication.capacity.boot, "trusted", Mock()),
            (publication, "immutable_bytes", lambda path, _=None: path.read_bytes()),
        ):
            self.enterContext(patch.object(module, name, value))

    def commit(self, *, authorize=None, confirm_tick=None):
        return publication.publish_joint_authority(
            self.lease, self.plan, self.source, self.documents[self.marker], self.documents[self.hype],
            self.before, self.next, authorize=authorize or Mock(), recheck_safety=Mock(), confirm_tick=confirm_tick,
        )

    def test_both_authorities_visible_before_boot_commit_and_lease_still_held(self):
        def rotated(raw, *, expected_previous):
            self.assertEqual(expected_previous, publication.gate.sha256(self.before))
            self.assertTrue(all(path.read_bytes() == content for path, content in self.documents.items()))
            self.assertGreaterEqual(self.lease.assert_held.call_count, 2)
            self.boot.write_bytes(raw)
            return publication.gate.sha256(raw)

        with patch.object(publication.capacity, "rotate_boot_plan", side_effect=rotated):
            self.assertEqual(self.commit()["status"], "CAPACITY_JOINT_AUTHORITY_COMMITTED")
        self.assertEqual(self.boot.read_bytes(), self.next)
        self.lease.release.assert_not_called()

    def test_missing_commit_tick_restores_both_authorities_without_releasing_lease(self):
        verify = Mock(return_value=None)
        def rotate(raw, *, expected_previous, confirm_tick):
            self.assertTrue(all(path.is_file() for path in self.documents))
            self.lease.assert_held.assert_called()
            self.assertIsNone(confirm_tick({}, {}, 1))
            raise RuntimeError("BOOT_PLAN_RUNTIME_TICK_MISSING:PENGU_V8")
        with (patch.object(publication.capacity, "rotate_boot_plan", side_effect=rotate),
              self.assertRaisesRegex(RuntimeError, "BOOT_PLAN_RUNTIME_TICK_MISSING:PENGU_V8")):
            self.commit(confirm_tick=verify)
        self.assertEqual(self.boot.read_bytes(), self.before)
        self.assertTrue(all(not path.exists() for path in self.documents))
        self.lease.release.assert_not_called()

    def test_failure_before_release_removes_partial_authority_under_the_lease(self):
        original = publication.publish_exact

        def partial(path, raw):
            if path == self.marker:
                raise OSError("simulated write failure")
            original(path, raw)

        with patch.object(publication, "publish_exact", side_effect=partial):
            with self.assertRaisesRegex(OSError, "simulated write failure"):
                self.commit()
        self.assertFalse(self.hype.exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.boot.read_bytes(), self.before)
        self.lease.release.assert_not_called()

    def test_failure_after_boot_pointer_swap_preserves_both_for_audit(self):
        def after_swap(raw, **_):
            self.boot.write_bytes(raw)
            raise OSError("lost response after boot swap")

        with patch.object(publication.capacity, "rotate_boot_plan", side_effect=after_swap):
            self.assertEqual(self.commit()["status"], "CAPACITY_JOINT_AUTHORITY_AUDIT_REQUIRED")
        self.assertTrue(all(path.read_bytes() == content for path, content in self.documents.items()))
        self.lease.release.assert_not_called()

    def test_failed_joint_approval_writes_nothing(self):
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            self.commit(authorize=Mock(side_effect=ValueError("unauthorized")))
        self.assertFalse(self.hype.exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.boot.read_bytes(), self.before)


if __name__ == "__main__":
    unittest.main()
