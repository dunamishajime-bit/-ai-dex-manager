import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_companion_dd as dd


class V4CompanionDdTests(unittest.TestCase):
    def test_unsigned_or_order_enabled_plan_cannot_bind_dd(self):
        plan = {
            "schema": "disdex-v4-scoped-hold-issuance-plan/v1",
            "ordersEnabled": False,
            "sourceSha": "a" * 40,
            "scopedHold": {"killSwitchSha256": "b" * 64},
        }
        for attempted in ({**plan, "ordersEnabled": True}, {**plan, "sourceSha": "c" * 40}):
            with self.assertRaisesRegex(ValueError, "V4_DD_PLAN_IDENTITY_INVALID"):
                dd.validate_plan(json.dumps(attempted).encode(), "a" * 40)
        self.assertEqual(dd.validate_plan(json.dumps(plan).encode(), "a" * 40), "b" * 64)

    def test_wrong_signature_and_changed_hold_cannot_write_binding(self):
        for stale_hold in (True, False):
            with patch.object(dd, "verify", side_effect=None if stale_hold else ValueError("signature")) as verify, \
                 patch.object(dd, "read_current_hold_digest", return_value="9" * 64), \
                 patch.object(dd, "bind_live_dd_source") as bind:
                plan = json.dumps({"schema": "disdex-v4-scoped-hold-issuance-plan/v1", "ordersEnabled": False,
                                   "sourceSha": "a" * 40, "scopedHold": {"killSwitchSha256": "8" * 64}}).encode()
                with self.assertRaises(ValueError):
                    dd.bind_verified(plan, "a" * 40, "b" * 40, "8f987580-4c83-4838-b18f-92c4c2f256bf", "fixture")
                self.assertFalse(verify.call_args.kwargs["orders_enabled"])
                bind.assert_not_called()

    def test_signed_exact_no_order_claim_only_binds_v4(self):
        raw = json.dumps({"schema": "disdex-v4-scoped-hold-issuance-plan/v1", "ordersEnabled": False,
                          "sourceSha": "a" * 40, "scopedHold": {"killSwitchSha256": "8" * 64}}).encode()
        goal = "8f987580-4c83-4838-b18f-92c4c2f256bf"
        with patch.object(dd, "verify") as verify, patch.object(dd, "read_current_hold_digest", return_value="8" * 64), \
             patch.object(dd, "bind_live_dd_source", return_value={"status": "DD_SOURCE_BINDING_CREATED"}) as bind:
            result = dd.bind_verified(raw, "a" * 40, "b" * 40, goal, "fixture", "FULL_PROJECT")
        bind.assert_called_once_with("a" * 40, "V4", goal)
        self.assertEqual(verify.call_args.args[3], "b" * 40)
        self.assertEqual(verify.call_args.args[4], "FULL_PROJECT")
        self.assertFalse(verify.call_args.kwargs["orders_enabled"])
        self.assertEqual(result["status"], "DD_SOURCE_BINDING_CREATED")
