import copy
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import disdex_aster_capacity_joint_approval as joint
from disdex_owner_approval import issue


NOW = 1_790_000_010_000
RUN = "456"
CI = "123"
CANDIDATE = "a" * 40
EXECUTION = "b" * 64
CAMPAIGNS = {joint.BUNDLE_GOAL: "c" * 64, joint.HYPE_GOAL: "d" * 64}
TOKENS = {joint.BUNDLE_GOAL: b"bundle", joint.HYPE_GOAL: b"hype"}


class JointApprovalTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(joint.gate, "root_immutable"))
        self.rows = []
        for goal, charter in joint.CHARTERS.items():
            self.rows.append({
                "id": goal, "goal": charter, "status": "DISPATCHED",
                "ordersEnabled": True, "operation": charter["operation"], "scope": charter["scope"],
                "requestActor": joint.gate.OWNER,
                "createdAt": NOW - 8_000, "approvedAt": NOW - 6_000,
                "goalActiveClaim": {
                    "claimedAt": NOW - 4_000, "runId": RUN, "ciRunId": CI,
                    "candidateSha": CANDIDATE, "planSha256": CAMPAIGNS[goal], "ordersEnabled": True,
                },
            })
        self.rows = copy.deepcopy(self.rows)

    def authorize(self, tokens=TOKENS, *, consume=False):
        return joint.authorize_joint_cutover(
            self.rows, tokens, candidate=CANDIDATE, execution_digest=EXECUTION,
            campaign_digests=CAMPAIGNS, run=RUN, ci=CI, now=NOW, consume=consume,
        )

    def check_signature(self, token, public_key, repo, sha, scope, operator, digest, **options):
        self.assertEqual(sha, CANDIDATE)
        self.assertEqual(digest, EXECUTION)
        self.assertIs(options["orders_enabled"], True)
        if (token, scope) not in ((b"bundle", joint.gate.BUNDLE_SCOPE), (b"hype", "HYPE_TREND_LONG")):
            raise ValueError("approval target mismatch")
        return {"nonce": ("1" if token == b"bundle" else "2") * 32, "issuedAt": NOW // 1_000 - 4}

    def test_checks_both_scoped_signatures_before_consumption(self):
        with patch.object(joint, "verify", side_effect=self.check_signature) as verify:
            result = self.authorize(consume=True)
        self.assertEqual(set(result), set(TOKENS))
        self.assertEqual([call.kwargs.get("nonce_dir") is not None for call in verify.call_args_list],
                         [False, False, True, True])

    def test_rejects_partial_authority_without_consuming_either_token(self):
        with patch.object(joint, "verify", side_effect=self.check_signature) as verify:
            with self.assertRaisesRegex(ValueError, "CAPACITY_JOINT_GOAL_SET_INVALID"):
                self.authorize({joint.BUNDLE_GOAL: TOKENS[joint.BUNDLE_GOAL]})
            self.assertEqual(verify.call_count, 0)
            with self.assertRaisesRegex(ValueError, "approval target mismatch"):
                self.authorize({**TOKENS, joint.HYPE_GOAL: b"bundle"}, consume=True)
        self.assertEqual([call.kwargs.get("nonce_dir") for call in verify.call_args_list], [None, None])

    def test_rejects_the_old_hype_policy_or_another_workflow_run(self):
        self.rows[1]["goal"]["strategyId"] = "H48_TIME_ONLY"
        with self.assertRaisesRegex(ValueError, "CAPACITY_JOINT_GOAL_MISMATCH:HYPE_TREND_LONG"):
            self.authorize()
        self.rows[1]["goal"]["strategyId"] = "H48_R4_RESIDENT_STOP8"
        self.rows[1]["goalActiveClaim"]["runId"] = "567"
        with self.assertRaisesRegex(ValueError, "CAPACITY_JOINT_CLAIM_MISMATCH:HYPE_TREND_LONG"):
            self.authorize()

    def test_rejects_a_stale_hype_claim_and_different_candidate_ci(self):
        claim = self.rows[1]["goalActiveClaim"]
        claim["claimedAt"] = NOW - 300_001
        with self.assertRaisesRegex(ValueError, "CAPACITY_JOINT_CLAIM_STALE:HYPE_TREND_LONG"):
            self.authorize()
        claim["claimedAt"] = NOW - 4_000
        claim["ciRunId"] = "999"
        with self.assertRaisesRegex(ValueError, "CAPACITY_JOINT_CLAIM_MISMATCH:HYPE_TREND_LONG"):
            self.authorize()

    @unittest.skipUnless(os.name == "posix" and shutil.which("openssl"), "Requires Unix OpenSSL")
    def test_signed_claims_cannot_cross_release_plans(self):
        with tempfile.TemporaryDirectory() as temporary:
            key = Path(temporary) / "test-key.pem"
            public = Path(temporary) / "test-public.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)], check=True)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)], check=True)

            def signed(goal, digest):
                return issue(joint.gate.REPO, CANDIDATE, joint.CHARTERS[goal]["scope"], joint.gate.OWNER,
                             key, digest, now=NOW // 1_000 - 4, orders_enabled=True).encode("ascii")

            tokens = {goal: signed(goal, EXECUTION) for goal in joint.CHARTERS}
            with patch.object(joint, "PUBLIC_KEY", public):
                self.assertEqual(set(self.authorize(tokens)), set(tokens))
                with self.assertRaisesRegex(ValueError, "approval target mismatch"):
                    self.authorize({**tokens, joint.HYPE_GOAL: signed(joint.HYPE_GOAL, "e" * 64)})


if __name__ == "__main__":
    unittest.main()
