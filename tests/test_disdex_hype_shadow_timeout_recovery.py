import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_hype_shadow_timeout_recovery as recovery


class HypeShadowTimeoutRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.state = {"schema": "disdex-hype-zec-long/v1", "mode": "SHADOW",
                      "runtimeCommitSha": recovery.gate.BUNDLE_SOURCE_SHA, "positions": [],
                      "manualReview": "HYPE_ZEC_RUNNER_FAIL_CLOSED:Aster request timeout after 10000ms",
                      "updatedAt": 80, "lastDecisionTs": 79, "failures": [{"occurredAt": 78}]}

    def test_only_the_read_only_timeout_is_released_and_no_freshness_is_fabricated(self):
        changed = recovery.recover_timeout_review(self.state)
        self.assertEqual(changed, {key: value for key, value in self.state.items() if key != "manualReview"})
        self.assertIn("manualReview", self.state)

    def test_legacy_state_may_omit_empty_positions_but_malformed_storage_is_rejected(self):
        legacy = {key: value for key, value in self.state.items() if key != "positions"}
        repaired = recovery.recover_timeout_review(legacy)
        self.assertNotIn("positions", repaired)
        for invalid in (None, {}, "[]"):
            with self.assertRaises(ValueError):
                recovery.recover_timeout_review({**legacy, "positions": invalid})

    def test_live_state_exposure_or_unexplained_reviews_are_untouched(self):
        for change in ({"mode": "LIVE"}, {"positions": [{}]}, {"pending": {}}, {"position": {}},
                       {"manualReview": "HYPE_ZEC_RUNNER_FAIL_CLOSED:Aster HTTP 502"},
                       {"runtimeCommitSha": "1" * 40}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    recovery.recover_timeout_review({**self.state, **change})

    def test_only_a_new_completed_observation_counts(self):
        state = recovery.recover_timeout_review(self.state)
        self.assertIsNone(recovery.observed_tick(state, 85, 120))
        progressed = {**state, "updatedAt": 105, "lastDecisionTs": 101,
                      "lastDecision": {"reason": "REGIME_SLOPE_NOT_MET"}}
        self.assertEqual(recovery.observed_tick(progressed, 85, 120), 101)
        self.assertIsNone(recovery.observed_tick(progressed, 102, 120))
        self.assertIsNone(recovery.observed_tick({**progressed, "lastDecision": {
            "reason": "HYPE_ZEC_RATE_BUDGET_DEFERRED:ASTER_GLOBAL_RATE_BUDGET_SATURATED",
        }}, 85, 120))
