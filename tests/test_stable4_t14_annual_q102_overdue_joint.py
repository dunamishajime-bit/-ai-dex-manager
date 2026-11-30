import ast,gzip,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class Q102OverdueJoint(unittest.TestCase):
    def test_receipts(self):
        p=D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_AUDIT_20261130.json").read_bytes())
        t=D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_TAPE_20261130.json.gz"
        self.assertEqual(sha(p),a["reportSha256"])
        self.assertEqual(sha(t),a["candidateTapeSha256"]);self.assertEqual(sha(t),s["inputReceipt"]["candidateTapeSha256"])
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"]);self.assertFalse(s["actualVenueFillCertified"]);self.assertFalse(s["overdueAdopted"])
        self.assertEqual(s["period"],[1759276800000,1790812800000])
        c=json.loads(gzip.decompress(t.read_bytes()))["candidates"];self.assertEqual(len(c),2886)
        q=[x for x in c if x["runner"]=="Q102"];self.assertEqual(len(q),459);self.assertEqual(sum(x["unknownFrom"] is not None for x in q),0)
        comp=s["inputReceipt"]["overdueComparison"];self.assertEqual(comp,a["comparison"]);self.assertEqual(len(comp["changed"]),34);self.assertEqual(comp["unchanged"],425);self.assertEqual(comp["maxDelayMs"],3600000);self.assertEqual(comp["extraFundingEvents"],1)
        self.assertEqual(len(s["results"]),8);self.assertEqual(a["mtmRows"],840968)
        self.assertEqual(sum(x["markGrossBreachRows"] for x in s["results"]),921)
        for z in s["results"]:
            r=a["arms"][f'{z["variant"]}-{z["bps"]}-{z["mode"]}']
            self.assertIsNone(z["unresolved"]);self.assertIsNone(r["firstUnknownTs"])
            self.assertEqual(z["lastKnownTs"],1790812800000);self.assertEqual(r["notEvaluatedCandidates"],0)
            self.assertEqual(r["entryGrossBreaches"],0);self.assertEqual(r["admissionsAfterObservedDd30"],0)
            self.assertAlmostEqual(z["finalEquity"],r["finalEquity"],places=6)
    def test_scripts(self):
        for n in ("stable4_t14_annual_q102_overdue_joint.py","stable4_t14_annual_q102_overdue_joint_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf-8"))
if __name__=="__main__":unittest.main()
