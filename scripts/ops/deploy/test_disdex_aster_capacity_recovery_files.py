import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import disdex_aster_capacity_recovery_files as recovery


@unittest.skipUnless(os.name == "posix", "Uses Linux file ownership checks")
class RecoveryFileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.inventory = self.root / "snapshot"
        self.state = self.root / "state.json"
        self.absent = self.root / "new.json"
        self.state.write_bytes(b"before\n")
        self.state.chmod(0o640)
        self.paths = (self.state, self.absent)
        self.enterContext(patch.object(recovery.gate, "trusted_dir"))
        self.enterContext(patch.object(recovery.gate, "root_immutable"))
        self.enterContext(patch.object(recovery, "install_exact", side_effect=self.install))
        self.enterContext(patch.object(recovery, "restore_metadata", side_effect=self.restore_metadata))

    @staticmethod
    def restore_metadata(fd, uid, gid, mode):
        os.fchmod(fd, mode)

    @staticmethod
    def install(path, raw, mode):
        path.write_bytes(raw)
        path.chmod(mode)

    def capture(self):
        return recovery.capture_known_files(self.inventory, self.paths, os.getuid())

    def test_restores_original_bytes_metadata_and_absence(self):
        digest = self.capture()
        self.state.write_bytes(b"candidate")
        self.state.chmod(0o644)
        self.absent.write_bytes(b"temporary candidate")
        current = recovery.fingerprints(self.paths, os.getuid())
        recovery.restore_known_files(self.inventory, self.paths, digest, current, os.getuid())
        self.assertEqual(self.state.read_bytes(), b"before\n")
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o640)
        self.assertFalse(self.absent.exists())

    def test_empty_archived_audit_is_restored_byte_exactly(self):
        self.state.write_bytes(b"")
        digest = self.capture()
        self.state.write_bytes(b"changed")
        current = recovery.fingerprints(self.paths, os.getuid())
        recovery.restore_known_files(self.inventory, self.paths, digest, current, os.getuid())
        self.assertEqual(self.state.read_bytes(), b"")

    def test_no_restore_when_a_file_changes_after_inspection(self):
        digest = self.capture()
        self.state.write_bytes(b"candidate")
        current = recovery.fingerprints(self.paths, os.getuid())
        self.absent.write_bytes(b"independent update")
        with self.assertRaisesRegex(ValueError, "CAPACITY_RECOVERY_TARGET_CHANGED"):
            recovery.restore_known_files(self.inventory, self.paths, digest, current, os.getuid())
        self.assertEqual(self.state.read_bytes(), b"candidate")
        self.assertEqual(self.absent.read_bytes(), b"independent update")

    def test_tampered_snapshot_cannot_restore(self):
        digest = self.capture()
        self.state.write_bytes(b"candidate")
        current = recovery.fingerprints(self.paths, os.getuid())
        replacement = self.inventory / "replacement.bin"
        replacement.write_bytes(b"not the snapshot")
        replacement.chmod(0o400)
        replacement.replace(self.inventory / "000.bin")
        with self.assertRaisesRegex(ValueError, "CAPACITY_RECOVERY_SNAPSHOT_CHANGED"):
            recovery.restore_known_files(self.inventory, self.paths, digest, current, os.getuid())
        self.assertEqual(self.state.read_bytes(), b"candidate")


if __name__ == "__main__":
    unittest.main()
