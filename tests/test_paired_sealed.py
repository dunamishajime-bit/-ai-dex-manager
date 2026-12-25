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
            def exchange(argv,initial,expected,renew):
                if failure=="lost":raise TimeoutError
                self.assertEqual(len(set(initial+renew())),4)
                return ssh.return_value.stdout
            with patch.object(relay,"phase_exchange",side_effect=exchange) as phase:
                self.send=phase
                relay.paired(["ssh"],mode,plans[0],"1","2","c"*40,",".join(ids+[plans[1]]))
            if mode=="apply":ssh.assert_not_called()
            else:self.assertEqual(ssh.call_args.kwargs["input"],b"[]")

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
if __name__=="__main__": unittest.main()
