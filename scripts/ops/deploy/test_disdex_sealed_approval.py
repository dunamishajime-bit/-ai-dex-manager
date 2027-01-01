import json
import unittest
from unittest.mock import patch, Mock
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

    def test_bounded_stage_requires_distinct_verified_run(self):
        record=dict(boundedPhase="certificate",ordersEnabled=False,orderPermitIssued=False,
                    runnerSwitchPerformed=False,certificateRun="7",certificateVerified=True,certificateSha256="a"*64)
        a.verify_bounded_stage(record,"certificate","apply","7")
        for k in ("ordersEnabled","orderPermitIssued","runnerSwitchPerformed"):
            with patch.dict(record,{k:True}),self.assertRaises(ValueError):
                a.verify_bounded_stage(record,"certificate","apply","7")
        record["boundedPhase"]="activate"
        for mode in ("preflight","apply"):
            with self.assertRaises(ValueError):a.verify_bounded_stage(record,"activate",mode,"7")
            a.verify_bounded_stage(record,"activate",mode,"8")
            with patch.dict(record,certificateVerified=False),self.assertRaises(ValueError):
                a.verify_bounded_stage(record,"activate",mode,"8")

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

class Maintenance(unittest.TestCase):
    def setUp(self):
        self.gid = "01234567-1234-1234-1234-123456789abc"
        self.plan = "a"*64
        self.goal = dict(kind="RENEW_EXISTING_AUTHORITY",operation="V4_TIME37_LEASE_RENEWAL",scope="V12_V4",subject="V12_V4",strategyId="sealed-"+"1"*64,
                         target=a.DEPLOYMENT_TARGET,ordersEnabled=True,fingerprint="f"*64)
        self.doc = dict(self.goal, schema="disdex-owner-purpose-release/v1",maintenanceOnly=True,noRestart=True,preserveCumulativeDd=True,preserveGlobalHold=True,onlyBeforeExpiry=True,maintenanceUntil="2027-06-13T03:00:00Z",
                        sealedRelease=True,independentCertification=True,preserveAuthority=True,
                        sourceBinding="GITHUB_RUN_HEAD_SHA",executionPlanSha256=self.plan,
                        maintenanceExecutorSha256="e"*64,goalFingerprint="f"*64,
                        safeguards=dict.fromkeys(a.GUARDS,True),ordersEnabled=False)
        self.row = dict(id=self.gid,goal=self.goal,status="APPROVED",approvedAt=1,planSha256="f"*64)

    def validate(self):
        with patch.object(a.Path,"read_bytes",return_value=json.dumps(self.doc).encode()), \
             patch.object(a,"bridge",return_value={"approval": self.row}):
            return a.maintenance_document(self.gid,self.plan)

    def test_reject_drift(self):
        self.assertIs(self.validate()[1],False)
        for k in ["maintenanceOnly","preserveAuthority","independentCertification","sealedRelease",
                  "executionPlanSha256","scope","operation","goalFingerprint","maintenanceExecutorSha256"]:
            with patch.dict(self.doc,{k:"wrong"}), self.assertRaises(ValueError):
                self.validate()
        with patch.dict(self.row,{"goalActiveClaim":{"runId":"7"}}), self.assertRaises(ValueError):
            self.validate()
        with patch.dict(self.goal,{"ordersEnabled":False}),patch.dict(self.doc,{"ordersEnabled":True}),self.assertRaises(ValueError):
            self.validate()

    def test_recovery_consumes_goal_only_after_verified(self):
        item,enabled,ex=self.validate()
        grant=dict(goalId=self.gid,goalFingerprint=item[3],planSha256=item[1],signedPlanSha256=self.plan,
                   candidateSha="b"*40,ciRunId="8",runId="7",ordersEnabled=False,token="mock")
        for complete in (False,True):
            state={"state":"unclaimed"}
            with patch.object(a,"bridge",return_value=grant) as bridge:
                with a.grant_for(item,"7","8","b"*40,state,enabled=False,complete=complete):
                    state["state"]="verified"
                self.assertIs(bridge.call_args.kwargs["final"],complete)

    def test_recovery_scope(self):
        for op,scope in a.RECOVERY_SCOPES.items():
            self.goal.update(kind="RECOVER_SEALED_STATE",operation=op,subject=scope,scope=scope,ordersEnabled=op=="SEALED_HYPE_REAUTH")
            doc={**self.doc,**self.goal}
            del doc["maintenanceOnly"],doc["onlyBeforeExpiry"]
            doc.update(recoveryOnly=True,preservePositions=True,signedBeforeAfter=True,noRiskReset=True,
                       reissueOnlyAfterExpiry=op not in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"),recoveryExecutorSha256="d"*64)
            if op in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"):
                del doc["noRestart"]
                doc.update(noRunnerRestart=True,exclusiveWriterReplacement=True,writerRollbackRequired=True,
                           preserveWriterHistory=True,noOrderAuthority=True)
            if op=="SEALED_V4_SINGLE_SETTLEMENT":
                doc.update(settlementCount=1,requireFlat=True,terminalStopVerifiedZero=True,
                           preserveStops=True,noCancellation=True,singleUse=True,requireStoppedOwner=True)
                for k in ("settlementCount","requireFlat","terminalStopVerifiedZero","preserveStops",
                          "noCancellation","singleUse","requireStoppedOwner"):
                    with patch.dict(doc,{k:False}):self.assertFalse(a.recovery_process_policy(doc))
                for n in (0,True,2):
                    with patch.dict(doc,settlementCount=n):self.assertFalse(a.recovery_process_policy(doc))
            def load(recovery=True):
                with patch.object(a.Path,"read_bytes",return_value=json.dumps(doc).encode()), patch.object(a,"bridge",return_value={"approval":self.row}):
                    return a.maintenance_document(self.gid,self.plan,recovery)
            self.assertEqual(load()[3],op)
            for flag in ("exclusiveWriterReplacement","writerRollbackRequired","noRunnerRestart","preserveWriterHistory","noOrderAuthority") if op in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT") else ("exclusiveWriterReplacement",):
                with patch.dict(doc,{flag:op not in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT")}), self.assertRaises(ValueError):
                    load()
            with self.assertRaises(ValueError):
                load(False)
            for k in ["scope","operation","ordersEnabled","preservePositions","signedBeforeAfter",
                      "noRiskReset","reissueOnlyAfterExpiry","preserveCumulativeDd","noRestart","recoveryExecutorSha256"]:
                with patch.dict(doc,{k:"bad"}), self.assertRaises(ValueError):
                    load()

    def test_apply_only_after_private_preflight(self):
        import subprocess
        item, enabled, ex = self.validate()
        r = dict(status="PREFLIGHT_PASS",planSha256=self.plan,runId="7",candidateSha="b"*40,
                 authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,
                 positionChangesSent=0,maintenanceOnly=True,privateCiVerified=True,processesUnchanged=True,
                 restartCount=0,ordersEnabled=enabled,ciRunId="8",executorSha256=ex,campaignSha256=item[1])
        def call():
            a.maintenance(["ssh"],"apply",self.plan,"7","8","b"*40,"maintenance,"+self.gid)
        with patch.object(a,"maintenance_document",return_value=(item,enabled,ex)), \
             patch.object(a,"bridge") as bridge,patch.object(a.subprocess,"run") as run:
            for key in ["privateCiVerified","processesUnchanged","protectionsVerified","ordersEnabled","restartCount"]:
                run.return_value.stdout=json.dumps(dict(r,**{key:not r[key]}))
                with self.assertRaises(ValueError):
                    call()
                bridge.assert_not_called()
            grant=dict(goalId=self.gid,goalFingerprint=item[3],planSha256=item[1],signedPlanSha256=self.plan,
                       candidateSha="b"*40,ciRunId="8",runId="7",ordersEnabled=False,token="mock")
            bridge.return_value=grant
            run.side_effect=[subprocess.CompletedProcess([],0,json.dumps(r)),subprocess.TimeoutExpired([],210)]
            with self.assertRaises(subprocess.TimeoutExpired):
                call()
            self.assertEqual(bridge.call_count,1)
            self.assertIs(bridge.call_args.kwargs["orders_enabled"],False)
            final=dict(r,status="APPLY_PASS",beforeExpiry=True,locksReleased=True,readbackVerified=True)
            run.side_effect=[subprocess.CompletedProcess([],0,json.dumps(x)) for x in [r,final]]
            call()
            self.assertEqual(bridge.call_args.kwargs["outcome"],"success")

class Restore(unittest.TestCase):
 def test_read_only_observation(self):
        for mode in ("preflight","apply"):
            self.assertEqual(a.relay_timeout("recovery",mode,False,"SEALED_DD_REPAIR"),540)
            self.assertEqual(a.relay_timeout("recovery",mode,True,"SEALED_DD_REPAIR"),210)
            self.assertEqual(a.relay_timeout("maintenance",mode,False,"SEALED_DD_REPAIR"),210)
            self.assertEqual(a.relay_timeout("recovery",mode,False,"OTHER"),210)
 def test_observation_timeout(self):
        for prefix in ("restore","single","maintenance","recovery"):
            for mode in ("preflight","apply"):
                for enabled in (False,True):
                    expected=960 if prefix=="single" or (prefix,mode,enabled)==("restore","apply",True) else 210
                    self.assertEqual(a.relay_timeout(prefix,mode,enabled),expected)
 def test_scopes(self):
    gid='11111111-2222-3333-4444-555555555555'
    plan='d'*64
    goal=dict(kind='RESTORE_RUNNER_LIVE',operation='V12_V4_LIVE',scope='V12_V4',subject='V12_V4',
              target=a.DEPLOYMENT_TARGET,ordersEnabled=True,fingerprint='a'*64)
    row=dict(id=gid,status="APPROVED",approvedAt=1,goal=goal,planSha256=goal["fingerprint"])
    for enabled in (False,True):
        d=dict(goal,schema="disdex-owner-purpose-release/v1",sourceBinding="GITHUB_RUN_HEAD_SHA",goalFingerprint=goal["fingerprint"],
            executionPlanSha256=plan,restoreExecutorSha256="c"*64,ordersEnabled=enabled,noRestart=not enabled,
            restorePhase="activate" if enabled else "prepare",safeguards=dict.fromkeys(a.GUARDS,True),
            restoreOnly=True,sealedRelease=True,preserveOtherProcesses=True,signedBeforeAfter=True,
            preservePositions=True,preserveCumulativeDd=True,preserveAuthority=True,independentCertification=True,
            noRiskReset=True,preserveGlobalHold=True)
        with patch.object(a,'bridge',return_value=dict(approval=row)),patch.object(a.Path,'read_bytes') as read:
            read.return_value=json.dumps(d).encode()
            self.assertIs(a.restoration_document(gid,plan)[1],enabled)
            for k,v in dict(scope="other",noRestart=enabled,ordersEnabled=not enabled,preservePositions=False,
                          preserveOtherProcesses=False,restorePhase="other",executionPlanSha256="b"*64,recoveryOnly=True).items():
                read.return_value=json.dumps(dict(d,**{k:v})).encode()
                with self.assertRaises(ValueError):a.restoration_document(gid,plan)
    compile(a.BOOT,"root","exec")

 def test_separate_tokens(self):
    from contextlib import contextmanager
    for enabled in (False,True):
        for bad in (False,True):
            phase="activate" if enabled else "prepare"
            item=("goal","manifest","plan","fingerprint")
            stages=[]
            @contextmanager
            def claim(expected,run,ci,candidate,transaction,**opts):
                self.assertEqual(stages,["preflight"])
                self.assertEqual(opts,dict(enabled=enabled,complete=enabled))
                yield "example"
            def invoke(cmd,**kwargs):
                stage="apply" if kwargs["input"] else "preflight"
                stages.append(stage)
                return type("Result",(),dict(stdout=json.dumps(dict(status=stage.upper()+"_PASS",planSha256="plan",runId="7",
                    authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                    operation="V12_V4_LIVE",goalId="goal",signedChecksPassed=True,restorePhase=phase,otherProcessesUnchanged=True,
                    cumulativeDdPreserved=True,positionsUnchanged=True,globalHoldUnchanged=True,stopsUnchanged=True,
                    starts=2 if bad else int(stage=="apply" and enabled),restoreOnly=True,privateCiVerified=True,ordersEnabled=enabled,
                    candidateSha="target",ciRunId="6",executorSha256="exe",campaignSha256="manifest",readbackVerified=True,
                    restoreVerified=True,locksReleased=True))))
            with patch.object(a,"restoration_document",return_value=(item,enabled,"exe","V12_V4_LIVE")),patch.object(a,"grant_for",claim),patch.object(a.subprocess,"run",invoke):
                def send():a.maintenance(["ssh"],"apply","plan","7","6","target","restore,goal")
                if bad:
                    with self.assertRaises(ValueError):send()
                    self.assertEqual(stages,["preflight"])
                else:
                    send()
                    self.assertEqual(stages,["preflight","apply"])

class FailedPreparation(unittest.TestCase):
    def test_close_only_orderless_previous_attempt(self):
        base=dict(operation="V12_V4_LIVE",scope="V12_V4",subject="V12_V4",kind="RESTORE_RUNNER_LIVE",target=a.DEPLOYMENT_TARGET)
        g=dict(base,ordersEnabled=True)
        d=dict(base,executionPlanSha256="a"*64,restoreExecutorSha256="b"*64,restorePhase="prepare",ordersEnabled=False,
               schema="disdex-owner-purpose-release/v1",sourceBinding="GITHUB_RUN_HEAD_SHA",noRestart=True,restoreOnly=True,
               preserveOtherProcesses=True,preservePositions=True,noRiskReset=True,signedBeforeAfter=True,preserveCumulativeDd=True,preserveGlobalHold=True)
        new=dict(d,executionPlanSha256="c"*64,restoreExecutorSha256="d"*64)
        a.verify_failed_restore(d,new,g,"a"*64)
        for k,v in (("restorePhase","activate"),("ordersEnabled",True),("noRestart",False),("preservePositions",False),
                    ("scope","other"),("executionPlanSha256","q"*64),("preserveAuthority",False)):
            with self.assertRaises(Exception):a.verify_failed_restore(d,dict(new,**{k:v}),g,"a"*64)
            with self.assertRaises(Exception):a.verify_failed_restore(dict(d,**{k:v}),new,g,"a"*64)
        with self.assertRaises(Exception):a.verify_failed_restore(d,new,g,"c"*64)

class UnusedAttempt(unittest.TestCase):
    def test_exact_failed_attempt_only(self):
        gid="219298a0-9453-46b0-a016-c86424e50fe0"
        raw=b'{"executionPlanSha256":"77daa0b48a9e2e7d1df12ca9ef6f4d24b44fc9320dfea111be9459cee0014007","goalFingerprint":"cb13169b426596ebb824cb0094fc6ba57d548a63cd0e4c4f3fe89ba907cb6774","independentCertification":true,"kind":"RECOVER_SEALED_STATE","maintenanceUntil":"2027-06-13T03:00:00Z","noRestart":true,"noRiskReset":true,"operation":"SEALED_HYPE_REAUTH","ordersEnabled":true,"preserveAuthority":true,"preserveCumulativeDd":true,"preserveGlobalHold":true,"preservePositions":true,"recoveryExecutorSha256":"9cc183a4ad97ea8491bad5178beb4994da3ad1c779f2ff4ddc162bb7d0a192aa","recoveryOnly":true,"reissueOnlyAfterExpiry":true,"safeguards":{"enforceSharedRisk":true,"failClosed":true,"noTestOrders":true,"protectExistingStops":true,"rollbackOnFailure":true,"signedVenueReconciliation":true},"schema":"disdex-owner-purpose-release/v1","scope":"HYPE_TREND_LONG","sealedRelease":true,"signedBeforeAfter":true,"sourceBinding":"GITHUB_RUN_HEAD_SHA","strategyId":"sealed-96ab92034905f3b1bd3b6f6c1adde17d4f61748cd43c4194247ba383fc8c0535","subject":"HYPE_TREND_LONG","target":"professional-dismanager.net"}'
        d=json.loads(raw)
        g=dict(d,fingerprint=d["goalFingerprint"])
        c=dict(runId="22",ordersEnabled=True,claimedAt=1000,candidateSha="a"*40,planSha256=a.sha(raw))
        r=dict(id=gid,status="DISPATCHED",approvedAt=1,requestExpiresAt=800000,goal=g,goalActiveClaim=c,planSha256=g["fingerprint"])
        p=dict(repository=dict(full_name=a.REPO),id=22,head_branch="master",head_sha="a"*40,path=".github/workflows/disdex-sealed-approval.yml",
               event="workflow_dispatch",actor=dict(login=a.REPO.split("/")[0]),run_attempt=1,status="completed",conclusion="failure")
        def test():a.verify_unused_attempt(r,p,raw,gid,"22",d["executionPlanSha256"],400000)
        test()
        compile(a.UNUSED_CHECK,"unused","exec")
        for obj,k,val in [(r,"status","APPROVED"),(c,"runId","33"),(c,"claimedAt",399000),(p,"conclusion","success"),
                          (p,"run_attempt",2),(p,"status","in_progress"),(c,"planSha256","0"*64),(g,"kind","RESTORE_RUNNER_LIVE")]:
            old=obj[k];obj[k]=val
            with self.assertRaises(ValueError):test()
            obj[k]=old

class RestoreInterruption(unittest.TestCase):
    def test_only_pinned_failure(self):
        packet,_,exe,receipt=a.UNUSED_RESTORE
        d=dict(restoreExecutorSha256=exe,goalFingerprint='a'*64,executionPlanSha256=packet,
               kind='RESTORE_RUNNER_LIVE',operation='V12_V4_LIVE',scope='V12_V4',subject='V12_V4',
               target=a.DEPLOYMENT_TARGET,ordersEnabled=True,restoreOnly=True,preserveAuthority=True,
               safeguards=dict.fromkeys(a.GUARDS,True))
        raw=json.dumps(d).encode()
        row=dict(goal=d|dict(fingerprint=d["goalFingerprint"]),planSha256=d["goalFingerprint"])
        with patch.object(a,'UNUSED_RESTORE',(packet,a.sha(raw),exe,receipt)):
            a.verify_restore_interruption(row,raw,packet)
            for x,y,z in [(row,raw+b' ',packet),(row,raw,'0'*64),
                         (dict(row,goal=row['goal']|dict(ordersEnabled=False)),raw,packet)]:
                with self.assertRaises(Exception):a.verify_restore_interruption(x,y,z)
        compile(a.RESTORE_FAILURE_CHECK,'isolated','exec')

class PostRestore(unittest.TestCase):
 def test_rolled_back_hype_requires_exact_pinned_request(self):
    parts=list(a.HYPE_ROLLBACK_REQUEST)
    self.assertEqual(a.verify_rolled_back_hype(*parts[:5]),parts[5])
    for i in range(5):
        corrupted=parts[:5]
        corrupted[i]+="0"
        with self.assertRaises(Exception):
            a.verify_rolled_back_hype(*corrupted)
 def test_wrong_rollback_receipt_cannot_close_approval(self):
    gid,old,plan,document,executor,verifier=a.HYPE_ROLLBACK_REQUEST
    row=dict(status="DISPATCHED",goalActiveClaim=dict(ciRunId="1",candidateSha="b"*40))
    bridge=Mock(return_value={"approval":row})
    with patch.multiple(a,bridge=bridge,verify_unused_attempt=Mock(return_value=verifier),github_ci=Mock()), \
         patch.object(a.subprocess,"check_output",return_value=b"{}"), \
         patch.object(a.subprocess,"run",return_value=Mock(stdout=b"NO_TRANSACTION")):
        with self.assertRaises(Exception):
            a.close_unused(["ssh"],f"rolled-back,{gid},{old}",plan,"123")
    self.assertEqual([c.args[0] for c in bridge.call_args_list],["get_goal_status"])
 def test_distinct_post_bindings(self):
    self.assertEqual(a.post_binding(a.POST_PLAN),(a.POST_DOC,a.POST_CODE))
    self.assertEqual(a.post_binding("ed5a54e5c145e2ca1ed9165fb7e7b946ddd3568432de1c8e4eaec09431526075"),
      ("a7716b47424c90a9d26519981c5d21e2784afad04ca7812b425f1abf3f446f8f",
       "2d88340a5a30028984c16e4f809412a84806e24babee71c3b528a680a04fc79d"))
    plan="5888d569d6a94382bf39246b47d197425d3c87388b1dd816e3e77a8996579550"
    doc,verifier=a.post_binding(plan)
    self.assertEqual((doc,verifier),("320970c12f128f6b0e823a815c1ef0c7364414a024baa12d84bff3ba147afab5","be959932c04638c5468965c1edff6437106e03b5228ed861372aef464d103c37"))
    with self.assertRaises(Exception):a.post_binding(plan[:-1])
    data=dict(run='2',plan=plan,prior='1',goal='g',campaign=doc,verified=True,cycles=3,
        protectionsVerified=True,authorityUnchanged=True,ddContinuityVerified=True,starts=0,ordersSent=0,cancelsSent=0,positionChangesSent=0)
    a.post_result(data,'2',plan,'1','g',document=doc)
    with self.assertRaises(Exception):a.post_result(dict(data,campaign=a.POST_DOC),'2',plan,'1','g',document=doc)
    with self.assertRaises(Exception):a.post_result(dict(data,verified=False),'2',plan,'1','g',document=doc)
 def test_exact_readback(self):
    data=dict(run='2',plan='p',prior='1',goal='g',campaign=a.POST_DOC,verified=True,cycles=3,
        protectionsVerified=True,authorityUnchanged=True,ddContinuityVerified=True,starts=0,ordersSent=0,cancelsSent=0,positionChangesSent=0)
    a.post_result(data,'2','p','1','g')
    for k,v in data.items():
        with self.assertRaises(Exception):a.post_result(dict(data,**{k:False if v is True else 1}),'2','p','1','g')
    with self.assertRaises(Exception):a.post_result(dict(data,starts=False),'2','p','1','g')
 def test_no_dispatch_on_wrong_plan(self):
    with patch.object(a,'bridge') as b:
        with self.assertRaises(Exception):a.post_restore([], 'a'*36+',1','f'*64,'2')
        b.assert_not_called()

class Interrupted(unittest.TestCase):
 def test_bound_claim(self):
    from unittest.mock import patch, Mock
    for i in range(2):
        d=dict(goalFingerprint='g',kind='SWITCH_STRATEGY_LOGIC',ordersEnabled=bool(i),operation='op')
        raw=json.dumps(d).encode()
        c=dict(runId='1',candidateSha='a',planSha256=a.sha(raw),ordersEnabled=bool(i),claimedAt=10)
        row=dict(id='k',planSha256='g',goal=dict(fingerprint='g',kind=d['kind'],operation='op'),approvedAt=9,
                 requestExpiresAt=2100000,goalActiveClaim=c,status='DISPATCHED')
        def probe(r):return a.read_switch_claim('k',i,dict(id=1,head_sha='a'),raw,r,2000000)
        with patch.object(a,'INTERRUPTED_DOCS',[a.sha(raw)]*2):
            self.assertEqual(probe(row),c)
            for k,bad in dict(runId='9',candidateSha='b',planSha256='x',ordersEnabled=not bool(i),claimedAt=1999999).items():
                with self.assertRaises(Exception):probe(dict(row,goalActiveClaim=dict(c,**{k:bad})))
            with self.assertRaises(Exception):probe(dict(row,status='COMPLETED'))
        with self.assertRaises(Exception):probe(row)


class FailedRuns(unittest.TestCase):
    def sample(self):
        import hashlib
        goal=dict(operation='V12_V4_LIVE',fingerprint='p',kind='RESTORE_RUNNER_LIVE',scope='V12_V4')
        doc=json.dumps(dict(goal,goalFingerprint='p',ordersEnabled=True,target=a.DEPLOYMENT_TARGET)).encode()
        c=dict(runId='1234567',claimedAt=3,candidateSha='a'*40,ciRunId='2345678',planSha256=a.sha(doc),ordersEnabled=True)
        user=a.REPO.split('/')[0]
        row=dict(id='goal',goal=goal,goalActiveClaim=c,goalClaimHistory=[c],requestActor=user,operation=goal['operation'],
                 status='DISPATCHED',planSha256='p',createdAt=1,approvedAt=2,requestExpiresAt=5)
        prior=dict(repository=dict(full_name=a.REPO),actor=dict(login=user),head_sha=c['candidateSha'],status='completed',
                   conclusion='failure',run_attempt=1,head_branch='master',id=1234567,event='workflow_dispatch',
                   path='.github/workflows/disdex-sealed-approval.yml')
        return doc,row,prior

    def test_failure_only(self):
        d,r,p=self.sample()
        def test(x=r,y=p,now=2000000):return a.terminal_claim(d,'goal',x,y,now)
        with self.assertRaises(ValueError):test()
        with patch.dict(a.FAILURE_BINDINGS,{a.sha(d):('rollback','b'*64,True)}):
            self.assertEqual(test()[0],r['goalActiveClaim'])
            for k,v in [('head_sha','wrong'),('run_attempt',2),('status','queued'),('conclusion','success'),
                        ('id',1234568),('event','pull_request'),('head_branch','feature')]:
                with self.assertRaises(ValueError):test(y=dict(p,**{k:v}))
            for k,v in [('approvedAt',4),('status','COMPLETED'),('requestExpiresAt',3),('id','other')]:
                with self.assertRaises(ValueError):test(x=dict(r,**{k:v}))
            for k,v in [('ordersEnabled',False),('outcome','success'),('planSha256','wrong'),('runId','3456789')]:
                c=dict(r['goalActiveClaim'],**{k:v})
                with self.assertRaises(ValueError):test(x=dict(r,goalActiveClaim=c,goalClaimHistory=[c]))
            with self.assertRaises(ValueError):test(now=1000)
        compile(a.FAILURE_PROOF,'read-only','exec')

    def test_reject_partial_or_duplicate(self):
        with patch.object(a,'bridge') as bridge:
            for ids in ['a'*36, ','.join(['a'*36]*3)]:
                with self.assertRaises(ValueError):a.record_failures([],ids,'x','9')
            bridge.assert_not_called()


class UnstartedSwitch(unittest.TestCase):
    def test_exact_ready_capability(self):
        for executor in a.READY_EXECUTORS:
            self.assertTrue(a.waits_for_root(executor, a.SPLIT_START))
            self.assertFalse(a.waits_for_root(executor, None))
        self.assertFalse(a.waits_for_root("a" * 64, a.SPLIT_START))
        compile(a.UNSTARTED_SWITCH_PROOF, "read-only-root-proof", "exec")

    def test_rolled_back_binding_is_disjoint_and_exact(self):
        for kind,case in (("rolled-back-single",a.ROLLED_BACK_SINGLE),("unstarted",a.UNSTARTED_SWITCH)):
            first,second,old,plan,_=case
            request=",".join((kind,first,second,old))
            self.assertEqual(a.interrupted_binding(request,plan,"42"),(kind,case))
            for value,digest,run in [(request,plan,old),(request,"0"*64,"42"),
                     (request+",",plan,"42"),(",".join((kind,second,first,old)),plan,"42"),
                     (request.replace(old,"123"),plan,"42"),("other,"+request.split(",",1)[1],plan,"42")]:
                with self.assertRaises(ValueError):
                    a.interrupted_binding(value,digest,run)

    def test_no_close_after_missing_rollback_proof(self):
        first,second,old,plan,_=a.ROLLED_BACK_SINGLE
        with patch.object(a,"bridge") as bridge, patch.object(a.subprocess,"check_output") as cmd:
            with self.assertRaises(ValueError):
                a.finish_unstarted_switch([],f"unstarted,{first},{second},{old}",plan,"42")
            cmd.assert_not_called()
            bridge.assert_not_called()

    def test_ready_exchange_does_not_issue_until_exact_ready(self):
        import sys
        expected = {"phase": "READY_FOR_PAIRED_GRANTS", "runId": "7"}
        script = "import sys; sys.stdout.buffer.write(sys.argv[1].encode()+bytes([10])); sys.stdout.buffer.flush(); value=sys.stdin.buffer.read(); print(len(value))"
        issue = Mock(return_value=b"grants")
        def invoke(message):
            return a.ready_exchange([sys.executable, "-c", script, message], expected, issue, 8)
        with self.assertRaises(ValueError):
            invoke('{"phase":"READY_FOR_PAIRED_GRANTS","runId":"8"}')
        issue.assert_not_called()
        self.assertEqual(invoke(json.dumps(expected,sort_keys=True,separators=(",",":"))).strip(), b"6")
        issue.assert_called_once_with()

    def test_expired_exact_claim_and_scope(self):
        first,second,run,_,_=a.UNSTARTED_SWITCH
        for enabled,gid in ((False,first),(True,second)):
            raw=a.Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
            doc=json.loads(raw)
            goal={k:doc[k] for k in ("kind","operation","scope","subject","strategyId","target")}
            goal.update(fingerprint=doc["goalFingerprint"],ordersEnabled=True)
            claim=dict(runId=run,ciRunId="7",candidateSha="b"*40,ordersEnabled=enabled,
                       planSha256=a.sha(raw),claimedAt=10000)
            record=dict(status="DISPATCHED",id=gid,requestActor=a.REPO.split("/")[0],ordersEnabled=True,
                        approvedAt=1,planSha256=goal["fingerprint"],goal=goal,
                        goalActiveClaim=claim,goalClaimHistory=[claim])
            self.assertEqual(a.unstarted_claim(record,raw,gid,run,"b"*40,enabled,370000),(claim,False))
            historical=dict(claim,outcome="failure",finishedAt=370000)
            closed=dict(record,status="APPROVED",goalActiveClaim=None,goalClaimHistory=[historical])
            self.assertEqual(a.unstarted_claim(closed,raw,gid,run,"b"*40,enabled,370001),(historical,True))
            for wrong in (dict(record,revokedAt=2), dict(record,goalClaimHistory=[]),
                          dict(record,status="APPROVED")):
                with self.assertRaises(ValueError):
                    a.unstarted_claim(wrong,raw,gid,run,"b"*40,enabled,370000)
            with self.assertRaises(ValueError):
                a.unstarted_claim(record,raw,gid,run,"b"*40,enabled,369999)
            with self.assertRaises(ValueError):
                a.unstarted_claim(record,raw,gid,run,"b"*40,not enabled,370000)

class EvidenceReturn(unittest.TestCase):
    def test_exact_failed_receipt_and_unmodified_goal(self):
        import subprocess
        gid="6eb0231d-808a-4757-b890-ea0023277f17"
        raw=a.Path("docs/implementation/goal-campaigns/"+gid+".json").read_bytes()
        d=json.loads(raw)
        d["executionPlanSha256"]="19430fd6bfb0052b8057baced0902b5c267cfffb5aec1471ad87406e40b3c41f"
        d["recoveryExecutorSha256"]="e8a77d17dc6eaa4c7a2d6d44d84b9c3f9312ff458c0b8a73777c013f01ffa347"
        raw=json.dumps(d,sort_keys=True,separators=(',',':')).encode()
        goal=dict(d,fingerprint=d['goalFingerprint'])
        claim=dict(ciRunId="123457",runId="123456",planSha256=a.sha(raw),candidateSha="e"*40,claimedAt=10,ordersEnabled=False)
        row=dict(id=gid,status="DISPATCHED",ordersEnabled=False,planSha256=goal["fingerprint"],goal=goal,
                 goalActiveClaim=claim,goalClaimHistory=[claim],approvedAt=9,requestExpiresAt=400000)
        prior=dict(repository=dict(full_name=a.REPO),event="workflow_dispatch",actor=dict(login=a.REPO.split("/")[0]),
             path=".github/workflows/disdex-sealed-approval.yml",head_branch="master",run_attempt=1,status="completed",
             conclusion="failure",id=123456,head_sha=claim["candidateSha"])
        def verify(output=b"RESTORATION_CONFIRMED\n"):
            with patch.object(a,"bridge",side_effect=[{"approval":row},{"approval":row},{},
                    {"approval":dict(row,status="APPROVED",goalActiveClaim=None,goalClaimHistory=[dict(claim,outcome="failure")])}]) as bridge, \
                 patch.object(a,"github_ci"),patch.object(subprocess,"check_output",side_effect=[json.dumps(prior),raw]), \
                 patch.object(subprocess,"run",return_value=Mock(stdout=output)),patch("time.time",return_value=370):
                a.close_unused([],"evidence-returned,"+gid+",123456",d["executionPlanSha256"],"123458")
                self.assertEqual(bridge.call_args_list[2].kwargs,dict(goal_id=gid,run_id="123456",outcome="failure",final=False))
        verify()
        with self.assertRaises(ValueError):verify(b"NO_TRANSACTION\n")
        for obj,k,v in [(prior,"conclusion","success"),(prior,"run_attempt",2),(claim,"ordersEnabled",True),
                        (row,"status","APPROVED"),(claim,"claimedAt",360000),(goal,"scope","OTHER"),(claim,"outcome","success")]:
            with patch.dict(obj,{k:v}),self.assertRaises(ValueError):verify()


class DDReturnedTest(unittest.TestCase):
    def test_pinned_failure_only(self):
        from pathlib import Path
        import subprocess
        gid="7a302657-4946-4136-a3b4-4678c931f67d"
        raw=Path("docs/implementation/goal-campaigns/"+gid+".json").read_bytes()
        d=json.loads(raw)
        d["executionPlanSha256"]="5473a94462374869fd27df0cad6950b9b5faa0976ccf3de44263aebc72a3886d"
        d["recoveryExecutorSha256"]="1e401295fed5af7f405e1be0ada6b2ca561076aba6795fb285f01c0b4b4579c3"
        raw=json.dumps(d,sort_keys=True,separators=(',',':')).encode()
        goal=dict(d,fingerprint=d['goalFingerprint'])
        claim=dict(ciRunId="123457",runId="123456",planSha256=a.sha(raw),candidateSha="e"*40,claimedAt=10,ordersEnabled=False)
        row=dict(id=gid,status="DISPATCHED",planSha256=goal["fingerprint"],goal=goal,goalActiveClaim=claim,approvedAt=9,requestExpiresAt=400000)
        prior=dict(repository=dict(full_name=a.REPO),event="workflow_dispatch",actor=dict(login=a.REPO.split("/")[0]),
           path=".github/workflows/disdex-sealed-approval.yml",head_branch="master",run_attempt=1,status="completed",
           conclusion="failure",id=123456,head_sha=claim["candidateSha"])
        def verify():return a.dd_returned(row,prior,raw,gid,"123456",d["executionPlanSha256"],370000)
        self.assertEqual(verify(),d["recoveryExecutorSha256"])
        for obj,k,v in [(prior,"conclusion","success"),(claim,"ordersEnabled",True),(row,"status","APPROVED"),(claim,"claimedAt",360000),(goal,"scope","OTHER")]:
            with patch.dict(obj,{k:v}),self.assertRaises(ValueError):verify()
        with patch.object(a,"bridge",return_value={"approval":row}) as bridge,patch.object(a,"github_ci"),patch.object(subprocess,"check_output",side_effect=[json.dumps(prior),raw]),patch.object(subprocess,"run",return_value=Mock(stdout=b"wrong")),patch("time.time",return_value=370):
            with self.assertRaises(ValueError):a.close_dd_returned([],"dd-returned,"+gid+",123456",d["executionPlanSha256"])
            self.assertEqual(bridge.call_count,1)

class ExchangeTransport(unittest.TestCase):
    def call(self, expected, count, limit, *, bad=False, late=False):
        import subprocess
        import io
        old = ["old"+str(i) for i in range(count)]
        fresh = ["fresh"+str(i) for i in range(count)]
        client = Mock()
        client.stdin = io.BytesIO()
        client.stdout = io.BytesIO(json.dumps({} if bad else expected).encode()+b"\n")
        client.returncode = 0
        client.poll.return_value = 0
        client.communicate.return_value = (b"one", None)
        if late:
            client.communicate.side_effect = subprocess.TimeoutExpired([],limit)
        renew = Mock(return_value=fresh)
        with patch.object(subprocess,"Popen",return_value=client) as proc:
            def run():
                return a.phase_exchange(["test"],old,expected,renew)
            if bad:
                with self.assertRaises(ValueError):
                    run()
                renew.assert_not_called()
                client.communicate.assert_not_called()
            else:
                if late:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        run()
                else:
                    self.assertEqual(run(),b"one")
                renew.assert_called_once_with()
                client.communicate.assert_called_once_with(json.dumps(fresh).encode()+b"\n",timeout=limit)
            proc.assert_called_once()
            self.assertEqual(client.stdin.getvalue(),json.dumps(old).encode()+b"\n")

    def test_budget_is_specific_to_the_three_verified_roles(self):
        joint = dict(phase="READY_FOR_FRESH_JOINT_SIGNATURES")
        self.call(joint,2,120)
        self.call(dict(ordersEnabled=False),1,120)
        self.call(dict(joint,preparationOrdersEnabled=True),2,120)
        pair = dict(joint, preparationOrdersEnabled=False, preparationPlanSha256="a"*64)
        self.call(pair,3,1050)
        self.call(pair,3,1050,bad=True)
        self.call(pair,3,1050,late=True)


class BoundedPair(unittest.TestCase):
    def setUp(self):
        self.peer="a"*64
        self.d=dict(boundedPair=True,pairedPlanSha256=self.peer,executionPlanSha256="b"*64,
                    notAfter="2027-06-13T03:00:00Z",maxCalendarMonths=6)
        for key in ("preserveGlobalHold","preserveStops","preservePositions","preserveCumulativeDd",
                    "noRiskReset","preserveOtherProcesses","checkRollback","signedBeforeAfter",
                    "independentCertification","preserveAuthority","ordersEnabled"):
            self.d[key]=True
    def test_mandatory(self):
        a.check_bounded_document(self.d,self.peer)
        for k in self.d:
            with self.subTest(k=k), self.assertRaises((ValueError,KeyError)):
                a.check_bounded_document({**self.d,k:False if self.d[k] is True else self.peer},self.peer if k!='pairedPlanSha256' else 'c'*64)
    def test_no_mixed_modes(self):
        for k in ("restoreOnly","maintenanceOnly","recoveryOnly","preparationOnly"):
            with self.assertRaises(ValueError):
                a.check_bounded_document({**self.d,k:False},self.peer)
    def test_no_old_scope(self):
        with patch.object(a.Path,'read_bytes',return_value=json.dumps(self.d).encode()),patch.object(a,'bridge',return_value={'approval':{'goal':{}}}):
            with self.assertRaises(ValueError):
                a.paired_document('1'*8+'-1111-1111-1111-'+'1'*12,0,'b'*64)
    def test_exact_owner_goals(self):
        for index,(scope,op) in enumerate([("V12_V4","V12_V4_SCOPED_ORDER_ENABLE"),
                                            ("HYPE_TREND_LONG","SEALED_HYPE_STRATEGY_SWITCH")]):
            gid="abababab-1111-2222-3333-444444444444"
            g=dict(kind="SWITCH_STRATEGY_LOGIC",scope=scope,subject=scope,operation=op,
                   strategyId=a.bounded_strategy(scope,"d"*64),ordersEnabled=True,target=a.DEPLOYMENT_TARGET)
            d=dict(self.d,**{k:v for k,v in g.items() if k not in self.d})
            d.update(policySha256="d"*64,goalFingerprint="c"*64,sourceBinding="GITHUB_RUN_HEAD_SHA",
                     safeguards=dict.fromkeys(a.GUARDS,True),sealedRelease=True,schema="disdex-owner-purpose-release/v1")
            r=dict(id=gid,approvedAt=1,status="APPROVED",planSha256="c"*64,ordersEnabled=True,
                   goal=dict(g,fingerprint="c"*64,safeguardProfile="FAIL_CLOSED_SIGNED_ROOT_V1"))
            with patch.object(a.Path,"read_bytes",side_effect=lambda: json.dumps(d).encode()),patch.object(a,"bridge",return_value={"approval":r}):
                self.assertEqual(a.paired_document(gid,index,"b"*64,bounded=self.peer)[0],gid)
                with self.assertRaises(ValueError):a.paired_document(gid,1-index,"b"*64,bounded=self.peer)
                d["policySha256"]="f"*64
                with self.assertRaises(ValueError):a.paired_document(gid,index,"b"*64,bounded=self.peer)
    def test_readonly_sibling(self):
        gid="abababab-1111-2222-3333-444444444444"
        pid="abababab-2222-2222-3333-444444444444"
        g=dict(kind="SWITCH_STRATEGY_LOGIC",scope="V12_V4",subject="V12_V4",
               operation="V12_V4_SCOPED_ORDER_ENABLE",strategyId=a.bounded_strategy("V12_V4","d"*64),
               ordersEnabled=True,target=a.DEPLOYMENT_TARGET,safeguardProfile="FAIL_CLOSED_SIGNED_ROOT_V1")
        d=dict(self.d,**{k:v for k,v in g.items() if k not in self.d})
        d.update(policySha256="d"*64,goalFingerprint="c"*64,sourceBinding="GITHUB_RUN_HEAD_SHA",
                 safeguards=dict.fromkeys(a.GUARDS,True),sealedRelease=True,schema="disdex-owner-purpose-release/v1",
                 executorSha256="1"*64,startContract=a.SPLIT_START,futureEntriesOnly=True,liveGoalId=pid,liveGoalFingerprint="4"*64)
        prep=dict(d,operation="V12_V4_LIVE",ordersEnabled=False,preparationOnly=True,goalFingerprint="4"*64,
                  executionPlanSha256="2"*64,activationGoalId=gid,activationPlanSha256="b"*64)
        rows={i:dict(id=i,approvedAt=1,status="APPROVED",planSha256=doc["goalFingerprint"],ordersEnabled=True,
                     goal=dict(g,operation=doc["operation"],fingerprint=doc["goalFingerprint"])) for i,doc in [(gid,d),(pid,prep)]}
        with patch.object(a.Path,'read_bytes',autospec=True,side_effect=lambda p:json.dumps(d if p.stem==gid else prep).encode()),patch.object(a,'bridge',side_effect=lambda _,goal_id:dict(approval=rows[goal_id])):
            d["preparationCampaignSha256"]=a.sha(json.dumps(prep).encode())
            self.assertEqual(a.single_document(gid,"b"*64,bounded_peer=self.peer)[-1][0],pid)
            with self.assertRaises(ValueError):a.single_document(gid,"b"*64)
            for field,val in (("ordersEnabled",True),("executionPlanSha256",self.peer),("policySha256","3"*64),("activationGoalId",pid)):
                old=prep[field]
                prep[field]=val
                d["preparationCampaignSha256"]=a.sha(json.dumps(prep).encode())
                with self.assertRaises(ValueError):a.single_document(gid,"b"*64,bounded_peer=self.peer)
                prep[field]=old

class SeparateExecutor(unittest.TestCase):
    def test_distinct(self):
        docs=[dict(executionPlanSha256=str(i)*64,boundedPair=True,executorSha256="d"*64,
              transitionSha256="e"*64,grantVerifierSha256="f"*64) for i in [1,2]]
        docs.append(dict(executionPlanSha256="3"*64,ordersEnabled=False,preparationOnly=True))
        for doc in docs:doc["boundedPhase"]="certificate"
        def build():
            raw=[json.dumps(d).encode() for d in docs]
            rows=[(str(i)*36,a.sha(v),docs[i]["executionPlanSha256"],"") for i,v in enumerate(raw)]
            with patch.object(a.Path,"read_bytes",side_effect=raw):
                return a.bounded_boot(rows[:2],rows[2],"d"*64)
        boot,stage=build()
        self.assertEqual(stage,"certificate")
        compile(boot,"bounded","exec")
        self.assertNotIn(a.JOINT_EXECUTOR["controller.py"],boot)
        for i,k,v in [(1,"boundedPhase","activate"),(2,"boundedPhase","skip"),(1,"transitionSha256","a"*64),(0,"executorSha256",a.JOINT_EXECUTOR["controller.py"]),
                      (0,"grantVerifierSha256","bad"),(2,"ordersEnabled",True),(2,"executionPlanSha256","2"*64)]:
            with patch.dict(docs[i],{k:v}),self.assertRaises(ValueError):build()

class UnissuedPreparation(unittest.TestCase):
    def test_deny_unsettled_or_second_issue(self):
        goal=dict(kind='k',strategyId='s',operation='o',target='t',scope='p',subject='p')
        doc=dict(goal,boundedPhase='certificate',boundedPair=True,goalFingerprint='f',ordersEnabled=False)
        c=dict(runId='42',ciRunId='43',claimedAt=20,candidateSha='a',planSha256='p',ordersEnabled=False)
        row=dict(id='g',status='DISPATCHED',goal=dict(goal,fingerprint='f'),planSha256='f',
            goalClaimHistory=[c],goalActiveClaim=c,approvedAt=10,requestActor=a.REPO.split('/')[0],ordersEnabled=True)
        def check(**over):
            args=dict(gid='g',old='42',ci='43',candidate='a',pin='p',enabled=False,now=305020)
            a.unissued_claim(row,doc,**dict(args,**over))
        check()
        for k,v in dict(ci='44',old='41',candidate='b',pin='x',enabled=True,now=305019).items():
            with self.assertRaises(ValueError):check(**{k:v})
        for src,changes in [(row,dict(status='APPROVED',goalClaimHistory=[c,c],completedAt=12)),
                            (doc,dict(boundedPhase='activate',goalFingerprint='n',ordersEnabled=True)),
                            (c,dict(outcome='failure',finishedAt=0,ordersEnabled=True))]:
            for k,v in changes.items():
                with patch.dict(src,{k:v}),self.assertRaises(ValueError):check()
        compile(a.CHECK_UNISSUED_BOUND,'no-output-proof','exec')
        with self.assertRaises(ValueError):check(renewed=True)
        first=dict(c,claimedAt=19)
        with patch.dict(row,goalClaimHistory=[first,c]):
            check(renewed=True)
            with self.assertRaises(ValueError):check()
            with self.assertRaises(ValueError):check(renewed=True,now=305019)
            for key,val in dict(claimedAt=20,ordersEnabled=True,runId="44",ciRunId="1",candidateSha="z",
                                planSha256="q",outcome="success",finishedAt=0).items():
                with patch.dict(first,{key:val}),self.assertRaises(ValueError):check(renewed=True)
            for hist in ([c,first],[first,first,c],[first,c,dict(c,runId="43")]):
                with patch.dict(row,goalClaimHistory=hist),self.assertRaises(ValueError):check(renewed=True)
        self.assertNotEqual(a.UNISSUED_BOUND_PROOF,a.RETURNED_BOUND_PROOF)
        self.assertNotIn(a.UNSTARTED_PROOF,(a.UNISSUED_BOUND_PROOF,a.RETURNED_BOUND_PROOF))
        with patch.dict(row,goalClaimHistory=[first,c]),patch.dict(doc,boundedPhase="activate"):
            check(renewed=True,unstarted=True)
            with self.assertRaises(ValueError):check(renewed=True)
            with self.assertRaises(ValueError):check(unstarted=True)
            with self.assertRaises(ValueError):check(renewed=True,unstarted=True,now=305019)
            with self.assertRaises(ValueError):check(renewed=True,unstarted=True,candidate='wrong')
        with patch.dict(row,goalClaimHistory=[c]),patch.dict(doc,boundedPhase="activate"):
            check(unstarted=True,early=True)
            for args in [dict(renewed=True),dict(unstarted=False),dict(candidate='wrong'),dict(now=305019)]:
                with self.assertRaises(ValueError):check(**dict(dict(unstarted=True,early=True),**args))
            with patch.dict(row,goalClaimHistory=[first,c]),self.assertRaises(ValueError):
                check(unstarted=True,early=True)
        self.assertNotIn(a.PREISSUE_PROOF,(a.UNSTARTED_PROOF,a.UNISSUED_BOUND_PROOF,a.RETURNED_BOUND_PROOF))
        compile(a.CHECK_UNISSUED_BOUND,'closure','exec')
    def test_preserved_marker_only_for_pinned_closure(self):
        proof,receipt=next(iter(a.PRESERVED_RECEIPTS.items()))
        self.assertEqual(a.unissued_probe('0'*64),a.CHECK_UNISSUED_BOUND)
        self.assertEqual(a.unissued_probe(a.RETURNED_BOUND_PROOF),a.CHECK_UNISSUED_BOUND)
        probe=a.unissued_probe(proof)
        compile(probe,'check','exec')
        block=probe[probe.index('    marker='):probe.index('    for p in [out/(ref+ext)')]
        from textwrap import dedent
        from pathlib import Path
        def verify(pin,present):
            def need(v):
                if not v: raise ValueError()
            env=dict(previous_receipt=receipt,Path=Path,need=need,digest=lambda b:pin,
                     trusted=lambda p,m:None,os=Mock())
            env['os'].path.lexists.return_value=present
            exec(dedent(block),env)
        verify(receipt,False)
        with self.assertRaises(ValueError):verify('0'*64,False)
        with self.assertRaises(ValueError):verify(receipt,True)
        with patch.dict(a.PRESERVED_RECEIPTS,{proof:"invalid"}),self.assertRaises(ValueError):
            a.unissued_probe(proof)

    def test_interrupted_published_receipt_has_its_own_failure_path(self):
        import disdex_sealed_approval as a
        with self.assertRaises(ValueError):a.interruption_check(a.UNISSUED_BOUND_PROOF)
        text=a.interruption_check(a.INTERRUPTED_PROOF)
        compile(text,'probe','exec')
        for needle in ['PUBLISHED_INCOMPLETE','verified.json','activationRun','305000','LOCK_EX','==expected','previousBootSha256','certificateRun']:
            self.assertIn(needle,text)
        for forbidden in ['NO_ACTIVATION_PUBLISHED','NO_BOUNDED_OUTPUTS','subprocess','unlink(','write_bytes']:
            self.assertNotIn(forbidden,text)
        with patch.object(a,'INTERRUPTED_PINS',['x']*5),self.assertRaises(ValueError):
            a.interruption_check(a.INTERRUPTED_PROOF)

    def test_budget_before_first_claim_and_unpublished_child(self):
        import disdex_sealed_approval as a
        a.check_joint_capacity('[32,80]',79)
        for v in ('[31,80]','[60,79]','[true,100]','["31",80]','[0,90]'):
            with self.assertRaises(ValueError):a.check_joint_capacity(v,79)
        with self.assertRaises(ValueError):a.predispatch_check(a.INTERRUPTED_PROOF)
        probe=a.predispatch_check(a.PREDISPATCH_PROOF)
        compile(a.CAPACITY_PROBE,'query','exec')
        compile(probe,'check','exec')
        for tag in ['attempt.resolve()', 'not os.path.lexists(attempt)','parent!=sys.argv[2]',
                    'receipt["activationRun"]==parent','RENEWAL_NOT_DISPATCHED','==expected','305000']:
            self.assertIn(tag,probe)
        self.assertNotIn('PUBLISHED_INCOMPLETE',probe)
        self.assertNotIn('Authorization',a.CAPACITY_PROBE)

    def test_no_finish_without_pin(self):
        prior=dict(id=42,head_branch='master',head_sha='a'*40,run_attempt=1,path='.github/workflows/disdex-sealed-approval.yml',
            event='workflow_dispatch',repository={'full_name':a.REPO},actor={'login':a.REPO.split('/')[0]},status='completed',conclusion='failure')
        calls=[]
        def q(op,**kw):
            calls.append(op)
            return {'approval':{'goalActiveClaim':{'ciRunId':'43'}}}
        with patch.object(a.subprocess,'check_output',return_value=json.dumps(prior)),patch.object(a,'bridge',q),patch.object(a,'Path') as p:
            p.return_value.read_bytes.return_value=b'{}'
            with self.assertRaises(ValueError):
                a.close_unissued_bound([],','.join(['bounded-unissued','42','1'*36,'2'*36,'3'*36]),'a'*64)
        self.assertEqual(calls,['get_goal_status']*3)

class LinkedRecovery(unittest.TestCase):
    def setUp(self):
        self.gid="0"*36
        self.nt="1"*36
        self.plan="a"*64
        core=dict.fromkeys(("noRestart","preserveStops","checkRollback","preserveGlobalHold",
                            "preserveCumulativeDd","noRiskReset","preservePositions","signedBeforeAfter"), True)
        core.update(scope="scope",target="host")
        self.native=dict(core,linkedRecoveryGoalId=self.gid)
        self.document=dict(core,independentCertificateRun=True,linkedNativePlanSha256="b"*64,linkedNativeGoalId=self.nt)
        self.grants=[]
    def send(self,stage="certificate",previous="",bad=False):
        import contextlib
        @contextlib.contextmanager
        def issue(item,run,ci,sha,state,complete=False):
            self.grants.append((item[0],complete))
            yield item[0]
            self.assertEqual(state["state"],"verified")
        other=json.dumps(self.native).encode()
        self.document["linkedNativeCampaignSha256"]=a.sha(other)
        raw=json.dumps(self.document).encode()
        item=(self.gid,a.sha(raw),self.plan,"fp")
        base=(self.nt,a.sha(other),"b"*64,"fp2")
        def call(argv,**kw):
            data=json.loads(kw["input"])
            apply=bool(data["tokens"])
            permit=stage=="permit"
            self.assertEqual(len(data["tokens"]), (1+int(permit)) if apply else 0)
            r=dict.fromkeys(("authorityUnchanged","protectionsVerified","recoveryOnly","signedChecksPassed",
             "cumulativeDdPreserved","positionsUnchanged","processesUnchanged","globalHoldUnchanged",
             "stopsUnchanged","expiredBeforeReissue"),True)
            r.update(stage=stage,previous=previous,orderPermitIssued=(permit and apply) or bad,
               certificateOnly=not permit,operation="SEALED_HYPE_REAUTH",goalId=self.gid,
               status="APPLY_PASS" if apply else "PREFLIGHT_PASS",planSha256=self.plan,runId="7",
               candidateSha="head",ciRunId="3",executorSha256="exe",campaignSha256=item[1],
               readbackVerified=apply,restartCount=0,ordersSent=0,cancelsSent=0,positionChangesSent=0)
            return Mock(stdout=json.dumps(r).encode())
        with patch.object(a,"github_ci"),patch.object(a,"maintenance_document",return_value=(item,True,"exe","SEALED_HYPE_REAUTH")),patch.object(a,"paired_document",return_value=base),patch.object(a.Path,"read_bytes",side_effect=[raw,other]),patch.object(a,"grant_for",issue),patch.object(a.subprocess,"run",call):
            a.credential_recovery([],"apply",self.plan,"7","3","head","linked-recovery,"+stage+","+self.gid+","+previous)
    def test_separate(self):
        self.send()
        self.assertEqual(self.grants,[(self.nt,False)])
        self.grants.clear()
        self.send("permit","4")
        self.assertEqual(self.grants,[(self.nt,False),(self.gid,True)])
    def test_before_claim(self):
        for stage,other in (("permit","7"),("permit",""),("certificate","4"),("other","")):
            with self.assertRaises(ValueError):self.send(stage,other)
        with self.assertRaises(ValueError):self.send(bad=True)
        self.native["linkedRecoveryGoalId"]="another"
        with self.assertRaises(ValueError):self.send()
        self.assertFalse(self.grants)


class CampaignDocument(unittest.TestCase):
    def test_pinned_scoped_packet(self):
        raw = (a.Path(__file__).resolve().parents[3] / "docs/implementation/goal-campaigns"
               / (a.SUBSET_ID + ".json")).read_bytes()
        self.assertEqual(a.sha(a.subset_manifest(a.SCOPED_PARENT)), a.SCOPED_PARENT_DOC)
        self.assertEqual(a.sha(raw), a.SCOPED_RECONCILIATION_DOC)
        self.assertEqual(raw, a.reconciliation_manifest(a.SCOPED_RECONCILIATION))


class Reconciliation(unittest.TestCase):
    def setUp(self):
        self.request = "reconcile," + a.SUBSET_ID + "," + a.SCOPED_PREVIOUS
        self.args = [["ssh"], self.request, a.SCOPED_RECONCILIATION, "210", "211", "e"*40]
        self.old = dict(id=int(a.SCOPED_PREVIOUS),repository=dict(full_name=a.REPO),head_sha=a.SCOPED_SOURCE,
                        head_branch="master",path=".github/workflows/disdex-sealed-approval.yml",
                        actor=dict(login=a.REPO.split("/")[0]),event="workflow_dispatch",run_attempt=1,
                        status="completed",conclusion="failure")
        self.claim = dict(runId=a.SCOPED_PREVIOUS,candidateSha=a.SCOPED_SOURCE,ciRunId=a.SCOPED_PREVIOUS_CI,
                          ordersEnabled=True,planSha256=a.SCOPED_PARENT_DOC,claimedAt=500)
        self.row = dict(id=a.SUBSET_ID,status="DISPATCHED",approvedAt=400,requestExpiresAt=9000000000000,
                        requestActor=a.REPO.split("/")[0],ordersEnabled=True,operation=a.SUBSET_OP,scope=a.SUBSET_SCOPE,
                        planSha256=a.SUBSET_FP,goalActiveClaim=self.claim,
                        goal=dict(fingerprint=a.SUBSET_FP,strategyId="sealed-"+a.SUBSET_POLICY,
                                  safeguardProfile="FAIL_CLOSED_SIGNED_ROOT_V1"))
        self.events = []
        self.result = {}
        self.step = 0
        def send(op,**kw):
            self.events.append((op,kw))
            if op=="get_goal_status":return dict(approval=self.row)
            if op=="finish_goal_release":
                self.row.update(status="COMPLETED" if kw["final"] else "APPROVED",goalActiveClaim=None)
                return dict(goalId=a.SUBSET_ID,status=self.row["status"])
            self.assertEqual(op,"claim_goal_release")
            self.assertFalse(kw["orders_enabled"])
            return dict(goalId=a.SUBSET_ID,goalFingerprint=a.SUBSET_FP,runId="210",ciRunId="211",candidateSha="e"*40,
                        planSha256=a.SCOPED_RECONCILIATION_DOC,signedPlanSha256=self.args[2],ordersEnabled=False,token="offline")
        def call(argv,**opts):
            apply=self.step==1
            self.assertEqual(opts["input"], b"offline\n" if apply else b"")
            self.step+=1
            doc=dict(status="APPLY_PASS" if apply else "PREFLIGHT_PASS",runId="210",ciRunId="211",candidateSha="e"*40,
                     goalId=a.SUBSET_ID,planSha256=self.args[2],priorRun=a.SCOPED_PREVIOUS,priorPlan=a.SCOPED_PARENT,
                     protectionsVerified=True,authorityUnchanged=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                     actorsVerified=7,starts=0,ddContinuous=True,receiptVerified=True,certificatesVerified=True,
                     archived=apply,flatReads=3 if apply else 0)
            if apply:doc.update(self.result)
            return Mock(stdout=json.dumps(doc).encode())
        for ctx in (patch.object(a,"bridge",side_effect=send),patch.object(a,"github_ci"),
                    patch.object(a.subprocess,"check_output",side_effect=lambda *x,**kw:json.dumps(self.old).encode()),
                    patch.object(a.subprocess,"run",side_effect=call),
                    patch.object(a.Path,"read_bytes",return_value=a.reconciliation_manifest(self.args[2]))):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_limited_reconciliation(self):
        a.reconcile_subset(*self.args)
        self.assertEqual(self.step,2)
        finishes=[(v["run_id"],v["outcome"],v["final"]) for k,v in self.events if k=="finish_goal_release"]
        self.assertEqual(finishes,[(a.SCOPED_PREVIOUS,"failure",False),("210","success",True)])
        self.assertEqual(self.row["status"],"COMPLETED")

    def test_wrong_prior_or_purpose_is_rejected_before_claim(self):
        for field,value in [("runId","107"),("candidateSha","e"*40),("ordersEnabled",False),("ciRunId","211")]:
            with patch.dict(self.claim,{field:value}),self.assertRaises(ValueError):
                a.reconcile_subset(*self.args)
        for field,value in [("head_branch","other"),("run_attempt",2),("conclusion","success")]:
            with patch.dict(self.old,{field:value}),self.assertRaises(ValueError):
                a.reconcile_subset(*self.args)
        self.assertFalse(self.step)
        self.assertTrue(all(k=="get_goal_status" for k,v in self.events))

    def test_cannot_report_completion_on_insufficient_evidence(self):
        self.result["flatReads"]=2
        with self.assertRaises(ValueError):a.reconcile_subset(*self.args)
        self.assertFalse(any(k=="finish_goal_release" and v["final"] for k,v in self.events))


class LimitedApproval(unittest.TestCase):
    def test_completed_subset_is_not_a_current_release(self):
        self.assertNotEqual(a.COMPLETED_SUBSET,a.SUBSET_ID)
        with self.assertRaises(ValueError):
            a.subset_release(*self.args[:-1],"subset,"+a.COMPLETED_SUBSET)
        for limited in (False,True):
            with self.assertRaises(ValueError):
                a.paired_document(a.COMPLETED_SUBSET,0,self.plan,subset=limited)
        self.bridge.assert_not_called()
        self.ssh.assert_not_called()

    def setUp(self):
        self.plan = "a"*64
        self.args = [["ssh"], "apply", self.plan, "81", "77", "b"*40, "subset,"+a.SUBSET_ID]
        self.doc = a.subset_manifest(self.plan)
        g = json.loads(self.doc)
        g.update(fingerprint=a.SUBSET_FP, safeguardProfile="FAIL_CLOSED_SIGNED_ROOT_V1")
        self.row = dict(id=a.SUBSET_ID, goal=g, requestActor=a.REPO.split("/")[0],
                        status="APPROVED", approvedAt=1, ordersEnabled=True, planSha256=a.SUBSET_FP,
                        operation=a.SUBSET_OP, scope=a.SUBSET_SCOPE)
        self.grant = dict(goalId=a.SUBSET_ID, goalFingerprint=a.SUBSET_FP, candidateSha=self.args[5],
                          ciRunId="77", runId="81", planSha256=a.sha(self.doc), token="offline",
                          signedPlanSha256=self.plan, ordersEnabled=True)
        self.proof = dict(planSha256=self.plan, runId="81", authorityUnchanged=True,
                          protectionsVerified=True, ordersSent=0, cancelsSent=0, positionChangesSent=0,
                          goalId=a.SUBSET_ID, goalFingerprint=a.SUBSET_FP, candidateSha=self.args[5],
                          ciRunId="77", memberCount=5, until=a.SUBSET_END, holdPreserved=True,
                          otherScopesUnchanged=True, ddContinuous=True, rollbackVerified=True,
                          privateCiVerified=True, scopeVerified=True, readbackVerified=True,
                          previousBoot="c"*64, termPlan="d"*64, privateCiDigest="e"*64)
        self.load = self.enterContext(patch.object(a.Path, "read_bytes", return_value=self.doc))
        self.bridge = self.enterContext(patch.object(a, "bridge", side_effect=lambda kind, **kw: {
            "get_goal_status": {"approval": self.row}, "claim_goal_release": self.grant,
            "finish_goal_release": {}}[kind]))
        self.ssh = self.enterContext(patch.object(a.subprocess, "run"))
        self.ssh.side_effect = [self.response("PREFLIGHT"), self.response("APPLY")]
        def exchange(argv, initial, ready, renew):
            self.assertEqual(initial, ["offline"])
            self.assertEqual(ready, dict(phase="READY_FOR_SCOPED_SIGNATURE", memberCount=5, goalId=a.SUBSET_ID,
                                         ordersEnabled=True, planSha256=self.plan, runId="81", ciRunId="77",
                                         candidateSha=self.args[5]))
            self.row.update(status="DISPATCHED", goalActiveClaim=dict(runId="81", ciRunId="77",
                planSha256=a.sha(self.doc), candidateSha=self.args[5], ordersEnabled=True))
            self.row["goalActiveClaim"].update(self.drift)
            self.grant.update(token=self.next_token)
            self.assertEqual(renew(), ["fresh"])
            return self.ssh(argv, input=b"fresh").stdout
        self.drift = {}
        self.next_token = "fresh"
        self.phase = self.enterContext(patch.object(a, "phase_exchange", side_effect=exchange))

    def response(self, stage, **updates):
        return Mock(stdout=json.dumps(dict(self.proof, status=stage+"_PASS", **updates)).encode())

    def test_read_only(self):
        self.args[1] = "preflight"
        a.subset_release(*self.args)
        self.assertEqual(self.bridge.call_count, 2)
        self.assertEqual(self.ssh.call_args.kwargs["input"], b"")

    def test_verified_once(self):
        a.subset_release(*self.args)
        self.assertEqual([c.args[0] for c in self.bridge.call_args_list],
                         ["get_goal_status", "get_goal_status", "claim_goal_release", "get_goal_status",
                          "claim_goal_release", "finish_goal_release"])
        self.assertEqual(self.bridge.call_args_list[2], self.bridge.call_args_list[4])
        self.assertEqual([c.kwargs["input"] for c in self.ssh.call_args_list], [b"", b"fresh"])
        self.assertTrue(self.bridge.call_args.kwargs["final"])
        self.assertEqual(self.bridge.call_args.kwargs["outcome"], "success")

    def test_unpublished_exact_only(self):
        claim = dict(runId="67",ciRunId="61",candidateSha="9"*40,planSha256="d"*64,ordersEnabled=True)
        check = dict(unusedVerified=True,unissuedClaim=claim)
        job = dict(id=67,repository=dict(full_name=a.REPO),head_branch="master",head_sha="9"*40,
                   path=".github/workflows/disdex-sealed-approval.yml",event="workflow_dispatch",
                   status="completed",conclusion="failure",run_attempt=1,actor=dict(login=a.REPO.split("/")[0]))
        a.check_unpublished_subset(check,job,claim,"81")
        for key in job:
            with self.assertRaises((TypeError,KeyError,ValueError)):
                a.check_unpublished_subset(check,dict(job,**{key:None}),claim,"81")
        for key in claim:
            with self.assertRaises(ValueError):
                a.check_unpublished_subset(check,job,dict(claim,**{key:None}),"81")
        for value in (dict(unusedVerified=False),dict(unissuedClaim=None)):
            with self.assertRaises(ValueError):
                a.check_unpublished_subset(dict(check,**value),job,claim,"81")
        with self.assertRaises(ValueError):
            a.check_unpublished_subset(check,job,claim,"67")

    def test_do_not_close_without_proof(self):
        self.row.update(status="DISPATCHED",goalActiveClaim={"runId":"67"})
        with patch.object(a.subprocess,"check_output",return_value=b"{}"), self.assertRaises(ValueError):
            a.subset_release(*self.args)
        self.assertEqual([c.args[0] for c in self.bridge.call_args_list],["get_goal_status"])

    def test_do_not_refresh_another_run(self):
        self.drift = {"runId": "other"}
        with self.assertRaises(ValueError):
            a.subset_release(*self.args)
        self.assertEqual(self.bridge.call_args.args[0], "get_goal_status")

    def test_never_reuse_grant(self):
        self.next_token = "offline"
        with self.assertRaises(ValueError):
            a.subset_release(*self.args)
        self.assertEqual(self.bridge.call_args.args[0], "claim_goal_release")

    def test_no_pair_use(self):
        with self.assertRaises(ValueError):
            a.paired_document(a.SUBSET_ID, 0, self.plan)
        for param in ("subset,other", "subset,"+a.SUBSET_ID+",extra"):
            with self.assertRaises(ValueError):
                a.subset_release(*self.args[:-1], param)
        self.ssh.assert_not_called()

    def test_refuse_unapproved_or_mixed(self):
        for item in (dict(status="PENDING"), dict(goalActiveClaim={"runId":"99"}),
                     dict(requestActor="other"), dict(scope="extra"), dict(ordersEnabled=False)):
            with patch.dict(self.row, item), self.assertRaises(ValueError):
                a.subset_release(*self.args)
        for doc in (self.doc+b"\n", a.subset_manifest("f"*64)):
            self.load.return_value = doc
            with self.assertRaises(ValueError):
                a.subset_release(*self.args)
        self.ssh.assert_not_called()

    def test_no_claim_on_invalid_preflight(self):
        for patching in (dict(until=a.SUBSET_END+1), dict(memberCount=6), dict(ddContinuous=False),
                         dict(ordersSent=False), dict(holdPreserved=False), dict(cancelsSent=1),
                         dict(privateCiVerified=False), dict(otherScopesUnchanged=False)):
            self.ssh.side_effect = [self.response("PREFLIGHT", **patching)]
            with self.assertRaises(ValueError):
                a.subset_release(*self.args)
        self.assertEqual({c.args[0] for c in self.bridge.call_args_list}, {"get_goal_status"})

    def test_no_finalization_on_unknown_result(self):
        for bad in (TimeoutError(), self.response("APPLY", readbackVerified=False),
                    self.response("APPLY", previousBoot="e"*64)):
            self.row.update(status="APPROVED", goalActiveClaim=None)
            self.grant.update(token="offline")
            self.ssh.side_effect = [self.response("PREFLIGHT"), bad]
            with self.assertRaises((TimeoutError, ValueError)):
                a.subset_release(*self.args)
        self.assertNotIn("finish_goal_release", [c.args[0] for c in self.bridge.call_args_list])

    def test_boot_isolation(self):
        script = a.subset_boot()
        compile(script, "isolated", "exec")
        self.assertIn('check("scopeOnly" not in packet)', a.BOOT)
        policy = script[script.index("only_id,only_fp"):script.index('if mode.startswith("return-')]
        p = dict(json.loads(self.doc), **self.proof)
        for k in ("scopeOnly","signedBeforeAfter","preserveCumulativeDd","preserveGlobalHold",
                  "preservePositions","preserveOtherProcesses","preserveStops","noRiskReset",
                  "checkRollback","noScopeIncrease"):
            p[k] = True
        def verify(**changes):
            exec(policy, dict(packet=dict(p, **changes), check=a.check, mode="apply", pair=[], re=a.re))
        verify()
        for change in (dict(scopeOnly=1), dict(until=a.SUBSET_END+1), dict(memberCount=6),
                       dict(maintenanceOnly=True), dict(preserveCumulativeDd=False),
                       dict(goalFingerprint="f"*64), dict(checkRollback=False)):
            with self.assertRaises(ValueError):
                verify(**change)


class LimitedRestore(unittest.TestCase):
    def setUp(self):
        self.req = "isolated," + a.ISOLATED_ID
        self.doc = json.loads(a.Path("docs/implementation/goal-campaigns", a.ISOLATED_ID+".json").read_bytes())
        self.plan = self.doc["executionPlanSha256"]
        self.g = dict(self.doc, fingerprint=self.doc["goalFingerprint"])
        self.row = dict(id=a.ISOLATED_ID, status="APPROVED", approvedAt=1, planSha256=self.g["fingerprint"], goal=self.g)

    def test_exact_binding(self):
        with patch.object(a, "bridge", return_value={"approval": self.row}):
            self.assertEqual(a.isolated_document(self.plan, self.req), self.doc)
            self.assertIn('check("isolatedRestore" not in packet)', a.BOOT)
            self.assertNotIn('check("isolatedRestore" not in packet)', a.isolated_boot(self.doc))
            compile(a.isolated_boot(self.doc), "<isolated>", "exec")
            for req, plan in ((self.req, "f"*64), ("subset,"+a.SUBSET_ID, self.plan)):
                with self.assertRaises(ValueError):
                    a.isolated_document(plan, req)
            for key, value in (("status","PENDING"), ("goalActiveClaim", {"runId":"any"}),
                               ("goal",dict(self.g, fingerprint="0"*64))):
                with patch.object(a, "bridge", return_value={"approval": dict(self.row, **{key:value})}):
                    with self.assertRaises(ValueError):
                        a.isolated_document(self.plan, self.req)

    def test_requires_inspection_before_claim(self):
        with patch.object(a, "bridge",return_value={"approval":self.row}), patch.object(a,"grant_for") as grant, \
             patch.object(a.subprocess,"run",return_value=Mock(stdout=b'{}')):
            with self.assertRaises(ValueError):
                a.isolated_release([], "apply", self.plan, "4", "2", "a"*40, self.req)
            grant.assert_not_called()

    def test_zero_authority(self):
        def response(phase, count, allow):
            return Mock(stdout=json.dumps(dict(status=phase+"_PASS", planSha256=self.plan,runId="4",
                authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                goalId=a.ISOLATED_ID,candidateSha="a"*40,ciRunId="2",ordersEnabled=allow,
                reviewCount=count,readbackVerified=phase=="APPLY",ddContinuous=True,holdPreserved=True,
                privateCiVerified=True,scopeVerified=True,otherScopesUnchanged=True)).encode())
        with patch.object(a, "bridge",return_value={"approval":self.row}), patch.object(a,"grant_for") as grant, \
             patch.object(a.subprocess,"run") as call:
            grant.return_value.__enter__.return_value="fixture"
            for count,allow in [(0,False),(2,False),(1,True),(True,False),(1,False)]:
                call.side_effect=[response("PREFLIGHT",0,False),response("APPLY",count,allow)]
                def attempt():a.isolated_release([], "apply", self.plan, "4", "2", "a"*40, self.req)
                if type(count) is int and count==1 and not allow:
                    attempt()
                else:
                    with self.assertRaises(ValueError):attempt()
                self.assertIs(grant.call_args.kwargs["enabled"],False)


class IndependentPreparation(unittest.TestCase):
    def setUp(self):
        self.req = "independent," + a.COMPLETED_SUBSET
        self.raw = b'{"checkRollback":true,"executionPlanSha256":"1a0735163f4172e29f715ae1b9d99e55e7198026b59e3c32cc6b644be9d32928","executorSha256":"35cfffa9cf3c0a8994c6fe3809ca0f303b6b10b901b6a8a3b5b74bff3a6c77d4","goalFingerprint":"36bf22bb486c2652f5ee33e897af45295a99d0fbd1782d922f86f6c86006e02b","independentCertification":true,"independentPreparation":true,"kind":"SWITCH_STRATEGY_LOGIC","noPermitChange":true,"noRestart":true,"noRiskReset":true,"operation":"STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE","ordersEnabled":false,"otherScopesUnchanged":true,"preserveAuthority":true,"preserveCumulativeDd":true,"preserveGlobalHold":true,"preservePositions":true,"preserveStops":true,"safeguards":{"enforceSharedRisk":true,"failClosed":true,"noTestOrders":true,"protectExistingStops":true,"rollbackOnFailure":true,"signedVenueReconciliation":true},"schema":"disdex-owner-purpose-release/v1","scope":"STABLE4_SCOPED_RUNNERS","sealedRelease":true,"signedBeforeAfter":true,"sourceBinding":"GITHUB_RUN_HEAD_SHA","strategyId":"sealed-8a4cd3a405e097a85c64dfd70e4c0ea2db04d80165bd539303c0a82320ce7cc7","subject":"STABLE4_SCOPED_RUNNERS","target":"professional-dismanager.net"}'
        self.doc = json.loads(self.raw)
        mock_doc = patch.object(a.Path, "read_bytes", return_value=self.raw)
        mock_doc.start()
        self.addCleanup(mock_doc.stop)
        self.plan = self.doc["executionPlanSha256"]
        self.g = dict(self.doc, fingerprint=self.doc["goalFingerprint"], safeguardProfile="FAIL_CLOSED_SIGNED_ROOT_V1")
        self.row = dict(id=a.COMPLETED_SUBSET, requestActor=a.REPO.split("/")[0], ordersEnabled=True,
                        scope=a.SUBSET_SCOPE, operation=a.SUBSET_OP, status="APPROVED", approvedAt=1, planSha256=self.g["fingerprint"], goal=self.g)

    def test_exact_binding(self):
        with patch.object(a, "bridge", return_value={"approval": self.row}):
            self.assertEqual(a.independent_document(self.plan, self.req), self.doc)
            self.assertIn('check("independentPreparation" not in packet)', a.BOOT)
            self.assertNotIn('check("independentPreparation" not in packet)', a.independent_boot(self.doc))
            compile(a.independent_boot(self.doc), "<isolated>", "exec")
            for req, plan in ((self.req, "f"*64), ("subset,"+a.COMPLETED_SUBSET, self.plan)):
                with self.assertRaises(ValueError):
                    a.independent_document(plan, req)
            for key, value in (("status","PENDING"), ("goalActiveClaim", {"runId":"any"}),
                               ("goal",dict(self.g, fingerprint="0"*64))):
                with patch.object(a, "bridge", return_value={"approval": dict(self.row, **{key:value})}):
                    with self.assertRaises(ValueError):
                        a.independent_document(self.plan, self.req)

    def test_requires_inspection_before_claim(self):
        with patch.object(a, "bridge",return_value={"approval":self.row}), patch.object(a,"grant_for") as grant, \
             patch.object(a.subprocess,"run",return_value=Mock(stdout=b'{}')):
            with self.assertRaises(ValueError):
                a.independent_release([], "apply", self.plan, "4", "2", "a"*40, self.req)
            grant.assert_not_called()

    def test_zero_authority(self):
        def response(phase, count, allow):
            return Mock(stdout=json.dumps(dict(status=phase+"_PASS", planSha256=self.plan,runId="4",
                authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                goalId=a.COMPLETED_SUBSET,candidateSha="a"*40,ciRunId="2",ordersEnabled=allow,
                reviewCount=count,readbackVerified=phase=="APPLY",ddContinuous=True,holdPreserved=True,
                privateCiVerified=True,scopeVerified=True,otherScopesUnchanged=True)).encode())
        with patch.object(a, "bridge",return_value={"approval":self.row}), patch.object(a,"grant_for") as grant, \
             patch.object(a.subprocess,"run") as call:
            grant.return_value.__enter__.return_value="fixture"
            for count,allow in [(0,False),(2,False),(1,True),(True,False),(1,False)]:
                call.side_effect=[response("PREFLIGHT",0,False),response("APPLY",count,allow)]
                def attempt():a.independent_release([], "apply", self.plan, "4", "2", "a"*40, self.req)
                if type(count) is int and count==1 and not allow:
                    attempt()
                else:
                    with self.assertRaises(ValueError):attempt()
                self.assertIs(grant.call_args.kwargs["enabled"],False)
                self.assertIs(grant.call_args.kwargs["complete"],False)
