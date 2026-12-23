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
        for phase in ("reissue", "restore", v4.ROUND_PHASE):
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


if __name__ == "__main__":
    unittest.main()
