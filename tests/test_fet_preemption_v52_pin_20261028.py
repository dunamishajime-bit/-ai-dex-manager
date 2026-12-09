#!/usr/bin/env python3
"""FET audit SHA-independent V52 pin negative-case contract tests."""
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "scripts/ops/root/disdex-fet-preemption-readiness-guard.py"
spec = importlib.util.spec_from_file_location("fet_preemption_guard", SOURCE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

SHA = "7688ed7c93a1918d8b44837339b7da5584a868f5"


class PinnedV52AuditTests(unittest.TestCase):
    def test_absent_pin_fails_closed(self):
        reason = guard.validate_v52_contract(
            None, {}, 1_793_573_600_000, 1, "/tmp", SHA, True
        )
        self.assertEqual(reason, "FET_PREEMPTION_V52_PIN_MISSING")

    def test_invalid_pin_fails_closed(self):
        invalid = {
            "sha": "bad",
            "releaseRoot": "/tmp/invalid",
            "serviceUnit": "invalid.service",
            "evidenceMode": "legacy",
        }
        reason = guard.validate_v52_contract(
            invalid, {}, 1_793_573_600_000, 1, "/tmp/invalid", SHA, True
        )
        self.assertEqual(reason, "FET_PREEMPTION_V52_PIN_INVALID")

    def test_fet_approval_and_config_remain_required(self):
        valid = {"DISDEX_RUNTIME_COMMIT_SHA": SHA, "FET_BRK48_CORE_PREEMPTION_READY": "true"}
        self.assertEqual(guard.evaluate(SHA, True, valid, "true")["status"], "HEALTHY")
        self.assertEqual(guard.evaluate(SHA, False, valid, "true")["status"], "BLOCKED")
        self.assertEqual(guard.evaluate(SHA, True, valid, "false")["status"], "BLOCKED")
        self.assertEqual(guard.evaluate(SHA, True, {"DISDEX_RUNTIME_COMMIT_SHA": "different", "FET_BRK48_CORE_PREEMPTION_READY": "true"}, "true")["status"], "BLOCKED")

    def test_processing_only_tick_uses_the_independent_v52_authority(self):
        now = 1_796_834_000_000
        unit = f"disdex-v52-aster-only@{SHA}.service"
        bundle = "b" * 64
        plan_digest = "a" * 64
        encode = lambda obj: json.dumps(obj, sort_keys=True).encode()
        hold = encode({"active": True, "action": "HOLD_PROTECTED", "scope": "GLOBAL"})
        hold_hash = hashlib.sha256(hold).hexdigest()
        permit_path = guard.PERMIT_ROOT / "V52" / (SHA + ".order-enable.json")
        marker_path = guard.PERMIT_ROOT / "bundles" / (bundle + ".active.json")
        permit = encode({"schema": "disdex-runner-scoped-order-permit/v2", "approvedSha": SHA,
                         "runner": "V52", "scope": "V52", "operation": "V52_SCOPED_ORDER_ENABLE",
                         "killSwitchSha256": hold_hash, "ordersEnabled": True, "expiresAt": now + 60_000,
                         "bundleActivationPlanSha256": bundle, "approvalId": "test-approval",
                         "planSha256": plan_digest})
        marker = encode({"schema": "disdex-runner-bundle-activation/v1",
                         "scope": "STABLE4_SCOPED_RUNNERS", "active": True, "executionPlanSha256": bundle,
                         "killSwitchSha256": hold_hash, "approvalId": "test-approval", "expiresAt": now + 60_000,
                         "runners": [{"runner": "V52", "sourceSha": SHA, "planSha256": plan_digest}]})
        boot = encode({"schema": "disdex-pinned-boot-restore/v1", "holdSha256": hold_hash,
                       "runners": [{"scope": "V52", "sha": SHA, "unit": unit, "artifacts": [
                           [p.as_posix(), hashlib.sha256(b).hexdigest()]
                           for p, b in [(permit_path, permit), (marker_path, marker)]
                       ]}]})
        files = {guard.BOOT_PLAN: boot, guard.HOLD_PATH: hold, permit_path: permit, marker_path: marker}
        row = {"sourceSha": SHA, "serviceUnit": unit, "runnerReportsNewOrdersAllowed": False}
        with patch.object(guard, "trusted_authority_bytes", side_effect=lambda path, **_: files[path]):
            self.assertTrue(guard.v52_order_authority_is_current(row, now))
            self.assertFalse(guard.v52_order_authority_is_current(row, now + 60_000))
            self.assertFalse(guard.v52_order_authority_is_current({**row, "sourceSha": "c" * 40}, now))
            files[marker_path] = marker + b" "
            with self.assertRaisesRegex(ValueError, "authority-digest-mismatch"):
                guard.v52_order_authority_is_current(row, now)

    def test_no_trade_side_effects_declared(self):
        text = SOURCE.read_text()
        self.assertIn("mode.add_argument", text)
        self.assertIn("--audit", text)
        self.assertIn("--prestart", text)
        self.assertNotIn('submitOrder(', text)
        self.assertNotIn('cancelOrder(', text)


if __name__ == "__main__":
    unittest.main()
