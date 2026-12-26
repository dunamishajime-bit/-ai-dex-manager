import json,sys,unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"/"ops"/"deploy"))
import disdex_sealed_approval as r

class Closure(unittest.TestCase):
    def test_only_failed_orderless(self):
        gid="11111111-1111-4111-8111-111111111111"
        packet="b"*64
        raw=json.dumps(dict(goalFingerprint="f"*64,preparationOnly=True,ordersEnabled=False,
             sealedRelease=True,evidencePacketSha256=packet,preserveAuthority=True,
             independentCertification=True,safeguards=dict.fromkeys(r.GUARDS,True))).encode()
        a=dict(runId="7",ordersEnabled=False,candidateSha="a"*40,ciRunId="12",planSha256=r.sha(raw))
        prior=dict(id=7,repository=dict(full_name=r.REPO),head_branch="master",head_sha=a["candidateSha"],
            path=".github/workflows/disdex-sealed-approval.yml",event="workflow_dispatch",
            actor=dict(login=r.REPO.split("/")[0]),run_attempt=1,status="completed",conclusion="failure")
        row=dict(id=gid,status="DISPATCHED",approvedAt=1,goalActiveClaim=a,goal=dict(fingerprint="f"*64),planSha256="f"*64)
        with patch.object(r,"bridge") as api,patch.object(r,"github_ci"),patch.object(Path,"read_bytes",return_value=raw),patch.object(r.subprocess,"check_output") as get:
            api.return_value=dict(approval=row)
            for obj,key,val in [(prior,"status","waiting"),(prior,"conclusion","success"),(prior,"run_attempt",2),(prior,"head_sha","b"*40),(a,"ordersEnabled",True),(a,"runId","8"),(a,"planSha256","d"*64)]:
                orig=obj[key];obj[key]=val
                get.return_value=json.dumps(prior)
                with self.assertRaises(Exception):r.finish_failed_preparation("close-evidence,"+gid+",7",packet)
                obj[key]=orig
            self.assertTrue(all(c.args[0]=="get_goal_status" for c in api.call_args_list))
            get.return_value=json.dumps(prior)
            api.side_effect=[dict(approval=row),dict(goalId=gid,status="APPROVED"),dict(approval=dict(id=gid,status="APPROVED"))]
            r.finish_failed_preparation("close-evidence,"+gid+",7",packet)
            api.assert_any_call("finish_goal_release",goal_id=gid,run_id="7",outcome="failure",final=False)

class PairClosure(unittest.TestCase):
    def test_signed_scope_and_return(self):
        ids=["1"*36,"2"*36]
        docs=[json.dumps(dict(executionPlanSha256=k*64)).encode() for k in "ab"]
        prior=dict(id=7,repository=dict(full_name=r.REPO),head_branch="master",head_sha="c"*40,
            path=".github/workflows/disdex-sealed-approval.yml",event="workflow_dispatch",
            actor=dict(login=r.REPO.split("/")[0]),run_attempt=1,status="completed",conclusion="failure")
        claims=[dict(runId="7",candidateSha="c"*40,ordersEnabled=True,ciRunId="9",planSha256=r.sha(d)) for d in docs]
        report=dict(status="ROLLBACK-CHECK_PASS",runId="7",candidateSha="c"*40,planSha256="a"*64,pairedPlanSha256="b"*64,
            authorityUnchanged=True,protectionsVerified=True,bothScopesVerified=True,ddContinuityVerified=True,
            ordersSent=0,cancelsSent=0,positionChangesSent=0)
        for changes in ({"ddContinuityVerified":False},{"ordersSent":1},{"runId":"8"},{}):
            done=[]
            def bridge(action,goal_id,**kw):
                if action=="finish_goal_release":
                    self.assertEqual(kw,dict(run_id="7",outcome="failure",final=False))
                    done.append(goal_id)
                    return dict(goalId=goal_id,status="APPROVED")
                self.assertEqual(action,"get_goal_status")
                if goal_id in done:return dict(approval=dict(id=goal_id,status="APPROVED"))
                return dict(approval=dict(status="DISPATCHED",goalActiveClaim=claims[ids.index(goal_id)]))
            with patch.object(r,"bridge",bridge),patch.object(r,"paired_document"),patch.object(r,"github_ci"),patch.object(Path,"read_bytes",side_effect=docs),patch.object(r.subprocess,"check_output",side_effect=[json.dumps(prior),*docs]),patch.object(r.subprocess,"run") as run:
                run.return_value.stdout=json.dumps(dict(report,**changes))
                args=(["ssh"],",".join(ids+["b"*64,"7"]),"a"*64)
                if changes:
                    with self.assertRaises(ValueError):r.close_pair(*args)
                else:r.close_pair(*args)
                self.assertEqual(done,[] if changes else ids)

    def test_return_claim_deadline(self):
        valid=dict(claimedAt=1)
        r.check_expired([valid,valid],1800001)
        for bad in ([valid],[valid,{}],[valid,dict(claimedAt=2)],[valid,dict(claimedAt=True)]):
            with self.assertRaises(ValueError):r.check_expired(bad,1800001)
    def test_return_without_receipt_never_claims(self):
        with patch.object(r,"failed_pair",side_effect=ValueError),patch.object(r,"grant_for") as grant:
            with self.assertRaises(ValueError):r.paired([],"apply","0"*64,"7","8","a"*40,"return,invalid")
            grant.assert_not_called()
