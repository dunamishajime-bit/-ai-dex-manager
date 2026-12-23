import json
from pathlib import Path
import unittest
import os
import sys
import types

if os.name == "nt":
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

import disdex_v4_protected_q102_peer_recovery as v4


class ProtectedQ102PeerRecoveryTests(unittest.TestCase):
    def test_checked_in_plans_match_both_distinct_authority_phases(self):
        root = Path(__file__).resolve().parents[3] / "docs/implementation/v4-protected-q102-peer"
        for phase in ("reissue", "restore", v4.ROUND_PHASE, v4.RECHECK):
            self.assertEqual(json.loads((root / f"{phase}-plan.json").read_bytes()), v4.expected_plan(phase))
        self.assertFalse(v4.expected_plan("reissue")["ordersEnabled"])
        self.assertTrue(v4.expected_plan("restore")["ordersEnabled"])

    def test_rounding_replaces_the_engine_only_and_keeps_the_prior_order_cycle(self):
        o = v4.overlay_contract(v4.ROUND_PHASE)
        order_cycle = f'BindReadOnlyPaths={o["retained"]}:/current/lib/v12-v4-order-cycle.ts\n'.encode()
        before = f'[Service]\nBindReadOnlyPaths={o["oldSource"]}:{o["target"]}\n'.encode()
        checksum = f'ExecStartPre=/usr/bin/sha256sum --strict --check {o["oldSums"]}\n'.encode()
        module, sums = Path("/new/engine.ts"), Path("/new/sha256sums")
        result = v4.render(before + order_cycle + checksum, module, sums, v4.ROUND_PHASE)
        self.assertIn(order_cycle, result)
        self.assertIn(f'BindReadOnlyPaths={module}:{o["target"]}\n'.encode(), result)
        self.assertNotIn(str(o["oldSource"]).encode(), result)
        plan = v4.expected_plan(v4.ROUND_PHASE)
        self.assertTrue(plan["existingOrderAuthorityOnly"])
        self.assertTrue(plan["ordersEnabled"])
        self.assertEqual(plan["oldLeaseSha256"], v4.ROUND_LEASE_SHA)

    def test_recheck_keeps_the_existing_protected_peer_and_order_cycle(self):
        plan = v4.expected_plan(v4.RECHECK)
        patch = v4.overlay_contract(v4.RECHECK)
        self.assertEqual(plan["bootPlanSha256"], v4.RUNNING_BOOT)
        self.assertEqual(plan["patchSha256"], patch["patchSha"])
        self.assertEqual(plan["predecessorModuleSha256"], v4.ROUND_PATCH_SHA)
        self.assertEqual(plan["orderCycleSha256"], v4.overlay_contract(v4.ROUND_PHASE)["retainedSha"])
        self.assertTrue(all(plan[k] is True for k in ("signedProtectedPeerOnly", "requireV4Flat",
                                                     "requireNoPending", "existingOrderAuthorityOnly")))
        renewal = v4.expected_plan(v4.RENEW)
        self.assertEqual(renewal["bootPlanSha256"], v4.RECHECK_BOOT)
        self.assertEqual(renewal["engineSha256"], plan["patchSha256"])
        self.assertFalse(renewal["ordersEnabled"])
        self.assertFalse(renewal["allowRestart"])

    def test_reissue_preserves_scope_and_stays_within_certificate(self):
        old = {"approvedAt": 1000, "expiresAt": 2000, "ordersEnabled": False,
               "approvalNonceDigest": "previous", "approvedSha": v4.SHA, "scopedHold": {"digest": "exact"}}
        token = {"ordersEnabled": False, "nonce": "abc", "issuedAt": 2040, "expiresAt": 2340}
        next_lease = v4.reissue_document(old, token, 2050, 3000, "binding")
        self.assertEqual(next_lease["expiresAt"], 3000)
        self.assertEqual(next_lease["approvedSha"], v4.SHA)
        self.assertEqual(next_lease["scopedHold"], old["scopedHold"])
        self.assertFalse(next_lease["ordersEnabled"])
        self.assertEqual(next_lease["planSha256"], "binding")
        for prior, signed in (({**old, "expiresAt": 2100}, token), (old, {**token, "ordersEnabled": True})):
            with self.assertRaisesRegex(ValueError, "V4_Q102_REISSUE_REQUIRES"):
                v4.reissue_document(prior, signed, 2050, 3000, "binding")
        with self.assertRaisesRegex(ValueError, "V4_Q102_CERTIFICATE_WINDOW"):
            v4.reissue_document(old, token, 2050, 2100, "binding")

    def test_render_only_replaces_v4_runner_mount_and_preserves_peer(self):
        old_source = v4.OLD_DIR / (v4.NAME + ".src")
        old = (f"[Service]\nBindReadOnlyPaths={v4.PEER}:/peer.ts\n"
               f"BindReadOnlyPaths={old_source}:{v4.TARGET}\n"
               f'ExecStartPre=/usr/bin/sha256sum --strict --check {v4.OLD_DIR / "sha256sums"}\n').encode()
        module, sums = Path("/new/runner.ts"), Path("/new/sha256sums")
        result = v4.render(old, module, sums)
        self.assertIn(f"BindReadOnlyPaths={v4.PEER}:/peer.ts\n".encode(), result)
        self.assertIn(f"BindReadOnlyPaths={module}:{v4.TARGET}\n".encode(), result)
        self.assertNotIn(str(old_source).encode(), result)
        with self.assertRaisesRegex(ValueError, "V4_Q102_DROPIN_ANCHOR_MISMATCH"):
            v4.render(old + old, Path("/new/runner.ts"), Path("/new/sha256sums"))


class ProtectedRenewalTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from contextlib import ExitStack
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        def stub(obj, key, value=None):
            return self.stack.enter_context(patch.object(obj, key, return_value=value))
        self.now = 100000
        self.args = SimpleNamespace(mode="apply", phase=v4.RENEW, run="123")
        self.old = dict(approvedAt=20000, expiresAt=101000, approvalNonceDigest="prior",
                        ordersEnabled=False, scopedHold=dict(runnerPlanSha256=v4.CHILD, bundlePlanSha256=v4.BUNDLE))
        self.token = dict(ordersEnabled=False, nonce="unique", issuedAt=self.now, expiresAt=self.now+300)
        stub(v4.boot, "now", self.now*1000)
        self.previous = ({"sha256": v4.ROUND_LEASE_SHA}, b"old")
        self.disk = self.previous
        stub(v4, "lease_and_certificate", (self.previous, self.old, 300000))
        stub(v4, "check_commit")
        self.identity = stub(v4, "running_identity", {v4.SCOPE: ("active", "running", "42")})
        stub(v4, "check_live_authority")
        stub(v4.gate, "_wait_for_live_dd_observer")
        stub(v4.gate, "_validate_live_dd_observer")
        self.pending = stub(v4, "pending_current")
        stub(v4, "v4_local_digest", "flat")
        self.proof = ("symbol", 100, "exact-ids", 0, "NEW")
        self.signed = stub(v4.q102, "account_proof", (self.proof, "state"))
        self.lease = self.stack.enter_context(patch.object(v4, "account_lease"))
        from disdex_aster_capacity_account_lease import LeaseSession
        from unittest.mock import MagicMock
        self.lease.return_value.__enter__.return_value = MagicMock(spec=LeaseSession)
        self.authorize = stub(v4, "authorize", self.token)
        self.stack.enter_context(patch.object(v4, "BACKUPS"))
        stub(v4.gate, "trusted_dir")
        stub(v4, "capture_known_files")
        stub(v4, "read_known_file").side_effect = lambda path, uid: self.disk
        def write(path, raw, meta):
            self.assertEqual(path, v4.LEASE)
            self.disk = self.previous if raw == b"old" else ({"sha256": v4.gate.sha256(raw)}, raw)
        self.write = stub(v4, "restore_one")
        self.write.side_effect = write
        self.collect = stub(v4, "refresh")
        self.restart = stub(v4, "restore_runtime")

    def invoke(self):
        return v4.execute(self.args, {}, b"", b"", "plan")

    def test_orderless_plan_and_exact_time_bounds(self):
        plan = v4.expected_plan(v4.RENEW)
        path = Path(__file__).resolve().parents[3] / "docs/implementation/v4-protected-q102-peer/renew-evidence-plan.json"
        self.assertEqual(json.loads(path.read_bytes()), plan)
        self.assertFalse(plan["allowRestart"] or plan["ordersEnabled"])
        for delta in (120, 0, -1, 32401):
            with self.assertRaisesRegex(ValueError, "OUTSIDE_VALID_WINDOW"):
                v4.renewal_document(dict(self.old, expiresAt=self.now+delta), self.token, self.now, 300000, "plan")
        for delta in (121, 32400):
            prior = dict(self.old, approvedAt=self.now-100, expiresAt=self.now+delta)
            self.assertEqual(v4.renewal_document(prior, self.token, self.now, 150000, "plan")["expiresAt"], 150000)
        for change in ({"ordersEnabled": True}, {"expiresAt": self.now}, {"issuedAt": self.now+1}):
            with self.assertRaisesRegex(ValueError, "TOKEN_INVALID"):
                v4.renewal_document(self.old, dict(self.token, **change), self.now, 300000, "plan")
        for limit, old in ((101000, self.old), (300000, dict(self.old, approvalNonceDigest=v4.gate.sha256(b"unique")))):
            with self.assertRaisesRegex(ValueError, "NONCE_INVALID"):
                v4.renewal_document(old, self.token, self.now, limit, "plan")

    def test_early_inspection_no_claim_or_write(self):
        self.args.mode = "preflight"
        self.old.update(approvedAt=90000, expiresAt=140000)
        self.assertFalse(self.invoke()["windowOpen"])
        self.args.mode = "apply"
        with self.assertRaisesRegex(ValueError, "OUTSIDE_VALID_WINDOW"):
            self.invoke()
        self.authorize.assert_not_called()
        self.write.assert_not_called()

    def test_only_lease_changes_signed_protection_checked_three_times(self):
        result = self.invoke()
        self.assertEqual(result["status"], "V4_Q102_TIME37_RENEWED")
        new = json.loads(self.disk[1])
        self.assertEqual(new["expiresAt"], self.now + 86400)
        self.assertFalse(new["ordersEnabled"])
        self.assertEqual(new["scopedHold"], self.old["scopedHold"])
        self.assertEqual(self.signed.call_count, 3)
        self.write.assert_called_once()
        self.collect.assert_called_once_with(new)
        self.restart.assert_not_called()
        self.assertEqual(self.lease.return_value.__enter__.return_value.release.call_count, 2)

    def test_partial_stop_does_not_claim(self):
        self.signed.return_value = ((*self.proof[:-2], 1, "PARTIALLY_FILLED"), "state")
        with self.assertRaisesRegex(ValueError, "TRANSITION"):
            self.invoke()
        self.authorize.assert_not_called()
        self.write.assert_not_called()

    def test_stale_pending_does_not_claim(self):
        self.pending.side_effect = ValueError("stale")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.invoke()
        self.authorize.assert_not_called()
        self.write.assert_not_called()

    def test_pid_changed(self):
        self.identity.side_effect = [self.identity.return_value, {}]
        with self.assertRaisesRegex(ValueError, "IDENTITY_CHANGED"):
            self.invoke()
        self.write.assert_not_called()

    def test_stop_changed_before_write(self):
        self.signed.side_effect = [self.signed.return_value, (("symbol", 100, "different", 0, "NEW"), "state")]
        with self.assertRaisesRegex(ValueError, "EXPOSURE_OR_LEASE"):
            self.invoke()
        self.write.assert_not_called()

    def test_stop_disappeared_after_write_restores_only_lease(self):
        self.signed.side_effect = [self.signed.return_value]*2 + [ValueError("missing")]
        with self.assertRaisesRegex(ValueError, "missing"):
            self.invoke()
        self.assertEqual(self.disk, self.previous)
        self.collect.assert_called_with(self.old)
        self.restart.assert_not_called()

    def test_failed_collector_restores_old_lease(self):
        self.collect.side_effect = [ValueError("refresh failed"), None]
        with self.assertRaisesRegex(ValueError, "refresh failed"):
            self.invoke()
        self.assertEqual(self.disk, self.previous)
        self.collect.assert_called_with(self.old)

    def test_rollback_cannot_clobber_another_lease(self):
        def race(proposed):
            self.disk = ({}, b"other")
            raise ValueError("conflict")
        self.collect.side_effect = race
        with self.assertRaisesRegex(ValueError, "ROLLBACK_CONFLICT"):
            self.invoke()
        self.assertEqual(self.disk[1], b"other")


if __name__ == "__main__":
    unittest.main()
