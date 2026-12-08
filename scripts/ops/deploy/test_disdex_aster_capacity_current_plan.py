import hashlib
import json
import unittest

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


if __name__ == "__main__":
    unittest.main()
