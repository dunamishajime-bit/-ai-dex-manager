import sys, unittest, json
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"/"ops"/"deploy"))
import disdex_sealed_approval as relay

class Pair(unittest.TestCase):
    def simulate(self, failure="",mode="apply"):
        ids=["11111111-1111-4111-8111-111111111111","22222222-2222-4222-8222-222222222222"]
        plans=["a"*64,"b"*64]
        data={}
        docs={}
        for n,g in enumerate(ids):
            scope=["STABLE4_SCOPED_RUNNERS","HYPE_TREND_LONG"][n]
            op=["STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE","SEALED_HYPE_STRATEGY_SWITCH"][n]
            fp=str(n)*64
            purpose=dict(fingerprint=fp,scope=scope,operation=op,kind="SWITCH_STRATEGY_LOGIC",subject=scope,
                         target=relay.DEPLOYMENT_TARGET,ordersEnabled=True,strategyId="sealed-"+plans[n])
            data[g]=dict(id=g,goal=purpose,status="APPROVED",approvedAt=10,ordersEnabled=True,planSha256=fp)
            docs[g]=dict(purpose,goalFingerprint=fp,schema="disdex-owner-purpose-release/v1",sourceBinding="GITHUB_RUN_HEAD_SHA",
                         sealedRelease=True,preserveAuthority=True,independentCertification=True,
                         executionPlanSha256=plans[n],safeguards=dict.fromkeys(relay.GUARDS,True))
        if failure=="scope": docs[ids[1]]["scope"]="OTHER"
        if failure=="pending": data[ids[1]]["status"]="PENDING"
        def api(action,goal_id,**kw):
            r=data[goal_id]
            if action=="get_goal_status":return {"approval":r}
            if action=="claim_goal_release":
                self.claim.append(goal_id)
                r["status"]="DISPATCHED"
                r["goalActiveClaim"]=dict(runId=kw["run_id"],planSha256=kw["plan_sha256"],
                                           ciRunId=kw["ci_run_id"],candidateSha=kw["target_sha"],ordersEnabled=True)
                if failure=="timeout" and goal_id==ids[1]:raise TimeoutError
                return dict(goalId=goal_id,goalFingerprint=r["planSha256"],planSha256=kw["plan_sha256"],
                            candidateSha=kw["target_sha"],ciRunId=kw["ci_run_id"],runId=kw["run_id"],
                            signedPlanSha256="bad" if failure=="binding" else kw["execution_plan_sha256"],
                            token="example"+str(len(self.claim)),ordersEnabled=True)
            self.assertEqual(action,"finish_goal_release")
            self.done.append((goal_id,kw["outcome"]))
        with patch.object(relay,"bridge",api),patch.object(Path,"read_bytes",lambda p:json.dumps(docs[p.stem]).encode()),patch.object(relay.subprocess,"run") as ssh:
            ssh.return_value.stdout=json.dumps(dict(status=mode.upper()+"_PASS",runId="1",planSha256=plans[0],
                authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                pairedPlanSha256=plans[1],candidateSha="c"*40,bothScopesVerified=True,ddContinuityVerified=failure!="dd"))
            receipt=ssh.return_value.stdout
            if mode=="apply":ssh.return_value.stdout=b"JOINT_EXECUTOR_VERIFIED\n"
            def exchange(argv,initial,expected,renew):
                if failure=="lost":raise TimeoutError
                self.assertEqual(len(set(initial+renew())),4)
                return receipt
            with patch.object(relay,"phase_exchange",side_effect=exchange) as phase:
                self.send=phase
                relay.paired(["ssh"],mode,plans[0],"1","2","c"*40,",".join(ids+[plans[1]]))
            if mode=="apply":
                ssh.assert_called_once()
                self.assertIn("inspect-joint",ssh.call_args.args[0][-1])
                self.assertEqual(ssh.call_args.kwargs["input"],b"")
            else:self.assertEqual(ssh.call_args.kwargs["input"],b"[]")


    def test_joint_wait_precedes_new_grants_and_does_not_extend_commit(self):
        import io
        for joint, deadline in ((True,4800),(False,800)):
            expected = dict(phase="READY_FOR_FRESH_JOINT_SIGNATURES") if joint else dict(phase="READY_FOR_FRESH_EVIDENCE_SIGNATURE",ordersEnabled=False)
            initial = ["old1","old2"] if joint else ["old1"]
            fresh = ["new1","new2"] if joint else ["new1"]
            with patch.object(relay.subprocess,"Popen") as proc, patch("queue.Queue") as q:
                child=proc.return_value
                child.stdin=io.BytesIO()
                child.stdout=io.BytesIO()
                child.returncode=0
                child.communicate.return_value=(b"ok",None)
                q.return_value.get.return_value=json.dumps(expected).encode()+b"\n"
                def renew():
                    q.return_value.get.assert_called_once_with(timeout=deadline)
                    return fresh
                self.assertEqual(relay.phase_exchange(["ssh"],initial,expected,renew),b"ok")
                child.communicate.assert_called_once_with(json.dumps(fresh).encode()+b"\n",timeout=120)

    def setUp(self):
        self.done,self.claim=[],[]
    def test_invalid(self):
        for reason in ("scope","pending","timeout","binding","dd","lost"):
            with self.subTest(reason=reason):
                self.setUp()
                with self.assertRaises((TimeoutError,ValueError)): self.simulate(reason)
                self.assertEqual(self.send.call_count,int(reason in ("dd","lost")))
                self.assertEqual(self.done,[] if reason in ("dd","lost") else [(g,"failure") for g in reversed(self.claim[:2])])
    def test_preflight(self):
        self.simulate(mode="preflight")
        self.assertEqual(self.claim,[])
    def test_both(self):
        self.simulate()
        self.assertEqual(len(self.done),2)
        self.assertEqual(self.claim[:2],self.claim[2:])
        self.assertEqual(self.done,[(g,"success") for g in reversed(self.claim[:2])])
    def test_pipe(self):
        cmd=[sys.executable,"-u","-c","import json;assert json.loads(input())==['a','b'];print('{}');assert json.loads(input())==['c','d'];print('ok')"]
        self.assertEqual(relay.phase_exchange(cmd,["a","b"],{},lambda:["c","d"]).strip(),b"ok")
        with self.assertRaises(ValueError):
            relay.phase_exchange(cmd,["a","b"],{"run":"wrong"},lambda:self.fail("renew"))
        with self.assertRaises(ValueError):
            relay.phase_exchange(cmd,["a","b"],{},lambda:["a","d"])



class Evidence(unittest.TestCase):
    def case(self,*,permission=False,grant=False,wrong_packet=False,published=False):
        gid="11111111-1111-4111-8111-111111111111"
        packet,proof,candidate="a"*64,"b"*64,"c"*40
        scope="STABLE4_SCOPED_RUNNERS"
        goal=dict(fingerprint="d"*64,scope=scope,operation="STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE",
                  kind="SWITCH_STRATEGY_LOGIC",subject=scope,target=relay.DEPLOYMENT_TARGET,
                  ordersEnabled=True,strategyId="sealed-"+("e"*64))
        record=dict(id=gid,goal=goal,status="APPROVED",approvedAt=1,ordersEnabled=True,planSha256=goal["fingerprint"])
        doc=dict(goal,goalFingerprint=goal["fingerprint"],schema="disdex-owner-purpose-release/v1",
                 sourceBinding="GITHUB_RUN_HEAD_SHA",sealedRelease=True,preserveAuthority=True,
                 independentCertification=True,executionPlanSha256=proof,safeguards=dict.fromkeys(relay.GUARDS,True),
                 ordersEnabled=permission,evidencePacketSha256=proof if wrong_packet else packet,preparationOnly=True)
        self.calls=[]
        def api(action,goal_id,**kw):
            self.assertEqual(goal_id,gid)
            if action=="get_goal_status":return dict(approval=record)
            if action=="claim_goal_release":
                self.assertIs(kw["orders_enabled"],False)
                self.assertEqual(kw["execution_plan_sha256"],proof)
                self.calls.append(action)
                claim=dict(runId="1",ciRunId="2",candidateSha=candidate,planSha256=kw["plan_sha256"],ordersEnabled=grant)
                record.update(status="DISPATCHED",goalActiveClaim=claim)
                return dict(**claim,token="mock"+str(len(self.calls)),goalId=gid,goalFingerprint=goal["fingerprint"],signedPlanSha256=proof)
            self.calls.append(kw["outcome"])
        def exchange(argv,initial,expected,renew):
            self.assertIs(expected["ordersEnabled"],False)
            self.assertEqual(initial+renew(),["mock1","mock2"])
            return json.dumps(dict(status="APPLY_PASS",runId="1",planSha256=packet,candidateSha=candidate,
                authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                ordersEnabled=False,liveCertificatePublished=published,evidencePlanSha256=proof))
        with patch.object(Path,"read_bytes",return_value=json.dumps(doc).encode()),patch.object(relay,"bridge",api),patch.object(relay,"phase_exchange",exchange):
            relay.prepare_evidence(["ssh"],"apply",packet,"1","2",candidate,"evidence,"+gid+","+proof)

    def test_nontrading(self):
        self.case()
        self.assertEqual(self.calls,["claim_goal_release"]*2+["success"])
        for k in ("permission","grant","wrong_packet","published"):
            with self.subTest(k=k), self.assertRaises(ValueError):self.case(**{k:True})
            self.assertNotIn("success",self.calls)

if __name__=="__main__": unittest.main()
