import hashlib
import json
import unittest
from unittest.mock import patch

import disdex_aster_capacity_current_plan as repair


class CurrentPlanTests(unittest.TestCase):
    def setUp(self):
        self.old = {"schema": "disdex-unified-deployment-plan/v2", "ordersEnabled": False,
                    "runners": {"V12_V4": "a" * 40, "MARGIN_GUARD": "b" * 40},
                    "releaseRoots": {"runners": "/home/deploy/disdex-trading/releases"}}
        self.raw = json.dumps(self.old).encode()
        self.prior = hashlib.sha256(self.raw).hexdigest()
        self.target = {**self.old["runners"], "V12_V4": "c" * 40}

    def test_rebinds_only_the_runner_map_and_is_idempotent(self):
        after = repair.rebind(self.raw, self.target, self.prior)
        self.assertEqual(json.loads(after), {**self.old, "runners": self.target})
        self.assertEqual(repair.rebind(after, self.target, self.prior), after)

    def test_refuses_unknown_predecessor_or_scope(self):
        for raw, target in ((self.raw + b" ", self.target),
                            (self.raw, {"V12_V4": "c" * 40}),
                            (self.raw, {**self.target, "MARGIN_GUARD": "bad"})):
            with self.subTest(raw=raw, target=target), self.assertRaises(RuntimeError):
                repair.rebind(raw, target, self.prior)

    def test_refuses_authority_change(self):
        raw = json.dumps({**self.old, "ordersEnabled": True}).encode()
        with self.assertRaises(RuntimeError):
            repair.rebind(raw, self.target, hashlib.sha256(raw).hexdigest())

    def test_allows_a_safely_stopped_v4_to_repair_its_pending_dependency(self):
        running = {"ActiveState": "active", "SubState": "running", "MainPID": "42"}
        stopped = {"ActiveState": "failed", "SubState": "failed", "MainPID": "0"}
        repair.verify_recovery_states({"V12_V4": stopped, "V52": running})
        for states in ({"V12_V4": running, "V52": stopped},
                       {"V12_V4": {**stopped, "MainPID": "99"}, "V52": running}):
            with self.subTest(states=states), self.assertRaises(RuntimeError):
                repair.verify_recovery_states(states)

    def test_hype_renewal_can_change_only_its_bound_permit_digest(self):
        obj = {"holdSha256": "a" * 64, "runners": [
            {"scope": "HYPE_TREND_LONG", "artifacts": [["/exact/hype.order-enable.json", repair.ORIGINAL_HYPE_PERMIT]]},
        ]}
        original = repair.gate.canonical(obj)
        with patch.object(repair, "SUCCESSOR_BOOT", repair.gate.sha256(original)):
            self.assertTrue(repair.committed_boot_identity(original))
            obj["runners"][0]["artifacts"][0][1] = "b" * 64
            self.assertTrue(repair.committed_boot_identity(repair.gate.canonical(obj)))
            obj["holdSha256"] = "c" * 64
            self.assertFalse(repair.committed_boot_identity(repair.gate.canonical(obj)))


if __name__ == "__main__":
    unittest.main()
