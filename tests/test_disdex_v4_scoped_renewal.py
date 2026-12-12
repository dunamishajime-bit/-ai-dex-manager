import copy
from pathlib import Path, PurePosixPath
import json
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_scoped_renewal as renewal


class V4ScopedRenewalTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_800_000_000_000
        self.expiry = self.now + 120 * 60_000
        self.nonce = "1" * 32
        self.permit = {"issuedAt": self.now - 60_000, "expiresAt": self.expiry,
                       "approvalNonceSha256": "f" * 64, "ordersEnabled": True}
        self.marker = {"issuedAt": self.now - 30_000, "expiresAt": self.expiry,
                       "active": True, "runners": [{"runner": "V12_V4"}, {"runner": "V52"}]}

    def test_recovered_v4_renewal_is_bound_to_its_committed_artifacts(self):
        source = "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
        self.assertEqual(renewal.SOURCE, source)
        self.assertEqual(renewal.TRANSITION.predecessor, "c46ce929d783651357a63d60422bde49a42926a9")
        self.assertEqual(renewal.CHILD_PLAN, "e87cc44a78300ae52614e44a651f5ff53e6870fc8044e3e45d9b47d340b3bde1")
        self.assertEqual(renewal.BUNDLE, "0b46b58bd1b424efd961d0843662f2c2f20e3ca44ce689af373e3b62edcfe757")
        self.assertEqual(renewal.PERMIT.name, f"{source}.order-enable.json")
        self.assertEqual(renewal.LEASE.name, f"{source}.json")
        self.assertEqual(renewal.REFRESH, f"disdex-v4-dynamic-evidence-refresh@{source}")

    def test_permit_and_marker_preserve_scope_and_consume_new_nonce(self):
        before = copy.deepcopy((self.permit, self.marker))
        permit, marker = renewal.renew_order_documents(*before, self.now, self.now + 100_000_000, self.nonce)
        self.assertEqual(permit, {**self.permit, "issuedAt": self.now,
                                  "expiresAt": self.now + 86_400_000,
                                  "approvalNonceSha256": renewal.gate.sha256(self.nonce.encode())})
        self.assertEqual(marker, {**self.marker, "issuedAt": self.now, "expiresAt": permit["expiresAt"]})
        self.assertEqual(before, (self.permit, self.marker))

    def test_reject_expired_early_or_certificate_bounded_non_extension(self):
        for expiry, limit in [(self.now, self.now + 90_000_000),
                              (self.now + 10 * 3600_000, self.now + 90_000_000),
                              (self.expiry, self.expiry)]:
            with self.subTest(expiry=expiry, limit=limit), self.assertRaises(ValueError):
                renewal.renew_order_documents({**self.permit, "expiresAt": expiry},
                                              {**self.marker, "expiresAt": expiry}, self.now, limit, self.nonce)

    def test_refresh_lease_remains_readonly_and_bounded(self):
        now_s = self.now // 1000
        prior = {"ordersEnabled": False, "approvedAt": now_s - 3600, "expiresAt": self.expiry // 1000,
                 "approvalNonceDigest": "f" * 64, "leaseId": "f" * 32, "planSha256": "c" * 64,
                 "approvedSha": renewal.SOURCE, "scope": "V4_EVIDENCE_REFRESH_ONLY"}
        token = {"nonce": self.nonce, "issuedAt": now_s - 1, "expiresAt": now_s + 299, "ordersEnabled": False}
        revised = renewal.renew_evidence_lease(prior, self.now, self.now + 80_000_000, token, "b" * 64)
        self.assertEqual(revised["expiresAt"], now_s + 80_000)
        self.assertEqual(revised["leaseId"], revised["approvalNonceDigest"][:32])
        self.assertEqual(revised["planSha256"], "b" * 64)
        self.assertFalse(revised["ordersEnabled"])
        with self.assertRaisesRegex(ValueError, "V4_RENEW_EVIDENCE_ORDER_AUTHORITY"):
            renewal.renew_evidence_lease(prior, self.now, self.now + 80_000_000,
                                         {**token, "ordersEnabled": True}, "b" * 64)

    def test_boot_rebind_only_v4_and_reject_duplicate_reference(self):
        permit, marker = PurePosixPath("/permit"), PurePosixPath("/marker")
        plan = {"runners": [{"scope": "V12_V4", "sha": renewal.SOURCE,
                             "unit": renewal.UNIT, "artifacts": [[str(permit), "p"], [str(marker), "m"]]},
                            {"scope": "V52", "artifacts": [["/v52", "q"]]}]}
        with patch.multiple(renewal, PERMIT=permit, MARKER=marker):
            new = renewal.rebind_boot(plan, {permit: ("p", "new-p"), marker: ("m", "new-m")})
            self.assertEqual(new["runners"][1], plan["runners"][1])
            self.assertEqual(new["runners"][0]["artifacts"], [[str(permit), "new-p"], [str(marker), "new-m"]])
            plan["runners"][1]["artifacts"].append([str(marker), "m"])
            with self.assertRaisesRegex(ValueError, "V4_RENEW_PEER_ARTIFACT_COLLISION"):
                renewal.rebind_boot(plan, {permit: ("p", "new-p"), marker: ("m", "new-m")})

    def test_unreferenced_peer_permit_is_never_extended(self):
        peer = renewal.PERMIT.parent.parent / "V52" / "peer.order-enable.json"
        with (patch.object(Path, "glob", return_value=[renewal.PERMIT, peer]),
              patch.object(renewal, "read_known_file", return_value=({}, json.dumps({
                  "bundleActivationPlanSha256": renewal.BUNDLE}).encode()))):
            with self.assertRaisesRegex(ValueError, "V4_RENEW_MARKER_NOT_EXCLUSIVE"):
                renewal.verify_isolated_marker()

    def test_healthy_permit_outside_window_does_not_request_signature(self):
        sign = Mock()
        permit = {"expiresAt": self.now + 10 * 3600_000}
        with (patch.object(renewal, "snapshot", return_value=({}, {}, {}, permit, {}, {}, self.now + 90_000_000)),
              patch.object(renewal.gate, "_now_ms", return_value=self.now),
              patch.object(renewal, "renewal_lease") as lease, patch.object(renewal, "emit") as emit):
            renewal.renew("123", "a" * 64, "renew-permit", sign)
            self.assertEqual(emit.call_args.args, ("V4_RENEW_NOT_DUE",))
            self.assertFalse(emit.call_args.kwargs["ordersEnabled"])
            sign.assert_not_called()
            lease.assert_not_called()

    def test_partial_write_recovery_only_restores_verified_bytes(self):
        path = renewal.LEASE
        prior = {"mode": 0o600, "gid": 0, "sha256": renewal.gate.sha256(b"prior")}
        files, changes = {path: (prior, b"prior")}, {path: b"verified-successor"}
        with (patch.object(renewal, "root_document", return_value=(prior, b"unrelated")),
              patch.object(renewal, "restore_one") as restore):
            with self.assertRaisesRegex(ValueError, "V4_RENEW_ROLLBACK_CONFLICT"):
                renewal.rollback(files, changes)
            restore.assert_not_called()
        with (patch.object(renewal, "root_document", return_value=(prior, changes[path])),
              patch.object(renewal, "read_known_file", return_value=files[path]), patch.object(renewal, "restore_one") as restore):
            renewal.rollback(files, changes)
            restore.assert_called_once_with(path, b"prior", prior)


if __name__ == "__main__":
    unittest.main()
