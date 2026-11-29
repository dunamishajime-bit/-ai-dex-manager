import ast,gzip,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class AnnualYahooJoint(unittest.TestCase):
    def test_joint_receipt(self):
        p=D/"STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T14_ANNUAL_YAHOO_JOINT_AUDIT_20261130.json").read_bytes())
        self.assertEqual(sha(p),a["reportSha256"])
        self.assertEqual(s["cryptoTapeSha256"],sha(D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"))
        self.assertEqual(s["cryptoSummarySha256"],sha(D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json"))
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"]);self.assertFalse(s["actualVenueFillCertified"])
        self.assertEqual(s["period"],[1759276800000,1790812800000])
        self.assertEqual(len(s["results"]),8);self.assertEqual(len(a["arms"]),8)
        self.assertEqual(sum(x["mtmRows"] for x in a["arms"].values()),840968)
        for x in s["results"]:
            k=f'{x["variant"]}-{x["bps"]}-{x["mode"]}';z=a["arms"][k]
            self.assertEqual(z["closed"],x["closed"]);self.assertEqual(z["wins"],x["wins"])
            for f in ("entryGrossBreaches","afterRunnerDD30","afterV52DailyTrip","markGrossBreachRows"):self.assertEqual(z[f],0)
            if x["variant"]=="PRIOR_VOLUME":self.assertEqual(z["stockPriorVolumeZero"],0);self.assertEqual(z["stockClosed"],6)
            self.assertAlmostEqual(z["funding"],x["funding"],places=6);self.assertAlmostEqual(z["fees"],x["fees"],places=6)
    def test_scripts(self):
        for n in ("stable4_t14_annual_yahoo_joint.py","stable4_t14_annual_yahoo_joint_audit.py"):ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf8"))
if __name__=="__main__":unittest.main()
