import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4))
import disdex_h48_stop8_certificate_renewal as rotation


class H48CertificateRenewalTests(unittest.TestCase):
    def test_maintenance_is_scoped_and_ends_after_six_months(self):
        arguments = (rotation.GUARD_HYPE, rotation.GOAL)
        self.assertEqual(rotation.maintenance_until(*arguments, rotation.WINDOW_START), rotation.WINDOW_END)
        for source, goal, now in (
            (*arguments, rotation.WINDOW_START - 1), (*arguments, rotation.WINDOW_END),
            ("a" * 40, rotation.GOAL, rotation.WINDOW_START), (rotation.GUARD_HYPE, "other", rotation.WINDOW_START),
        ):
            with self.subTest(source=source, goal=goal, now=now), self.assertRaisesRegex(
                ValueError, "H48_MAINTENANCE_WINDOW_NOT_AUTHORIZED",
            ):
                rotation.maintenance_until(source, goal, now)

    def test_certificate_extends_time_without_changing_stop_or_risk(self):
        before = {"approvedSha": rotation.GUARD_HYPE, "planSha256": "a" * 64, "approvalId": rotation.GOAL,
                  "stopTriggerPct": 8, "gross": {"hype": 1.5}, "issuedAt": 1_000, "expiresAt": 21_000,
                  "ownerSignedToken": "old", "controlPlaneSha": "b" * 40}
        after = {**before, "issuedAt": 2_000, "expiresAt": 22_000, "ownerSignedToken": "new"}
        arguments = (rotation.GUARD_HYPE, "a" * 64, rotation.GOAL, 3_000)
        rotation.assert_certificate_extension(before, after, *arguments)
        for modified in ({"stopTriggerPct": 7}, {"gross": {"hype": 2}}, {"expiresAt": 25_000}):
            with self.subTest(modified=modified), self.assertRaisesRegex(ValueError, "CERTIFICATE_AUTHORITY_CHANGED"):
                rotation.assert_certificate_extension(before, {**after, **modified}, *arguments)

    def test_rotating_preserves_the_live_permit_expiration_and_canonical_bytes(self):
        before = {"certificateSha256": "a" * 64, "ordersEnabled": True, "scope": rotation.SCOPE,
                  "issuedAt": 1_000, "expiresAt": 200_000}
        after = {**before, "certificateSha256": "b" * 64, "issuedAt": 2_000, "expiresAt": 210_000}
        raw = rotation.preserve_permit_window(before, after, "b" * 64, 3_000)
        expected = {**after, "expiresAt": before["expiresAt"]}
        self.assertEqual(raw, rotation.gate.canonical(expected) + b"\n")
        self.assertEqual(json.loads(raw), expected)
        with self.assertRaisesRegex(ValueError, "ORDER_AUTHORITY_CHANGED"):
            rotation.preserve_permit_window(before, {**after, "scope": "V12_V4"}, "b" * 64, 3_000)

    def test_boot_rebinds_only_hype_authority_artifacts(self):
        source = rotation.GUARD_HYPE
        paths = rotation.authority_paths(source)
        keys = ("certificate", "receipt", "permit")
        hype = {"scope": rotation.SCOPE, "sha": source, "artifacts": [[str(paths[k]), "before"] for k in keys]}
        v4 = {"scope": "V12_V4", "sha": "other", "artifacts": [["v4-cert", "known"]]}
        plan = {"runners": [hype, v4], "holdSha256": "same-hold"}
        after = rotation.rebind_certificate_artifacts(plan, source, {k: ("before", "after") for k in keys})
        self.assertEqual(after["runners"][1], v4)
        self.assertEqual(after["holdSha256"], plan["holdSha256"])
        self.assertEqual(after["runners"][0]["artifacts"], [[str(paths[k]), "after"] for k in keys])
        self.assertTrue(all(a[1] == "before" for a in hype["artifacts"]))
        v4["artifacts"].append([str(paths["permit"]), "before"])
        with self.assertRaisesRegex(ValueError, "BOOT_ARTIFACT_MISMATCH"):
            rotation.rebind_certificate_artifacts(plan, source, {k: ("before", "after") for k in keys})

    def test_failed_post_commit_verification_restores_every_predecessor(self):
        paths = {k: Mock(spec=Path) for k in ("certificate", "receipt", "permit", "boot")}
        meta = {"uid": 0, "gid": 0, "mode": 0o444}
        baseline = {name: (meta, name.encode()) for name in paths}
        live = {paths[name]: raw for name, (_, raw) in baseline.items()}
        replacement = {name: b"new:" + name.encode() for name in paths}
        for path in paths.values():
            path.read_bytes.side_effect = lambda current=path: live[current]
        lease = Mock(spec=["assert_held"])
        with patch.object(rotation, "read_known_file", side_effect=lambda path, _: (meta, live[path])), \
             patch.object(rotation, "restore_one", side_effect=lambda path, raw, _: live.__setitem__(path, raw)):
            with self.assertRaisesRegex(ValueError, "FAILED_POST_COMMIT_PROOF"):
                rotation.commit_rotation(paths, baseline, replacement,
                                         Mock(side_effect=ValueError("FAILED_POST_COMMIT_PROOF")), lease)
        self.assertEqual(live, {paths[name]: raw for name, (_, raw) in baseline.items()})


if __name__ == "__main__":
    unittest.main()
