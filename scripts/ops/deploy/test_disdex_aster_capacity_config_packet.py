from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from disdex_aster_capacity_config_packet import build_config_packet, validate_absent_targets


class ConfigPacketTests(unittest.TestCase):
    def test_packet_preserves_byte_exact_rollback_and_binds_each_new_file(self):
        systemd = Path("/etc/systemd/system")
        new = systemd / ("disdex-v12-v4@" + "a" * 40 + ".service.d") / "candidate.conf"
        history = systemd / "aster-trade-history-git-sync.timer.d" / "candidate.conf"
        files, manifest = build_config_packet({new: b"new"}, b"previous\n", b"next\n", b"old boot\n",
                                              history, b"[Timer]\n", "b" * 64, "42")
        self.assertEqual(files["rollback-pins.json"], b"previous\n")
        self.assertEqual(files["rollback-boot.json"], b"old boot\n")
        self.assertEqual(files["successor-pins.json"], b"next\n")
        self.assertEqual({item["target"] for item in manifest["newFiles"]}, {new.as_posix(), history.as_posix()})
        self.assertEqual(manifest["scopeEvidenceSha256"], "b" * 64)
        self.assertFalse(manifest["activationPerformed"])

    def test_prepare_refuses_to_claim_an_existing_target(self):
        with self.assertRaisesRegex(ValueError, "CAPACITY_TARGET_ALREADY_CONFIGURED"):
            validate_absent_targets([Path(__file__)])


if __name__ == "__main__":
    unittest.main()
