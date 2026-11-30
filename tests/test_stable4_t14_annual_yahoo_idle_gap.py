import ast,gzip,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class IdleGapJoint(unittest.TestCase):
    def test_receipt(self):
        p=D/"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_AUDIT_20261130.json").read_bytes());rec=s["idleGapReceipt"]
        self.assertEqual(sha(p),a["reportSha256"]);self.assertEqual(rec,a["gapReceipt"])
        self.assertEqual(rec["sourceTapeSha256"],sha(D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"))
        self.assertEqual(rec["candidateTapeSha256"],sha(D/"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_TAPE_20261130.json.gz"))
        self.assertFalse(rec["adopted"]);self.assertFalse(rec["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"])
        self.assertEqual(len(rec["changedIds"]),28);self.assertEqual(rec["addedFundingEvents"],76)
        self.assertEqual(len(a["arms"]),8);self.assertEqual(sum(x["mtmRows"] for x in a["arms"].values()),840968)
        self.assertEqual(sum(x["equityDelta"]<0 for x in a["comparison"]),7)
        for r in a["arms"].values():
            for k in ("entryGrossBreaches","afterRunnerDD30","afterV52DailyTrip","markGrossBreachRows"):self.assertEqual(r[k],0)
        for r in a["comparison"]:self.assertLessEqual(r["equityDelta"],0)
    def test_scripts(self):
        for n in ("stable4_t14_annual_yahoo_idle_gap.py","stable4_t14_annual_yahoo_idle_gap_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf8"))
if __name__=="__main__":unittest.main()
