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
    def test_apply_checks_live_runtime_for_each_certified_v4_reader(self):
        for v4_sha in (rotation.V4_H48_CERTIFICATE_RETRY, rotation.V4_ENTRY_HOLD_RECOVERY):
            proof = {"sourceSha": v4_sha}
            with self.subTest(v4_sha=v4_sha), \
                 patch.object(rotation, "maintenance_until", return_value=rotation.WINDOW_END), \
                 patch.object(rotation, "inspect_capacity_sources",
                              side_effect=ValueError("V4_RUNTIME_VERIFICATION_FAILED")) as inspect, \
                 patch.object(rotation, "snapshot") as snapshot:
                with self.assertRaisesRegex(ValueError, "V4_RUNTIME_VERIFICATION_FAILED"):
                    rotation.rotate("apply", rotation.GUARD_HYPE, "a" * 64, rotation.GOAL, "11",
                                    proof, b"token", "10")
                inspect.assert_called_once_with(rotation.GUARD_HYPE, proof, renewing=True)
                snapshot.assert_not_called()

    def test_apply_fails_before_root_artifacts_are_read_when_v4_cannot_retry_attestation(self):
        with patch.object(rotation, "snapshot") as snapshot:
            with self.assertRaisesRegex(ValueError, "H48_ROTATION_V4_READER_NOT_READY"):
                rotation.rotate("apply", rotation.GUARD_HYPE, "a" * 64, rotation.GOAL, "11",
                                {"sourceSha": "802717a8986f9207257d8b724539c55c07e499e9"}, b"token", "10")
            snapshot.assert_not_called()

    def test_maintenance_is_scoped_and_ends_after_six_months(self):
        arguments = (rotation.GUARD_HYPE, rotation.GOAL)
        self.assertEqual(rotation.maintenance_until(*arguments, rotation.WINDOW_START), rotation.WINDOW_END)
        self.assertEqual(rotation.maintenance_until(rotation.GUARD_SUCCESSOR_HYPE, rotation.GOAL,
                                                   rotation.WINDOW_START), rotation.WINDOW_END)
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

    def test_projection_repair_only_accepts_the_committed_receipt_or_its_exact_predecessor(self):
        path = Mock(spec=Path)
        old, new = b"prior issuance receipt", b"committed issuance receipt"
        for observed, needs_repair in ((old, True), (new, False)):
            with self.subTest(observed=observed):
                baseline = {"projection": ({"uid": 0, "gid": 0, "mode": 0o444}, observed)}
                with patch.object(rotation, "snapshot", return_value=baseline):
                    self.assertEqual(rotation.projection_to_repair(path, old, new), (baseline, needs_repair))
        unexpected = {"projection": ({"uid": 0, "gid": 0, "mode": 0o444}, b"unrelated")}
        with patch.object(rotation, "snapshot", return_value=unexpected):
            with self.assertRaisesRegex(ValueError, "H48_ROTATION_PROJECTION_NOT_PREDECESSOR"):
                rotation.projection_to_repair(path, old, new)

    def test_runtime_projection_readback_checks_each_running_peer(self):
        source = rotation.GUARD_HYPE
        states = {rotation.SCOPE: {"MainPID": "123"}, "V12_V4": {"MainPID": "456"}}
        path = Mock(spec=Path)
        path.stat.return_value = "public inode"
        path.read_bytes.return_value = b"expected"
        with patch.object(rotation, "projected_receipt", return_value=path), \
             patch.object(rotation.gate, "root_immutable"), \
             patch.object(rotation, "assert_runtime_receipt") as check:
            rotation.verify_runtime_receipts(source, states, b"expected")
            self.assertEqual([args.args[0] for args in check.call_args_list], [123, 456])
            check.reset_mock(side_effect=True)
            check.side_effect = ValueError("H48_ROTATION_RUNTIME_RECEIPT_MISMATCH")
            with self.assertRaisesRegex(ValueError, "H48_ROTATION_RUNTIME_RECEIPT_MISMATCH"):
                rotation.verify_runtime_receipts(source, states, b"expected")

    def test_failed_post_commit_verification_restores_every_predecessor(self):
        paths = {k: Mock(spec=Path) for k in ("certificate", "receipt", "permit", "boot", "projection")}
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
