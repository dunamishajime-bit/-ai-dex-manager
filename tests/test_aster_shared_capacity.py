import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import disdex_aster_shared_capacity as policy


class SharedAsterCapacityTests(unittest.TestCase):
    def test_signed_account_and_protection_use_different_priorities(self):
        root = "https://fapi.asterdex.com"
        self.assertEqual(policy.request_class("GET", root + "/fapi/v3/openOrders", {}), ("RECONCILIATION", 40))
        self.assertEqual(policy.request_class("POST", root + "/fapi/v3/order", {"reduceOnly": True}), ("PROTECTIVE", 1))
        self.assertEqual(policy.request_class("POST", root + "/fapi/v3/order", {}), ("NEW_EXPOSURE", 1))
        self.assertEqual(policy.request_class("GET", root + "/fapi/v1/aggTrades", {"limit": 200}), ("MARKET_DATA", 20))

    def test_cursor_is_paced_and_keeps_protective_headroom(self):
        with TemporaryDirectory() as directory:
            state = Path(directory) / "budget.json"
            with patch.object(policy, "_now_ms", return_value=100_000), patch.object(policy.time, "sleep"):
                for _ in range(20):
                    policy.wait_for_capacity(state, "MARKET_DATA", 1)
                with self.assertRaisesRegex(RuntimeError, "ASTER_GLOBAL_RATE_BUDGET_SATURATED:1050"):
                    policy.wait_for_capacity(state, "MARKET_DATA", 1)
                policy.wait_for_capacity(state, "RECONCILIATION", 40)
                policy.wait_for_capacity(state, "PROTECTIVE", 1)
                self.assertEqual(json.loads(state.read_text())["nextAllowedAt"], 103_050)
                policy.record_venue_cooldown(state, 429, "2")
                self.assertEqual(json.loads(state.read_text())["lastRateLimitStatus"], 429)
                with self.assertRaisesRegex(RuntimeError, "ASTER_GLOBAL_RATE_BUDGET_SATURATED"):
                    policy.wait_for_capacity(state, "PROTECTIVE", 1)

    def test_disabled_switch_leaves_the_current_path(self):
        with TemporaryDirectory() as directory:
            switch = Path(directory) / "missing"
            with patch.object(policy, "SWITCH", switch), patch.dict(policy.os.environ, {
                "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH": str(Path(directory) / "budget.json"),
            }):
                self.assertIsNone(policy.budget_for("https://fapi.asterdex.com/fapi/v3/balance"))
                self.assertIsNone(policy.budget_for("https://another-venue.test/fapi/v3/balance"))


if __name__ == "__main__":
    unittest.main()
