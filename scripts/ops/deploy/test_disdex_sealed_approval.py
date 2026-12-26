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

class JointContract(unittest.TestCase):
    def probe(self, mode, changes=None, corrupt=False):
        # Run the real bootstrap with a temporary sealed tree and simulated root metadata.
        import os, sys, tempfile, pathlib, stat
        from types import SimpleNamespace
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            base = pathlib.Path(tmp).resolve()
            files = {k:k.encode() for k in a.JOINT_EXECUTOR}
            expected = {k:a.sha(v) for k,v in files.items()}
            for k,v in (changes or {}).items():
                if v is None:
                    del files[k]
                else:
                    files[k]=v
            packet = dict(schema="disdex-sealed-release/v1",preserveAuthority=True,requireBothScopes=True,
                          pairedPlanSha256="c"*64,files={k:a.sha(v) for k,v in files.items()})
            raw=json.dumps(packet).encode()
            plan=a.sha(raw)
            folder=base/plan
            folder.mkdir()
            (folder/"plan.json").write_bytes(raw)
            for k,v in files.items():
                (folder/k).write_bytes(v+(b"!" if corrupt else b""))
            src=a.BOOT.replace('pathlib.Path("/var/lib/disdex/unified-deploy/sealed-releases")', 'test_base')
            src=src.replace(repr(a.JOINT_EXECUTOR),repr(expected))
            stack.enter_context(patch.object(sys,"argv",["boot",mode,plan,"7","8","a"*40,"b"*64,"c"*64,"d"*64]))
            stack.enter_context(patch.object(pathlib.Path,"lstat",return_value=SimpleNamespace(
                st_mode=stat.S_IFDIR|0o700,st_uid=0)))
            original=os.fstat
            def meta(fd):
                return SimpleNamespace(st_mode=stat.S_IFREG|0o400,st_uid=0,st_gid=0,st_nlink=1,st_size=original(fd).st_size)
            stack.enter_context(patch.object(os,"fstat",side_effect=meta))
            for flag in ("O_NOFOLLOW","O_NONBLOCK"):
                if not hasattr(os,flag):stack.enter_context(patch.object(os,flag,0,create=True))
            start=stack.enter_context(patch.object(os,"execve"))
            try:
                exec(src,{"test_base":base})
            except SystemExit as e:
                start.assert_not_called()
                return e.code
            start.assert_called_once()
            return "exec"

    def test_two_required_artifacts(self):
        self.assertEqual(set(a.JOINT_EXECUTOR),{"controller.py","private_transition.py"})
        self.assertEqual(len(set(a.JOINT_EXECUTOR.values())),2)
        for value in a.JOINT_EXECUTOR.values():self.assertRegex(value,r"^[a-f0-9]{64}$")
        for mode in ("inspect-joint","preflight","apply"):
            with self.subTest(mode=mode):
                self.assertEqual(self.probe(mode),0 if mode=="inspect-joint" else "exec")
                for k in a.JOINT_EXECUTOR:
                    for v in (None,b"obsolete"):
                        self.assertEqual(self.probe(mode,{k:v}),1)
                self.assertEqual(self.probe(mode,corrupt=True),1)

    def test_mismatch_precedes_claim(self):
        with patch.object(a,"paired_document",return_value=("id","b"*64)), \
             patch.object(a,"grant_for") as grant, patch.object(a.subprocess,"run") as inspect:
            inspect.return_value.stdout=b""
            with self.assertRaises(ValueError):
                a.paired(["ssh"],"apply","a"*64,"7","8","b"*40,"first,second,"+"c"*64)
            grant.assert_not_called()
            self.assertEqual(inspect.call_args.kwargs["input"],b"")
