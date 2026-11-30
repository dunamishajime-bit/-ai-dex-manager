import ast,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class AnnualEntryHeadroom(unittest.TestCase):
    def test_receipt(self):
        p=D/"STABLE4_T13_ANNUAL_ENTRY_HEADROOM_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T13_ANNUAL_ENTRY_HEADROOM_AUDIT_20261130.json").read_bytes())
        self.assertEqual(sha(p),a["reportSha256"])
        self.assertEqual(s["baselineReportSha256"],sha(D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json"))
        self.assertEqual(s["inputReceipt"]["candidateTapeSha256"],sha(D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_TAPE_20261130.json.gz"))
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["headroomAdopted"]);self.assertFalse(s["overdueAdopted"]);self.assertFalse(s["fullNativeSevenRunnerBt"])
        self.assertEqual(s["entryCaps"],{"crypto":2.85,"stock":3.8,"total":4.0375})
        self.assertEqual(a["mtmRows"],420484);self.assertEqual(len(a["comparisons"]),4)
        self.assertEqual(sum(x["entryClockChecks"] for x in a["comparisons"]),2737)
        for z in s["results"]:
            r=a["arms"][f'{z["variant"]}-{z["bps"]}-{z["mode"]}']
            self.assertEqual(r["entryGrossBreaches"],0);self.assertEqual(r["admissionsAfterObservedDd30"],0)
            self.assertEqual(z["markGrossBreachRows"],59);self.assertGreater(z["runnerMaxDd"]["Q102"],.30)
            self.assertAlmostEqual(z["finalEquity"],r["finalEquity"],places=6)
        self.assertTrue(all(c["headroomDd"]<c["baseDd"] for c in a["comparisons"]))
    def test_scripts(self):
        for n in ("stable4_t13_annual_entry_headroom.py","stable4_t13_annual_entry_headroom_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf-8"))
if __name__=="__main__":unittest.main()
