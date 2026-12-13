import sys
from pathlib import Path
import types
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4))

import disdex_v4_budget_repair_action as action


class V4OwnerBridgeRetryTests(unittest.TestCase):
    def setUp(self):
        self.request = {"ci_run_id": "13", "target_sha": "a" * 40, "plan_sha256": "b" * 64,
                        "execution_plan_sha256": "c" * 64, "run_id": "14", "orders_enabled": True}
        self.charter = {"scope": "STABLE4_SCOPED_RUNNERS"}
        self.claim = {"runId": "14", "candidateSha": "a" * 40, "planSha256": "b" * 64,
                      "ciRunId": "13", "ordersEnabled": True}
        self.transient = ValueError("V4_REPAIR_BRIDGE_GOAL_GITHUB_ATTESTATION_UNAVAILABLE")

    def test_refresh_repeats_only_the_same_verified_request(self):
        snapshot = {"approval": {"status": "DISPATCHED", "goal": self.charter, "goalActiveClaim": self.claim}}
        response = {"token": "fresh"}
        bridge = Mock(side_effect=[self.transient, snapshot, response])
        pause = Mock()
        self.assertIs(action.claim_with_verified_retry(bridge, self.request, self.charter,
                                                       already_claimed=True, pause=pause), response)
        self.assertEqual(bridge.call_args_list, [call("claim_goal_release", **self.request), call("get_goal_status"),
                                                call("claim_goal_release", **self.request)])
        pause.assert_called_once_with(2)

    def test_changed_active_claim_and_other_errors_never_retry(self):
        snapshot = {"approval": {"status": "DISPATCHED", "goal": self.charter,
                                 "goalActiveClaim": {**self.claim, "runId": "other"}}}
        bridge = Mock(side_effect=[self.transient, snapshot])
        pause = Mock()
        with self.assertRaisesRegex(ValueError, "OWNER_GOAL_CHANGED_DURING_ATTESTATION"):
            action.claim_with_verified_retry(bridge, self.request, self.charter, already_claimed=True, pause=pause)
        self.assertEqual(bridge.call_count, 2)
        pause.assert_not_called()
        bridge = Mock(side_effect=ValueError("V4_REPAIR_BRIDGE_GOAL_PLAN_SHA_MISMATCH"))
        with self.assertRaisesRegex(ValueError, "GOAL_PLAN_SHA_MISMATCH"):
            action.claim_with_verified_retry(bridge, self.request, self.charter, already_claimed=True, pause=pause)
        bridge.assert_called_once()

    def test_first_claim_rechecks_owner_between_bounded_retries(self):
        approved = {"approval": {"status": "APPROVED", "goal": self.charter, "goalActiveClaim": None}}
        response = {"token": "fresh"}
        bridge = Mock(side_effect=[self.transient, approved, self.transient, approved,
                                   self.transient, approved, response])
        pause = Mock()
        self.assertIs(action.claim_with_verified_retry(bridge, self.request, self.charter,
                                                       already_claimed=False, pause=pause), response)
        self.assertEqual(pause.call_args_list, [call(2), call(12), call(30)])
        self.assertEqual(bridge.call_args_list, [call("claim_goal_release", **self.request), call("get_goal_status")] * 3
                         + [call("claim_goal_release", **self.request)])

    def test_signature_failure_does_not_launch_root(self):
        with patch.object(action.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(ValueError, "GITHUB_ATTESTATION_UNAVAILABLE"):
                action.run_root(["ssh"], "execute", Mock(side_effect=self.transient))
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
