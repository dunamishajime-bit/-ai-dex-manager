import unittest
from pathlib import Path


WORKFLOW = Path(".github/workflows/disdex-stable4-runner-bundle-order-enable.yml").read_text(encoding="utf-8")


class Stable4RunnerBundleWorkflowTests(unittest.TestCase):
    def test_workflow_is_master_owner_environment_bound(self):
        self.assertIn("github.ref == 'refs/heads/master'", WORKFLOW)
        self.assertIn("github.actor == 'dunamishajime-bit'", WORKFLOW)
        self.assertIn("name: disdex-production", WORKFLOW)

    def test_workflow_redeems_bundle_and_checks_six_receipts(self):
        self.assertIn("STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE", WORKFLOW)
        self.assertIn("STABLE4_SCOPED_RUNNERS", WORKFLOW)
        self.assertIn("BUNDLE_RUNNERS=6", WORKFLOW)
        self.assertIn("len(result.get('runners') or []) == 6", WORKFLOW)
        self.assertIn("GLOBAL_HOLD_REMAINS_ACTIVE=TRUE", WORKFLOW)
        self.assertIn("TRADING_MUTATIONS=0", WORKFLOW)
        self.assertNotIn("HYPE_TREND_LONG", WORKFLOW)
        self.assertNotIn("ALL_RUNNERS_ORDER_ENABLE", WORKFLOW)

    def test_readiness_preflight_happens_before_approval_redeem(self):
        """A failed Runner preflight must not consume a one-time Owner approval."""
        preflight = WORKFLOW.index("--bundle-readiness-preflight")
        redeem = WORKFLOW.index("Redeem one exact bundle Owner approval through official HP bridge")
        self.assertLess(preflight, redeem)
        self.assertIn("RUNNER_READINESS_PREFLIGHT", WORKFLOW)
        self.assertIn("/usr/bin/python3 -B '$stage/disdex_runner_scoped_order_enable.py' --bundle-readiness-preflight", WORKFLOW)
        self.assertLess(WORKFLOW.index("directly for this read-only check"), redeem)

    def test_stale_permits_are_retired_only_through_root_before_bundle_preflight(self):
        retirement = WORKFLOW.index("--bundle-retire-legacy")
        preflight = WORKFLOW.index("--bundle-preflight-readonly")
        execute = WORKFLOW.index("--bundle-execute")
        self.assertLess(retirement, preflight)
        self.assertLess(preflight, execute)
        self.assertIn("LEGACY_ORDER_ENABLE_RETIREMENT=PASS", WORKFLOW)
        self.assertIn("TRADING_MUTATIONS=0", WORKFLOW)

    def test_workflow_does_not_reuse_stale_bundle_identity(self):
        # The previous bundle was tied to a retired release and an old plan.
        # A new candidate must be bound to the exact master dispatch SHA and
        # the checked-in manifest hash before any approval can be redeemed.
        self.assertNotIn("4786f600ae7bf86ffca948f1412956a9113cb20d", WORKFLOW)
        self.assertNotIn("678428fdd874ce0bfe1f10f31dfec3f6fde0a027931082a195404c9c462dfbf1", WORKFLOW)
        self.assertIn('body[\'sourceSha\'] == source', WORKFLOW)
        self.assertIn('[[ "$SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]]', WORKFLOW)
        self.assertIn('[[ "$PLAN_SHA256" =~ ^[0-9a-f]{64}$ ]]', WORKFLOW)


    def test_workflow_requires_post_activation_three_cycle_stability_audit(self):
        self.assertIn("postActivationCycles", WORKFLOW)
        self.assertIn("POST_ACTIVATION_STABILITY=PASS", WORKFLOW)
        self.assertIn("postActivationCycles == 3", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
