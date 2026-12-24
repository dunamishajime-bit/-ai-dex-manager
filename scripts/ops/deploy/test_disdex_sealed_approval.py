import json
import unittest
from unittest.mock import patch
import disdex_sealed_approval as a


class Approval(unittest.TestCase):
    def setUp(self):
        self.plan = "a"*64
        self.doc = json.loads(a.Path("docs/implementation/goal-campaigns", a.BUNDLE_GOAL+".json").read_bytes())
        self.goal = {"status": "APPROVED", "goal": {"fingerprint": self.doc["goalFingerprint"]}}
        self.doc.update(sealedRelease=True, executionPlanSha256=self.plan)
        self.r = dict(status="PREFLIGHT_PASS", planSha256=self.plan, runId="7", authorityUnchanged=True,
                      protectionsVerified=True, ordersSent=0, cancelsSent=0, positionChangesSent=0)

    def test_scope(self):
        a.validate(self.doc, self.plan, self.goal)
        for k in ("kind", "ordersEnabled", "operation", "subject", "scope", "target", "goalFingerprint",
                  "sealedRelease", "executionPlanSha256", "sourceBinding"):
            with self.assertRaises(ValueError):
                a.validate({**self.doc, k: None}, self.plan, self.goal)
        for k in a.GUARDS:
            with self.assertRaises(ValueError):
                a.validate({**self.doc, "safeguards": {**self.doc["safeguards"], k: False}}, self.plan, self.goal)
        with self.assertRaises(ValueError):
            a.validate(self.doc, self.plan, dict(self.goal, goalActiveClaim={"runId":"9"}))

    def test_fail_closed(self):
        for k in self.r:
            with self.assertRaises(ValueError):
                a.receipt(json.dumps({**self.r, k: False}), "preflight", self.plan, "7")
        with self.assertRaises(ValueError):
            a.receipt(json.dumps(self.r), "apply", self.plan, "7")

    @patch.object(a, "bridge")
    @patch.object(a.subprocess, "run")
    def test_preflight(self, ssh, bridge):
        ssh.return_value.stdout = json.dumps(self.r)
        a.dispatch(["ssh"], "preflight", self.plan, "7", "8", "b"*40, "c"*64)
        bridge.assert_not_called()
        self.assertEqual(ssh.call_args.kwargs["input"], b"")

    @patch.object(a, "bridge")
    @patch.object(a.subprocess, "run")
    def test_failure_finishes_claim(self, ssh, bridge):
        bridge.return_value = dict(runId="7", ordersEnabled=True, candidateSha="b"*40,
                                   signedPlanSha256=self.plan, token="fixture")
        ssh.return_value.stdout = json.dumps(self.r)
        with self.assertRaises(ValueError):
            a.dispatch(["ssh"], "apply", self.plan, "7", "8", "b"*40, "c"*64)
        bridge.assert_called_with("finish_goal_release", run_id="7", outcome="failure", final=False)
        self.assertNotIn("fixture", str(ssh.call_args.args))

    def test_stage_validation(self):
        compile(a.BOOT, "bootstrap", "exec")
        with self.assertRaises(SystemExit):
            import sys
            with patch.object(sys, "argv", ["boot", "apply", self.plan, "7", "8", "b"*40, "c"*64]), \
                 patch.object(a.Path, "lstat") as stat:
                stat.return_value.st_mode = 0
                exec(a.BOOT, {})

    @patch.object(a.subprocess, "check_output")
    def test_ci(self, gh):
        run = dict(repository={"full_name": a.REPO}, head_sha="b"*40, head_branch="master",
                   event="workflow_dispatch", path=a.WORKFLOW, status="completed", conclusion="success")
        gh.return_value = json.dumps(run)
        a.github_ci("8", "b"*40, a.WORKFLOW)
        for k in ("head_sha", "head_branch", "event", "path", "status", "conclusion"):
            gh.return_value = json.dumps({**run, k:"other"})
            with self.assertRaises(ValueError):
                a.github_ci("8", "b"*40, a.WORKFLOW)
