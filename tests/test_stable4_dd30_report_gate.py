import unittest

from scripts.research.stable4_dd30_report_gate import validate_report


PERIOD = {"start": "2025-10-01T00:00:00Z", "endExclusive": "2026-10-01T00:00:00Z"}


class Stable4Dd30ReportGateTest(unittest.TestCase):
    def test_annual_proxy_report_is_review_only(self):
        result = validate_report({"schema": "stable4-dd30-annual-report/v1", "period": PERIOD, "orderAuthority": False, "fullNativeSevenRunnerBt": False, "officialMtmCertified": False, "releaseRecommended": False, "blockers": ["DD30_OVERSHOOT_OBSERVED"]}, "annual")
        self.assertEqual(result["status"], "REVIEW_ONLY")
        self.assertIn("DD30_OVERSHOOT_OBSERVED", result["blockers"])

    def test_synthetic_calculation_pass_does_not_certify_risk(self):
        result = validate_report({"schema": "stable4-dd30-synthetic-report/v1", "period": PERIOD, "orderAuthority": False, "fullNativeSevenRunnerBt": False, "officialMtmCertified": False, "releaseRecommended": False, "blockers": ["SYNTHETIC_RISK_TARGET_NOT_CERTIFIED"]}, "synthetic")
        self.assertFalse(result["releaseRecommended"])
        self.assertFalse(result["orderAuthority"])


if __name__ == "__main__":
    unittest.main()


