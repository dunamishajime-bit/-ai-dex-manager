import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import disdex_v52_aster_only_live_engine as live


class V52Stable4CapitalSourceTests(unittest.TestCase):
    def setUp(self):
        self.clock = 1_000_000
        self.engine = object.__new__(live.V52AsterOnlyEngine)
        self.engine.live = True
        self.engine.minimum_reserve_usd = 5.0
        self.engine.safety_reserve_pct = 10.0
        self.engine.minimum_entry_usd = 5.0
        self.engine.max_daily_loss_pct = 3.5
        self.engine.state = {}
        self.engine.save = Mock()
        self.engine.v96_state_path = Mock(side_effect=PermissionError("retired V96 state"))
        self.engine.aster = SimpleNamespace(
            balances=Mock(return_value=[
                {"asset": "USDF", "balance": "9000"},
                {"asset": "USDT", "balance": "100"},
            ]),
            positions=Mock(return_value=[
                {"symbol": "BTCUSDT", "positionAmt": "0.25", "unRealizedProfit": "4", "markPrice": "20"},
                {"symbol": "NVDAUSDT", "positionAmt": "0", "unRealizedProfit": "0"},
            ]),
        )
        self.addCleanup(patch.stopall)
        patch.dict("os.environ", {
            "DISDEX_STABLE4_DD_PREORDER_REQUIRED": "true",
            "DISDEX_STABLE4_DD_RUNNER": "V52",
            "DISDEX_V52_STRATEGY_CAPITAL_USD": "0",
        }).start()
        patch.object(live.base, "now_ms", side_effect=lambda: self.clock).start()

    def test_scoped_daily_loss_recovers_with_signed_usdt_and_no_v96_file(self):
        self.engine.state["v52StrategyDailyLossLatch"] = {
            "utcDay": "1970-01-01", "tripped": True, "failClosed": True,
        }
        self.assertFalse(self.engine.v96_requires_margin())
        self.assertFalse(self.engine.enforce_daily_loss())
        latch = self.engine.state["v52StrategyDailyLossLatch"]
        self.assertAlmostEqual(latch["strategyStartCapitalUsd"], 88.6)
        self.assertAlmostEqual(latch["lossLimitUsd"], 88.6 * 0.035)
        self.assertEqual(latch["resetReason"], "FAIL_CLOSED_DATA_RECOVERED")
        self.engine.v96_state_path.assert_not_called()

    def test_capital_snapshot_expiry_keeps_a_failed_read_fail_closed(self):
        self.assertAlmostEqual(self.engine.excess_margin_usd(), 88.6)
        self.engine.aster.balances.side_effect = RuntimeError("signed read unavailable")
        self.clock += live.V52_CAPITAL_MAX_AGE_MS - 1
        self.assertAlmostEqual(self.engine.excess_margin_usd(), 88.6)
        self.engine.aster.balances.assert_called_once()
        self.clock += 1
        self.assertTrue(self.engine.enforce_daily_loss())
        self.assertTrue(self.engine.state["v52StrategyDailyLossLatch"]["failClosed"])

    def test_missing_usdt_prevents_a_daily_loss_recovery(self):
        self.engine.aster.balances.return_value = [{"asset": "USDF", "balance": "100"}]
        self.assertTrue(self.engine.enforce_daily_loss())
        self.assertTrue(self.engine.state["v52StrategyDailyLossLatch"]["failClosed"])

    def test_legacy_runner_still_checks_its_own_margin_state(self):
        with patch.dict("os.environ", {"DISDEX_STABLE4_DD_PREORDER_REQUIRED": "false"}):
            with self.assertRaises(PermissionError):
                self.engine.v96_requires_margin()


if __name__ == "__main__":
    unittest.main()
