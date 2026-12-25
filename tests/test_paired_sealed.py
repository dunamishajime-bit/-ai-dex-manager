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
                r["goalActiveClaim"]=dict(runId=kw["run_id"],planSha256=kw["plan_sha256"])
                if failure=="timeout" and goal_id==ids[1]:raise TimeoutError
                return dict(goalId=goal_id,goalFingerprint=r["planSha256"],planSha256=kw["plan_sha256"],
                            candidateSha=kw["target_sha"],ciRunId=kw["ci_run_id"],runId=kw["run_id"],
                            signedPlanSha256="bad" if failure=="binding" else kw["execution_plan_sha256"],
                            token="example",ordersEnabled=True)
            self.assertEqual(action,"finish_goal_release")
            self.done.append((goal_id,kw["outcome"]))
        with patch.object(relay,"bridge",api),patch.object(Path,"read_bytes",lambda p:json.dumps(docs[p.stem]).encode()),patch.object(relay.subprocess,"run") as ssh:
            ssh.return_value.stdout=json.dumps(dict(status=mode.upper()+"_PASS",runId="1",planSha256=plans[0],
                authorityUnchanged=True,protectionsVerified=True,ordersSent=0,cancelsSent=0,positionChangesSent=0,
                pairedPlanSha256=plans[1],candidateSha="c"*40,bothScopesVerified=True,ddContinuityVerified=failure!="dd"))
            if failure=="lost": ssh.side_effect=TimeoutError
            self.send=ssh
            relay.paired(["ssh"],mode,plans[0],"1","2","c"*40,",".join(ids+[plans[1]]))
            self.assertEqual(len(json.loads(ssh.call_args.kwargs["input"])),2 if mode=="apply" else 0)

    def setUp(self):
        self.done,self.claim=[],[]
    def test_invalid(self):
        for reason in ("scope","pending","timeout","binding","dd","lost"):
            with self.subTest(reason=reason):
                self.setUp()
                with self.assertRaises((TimeoutError,ValueError)): self.simulate(reason)
                self.assertEqual(self.send.call_count,int(reason in ("dd","lost")))
                self.assertEqual(self.done,[] if reason in ("dd","lost") else [(g,"failure") for g in reversed(self.claim)])
    def test_preflight(self):
        self.simulate(mode="preflight")
        self.assertEqual(self.claim,[])
    def test_both(self):
        self.simulate()
        self.assertEqual(len(self.done),2)
        self.assertEqual(self.done,[(g,"success") for g in reversed(self.claim)])
if __name__=="__main__": unittest.main()
