from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import mock_open, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disdex_aster_capacity_config_packet as packet
from disdex_aster_capacity_config_packet import build_config_packet, validate_absent_targets


class ConfigPacketTests(unittest.TestCase):
    def test_packet_preserves_byte_exact_rollback_and_binds_each_new_file(self):
        systemd = Path("/etc/systemd/system")
        new = systemd / ("disdex-v12-v4@" + "a" * 40 + ".service.d") / "candidate.conf"
        history = systemd / "aster-trade-history-git-sync.timer.d" / "candidate.conf"
        files, manifest = build_config_packet({new: b"new"}, b"previous\n", b"next\n", b"old boot\n",
                                              history, b"[Timer]\n", "b" * 64, "42",
                                              successor_boot=b"new boot\n")
        self.assertEqual(files["rollback-pins.json"], b"previous\n")
        self.assertEqual(files["rollback-boot.json"], b"old boot\n")
        self.assertEqual(files["successor-pins.json"], b"next\n")
        self.assertEqual(files["successor-boot.json"], b"new boot\n")
        self.assertEqual(manifest["filesSha256"]["successor-boot.json"], packet.gate.sha256(b"new boot\n"))
        self.assertEqual({item["target"] for item in manifest["newFiles"]}, {new.as_posix(), history.as_posix()})
        self.assertEqual(manifest["scopeEvidenceSha256"], "b" * 64)
        self.assertFalse(manifest["activationPerformed"])

    def test_prepare_refuses_to_claim_an_existing_target(self):
        with self.assertRaisesRegex(ValueError, "CAPACITY_TARGET_ALREADY_CONFIGURED"):
            validate_absent_targets([Path(__file__)])

    def test_readback_binds_the_signed_identity_and_each_file(self):
        systemd = Path("/etc/systemd/system")
        layout = "b" * 64
        files, manifest = build_config_packet(
            {systemd / "disdex-candidate.service": b"[Service]\n"}, b"old", b"next", b"boot",
            systemd / "disdex-history.timer.d" / "phase.conf", b"[Timer]\n", layout, "42",
        )
        content = packet.gate.canonical(manifest)
        expected = packet.gate.sha256(content)
        identity = layout + "-42"
        directory = packet.PRIVATE_ROOT / identity
        stored = {directory / name: raw for name, raw in {**files, "manifest.json": content}.items()}
        with (patch.object(packet.gate, "trusted_dir"),
              patch.object(type(directory), "resolve", autospec=True, side_effect=lambda path: path),
              patch.object(type(directory), "iterdir", side_effect=lambda: iter(stored)),
              patch.object(packet, "immutable_bytes", side_effect=lambda path, _: stored[path])):
            self.assertEqual(packet.verify_config_packet(identity, expected, files, manifest), files)
            with self.assertRaisesRegex(ValueError, "CAPACITY_CONFIG_PACKET_IDENTITY_INVALID"):
                packet.verify_config_packet(layout + "-43", expected, files, manifest)
            with self.assertRaisesRegex(ValueError, "CAPACITY_CONFIG_PACKET_MANIFEST_MISMATCH"):
                packet.verify_config_packet(identity, "0" * 64, files, manifest)
            stored[directory / "extra.conf"] = b"unlisted unit configuration"
            with self.assertRaisesRegex(ValueError, "CAPACITY_CONFIG_PACKET_FILES_MISMATCH"):
                packet.verify_config_packet(identity, expected, files, manifest)
            del stored[directory / "extra.conf"]
            stored[directory / "rollback-boot.json"] = b"wrong boot plan"
            with self.assertRaisesRegex(ValueError, "CAPACITY_CONFIG_PACKET_CONTENT_MISMATCH:rollback-boot.json"):
                packet.verify_config_packet(identity, expected, files, manifest)

    def test_read_only_release_group_requires_exact_candidate_bytes(self):
        path = Path(__file__).resolve()
        content = b"reviewed immutable source"
        meta = SimpleNamespace(st_mode=stat.S_IFREG | 0o444, st_uid=0, st_gid=1000, st_size=len(content))
        with (patch.object(packet.gate, "_bundle_file_metadata"),
              patch.object(packet.os, "O_NOFOLLOW", 0, create=True),
              patch.object(packet.os, "O_NONBLOCK", 0, create=True),
              patch.object(packet.os, "open", return_value=123),
              patch.object(packet.os, "fdopen", mock_open(read_data=content)),
              patch.object(packet.os, "fstat", return_value=meta)):
            self.assertEqual(packet.immutable_bytes(path, 0o444, release_digest=packet.gate.sha256(content)), content)
            with self.assertRaisesRegex(ValueError, "CAPACITY_ADMISSION_RELEASE_ARTIFACT_CHANGED"):
                packet.immutable_bytes(path, 0o444, release_digest="0" * 64)


if __name__ == "__main__":
    unittest.main()
