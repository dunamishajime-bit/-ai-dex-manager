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
