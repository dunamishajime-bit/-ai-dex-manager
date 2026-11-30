import hashlib,json,pathlib,unittest,math
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class OverdueGrossFeeAttribution(unittest.TestCase):
    def test_receipt(self):
        a=json.loads((D/"STABLE4_T13_OVERDUE_GROSS_FEE_ATTRIBUTION_20261130.json").read_bytes())
        self.assertEqual(a["sourceReportSha256"],sha(D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json"))
        self.assertEqual(a["sourceAuditSha256"],sha(D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_AUDIT_20261130.json"))
        self.assertFalse(a["orderAuthority"]);self.assertFalse(a["adopted"]);self.assertFalse(a["fullNativeSevenRunnerBt"])
        self.assertEqual(a["totalMtmRows"],840968);self.assertEqual(a["totalDriftRows"],921)
        self.assertEqual(a["totalEpisodes"],65);self.assertEqual(a["sameActiveSetRows"],921);self.assertEqual(a["changedActiveSetRows"],0)
        self.assertEqual(a["byCap"],{"cryptoGross":776,"stockGross":0,"gross":145})
        self.assertEqual(len(a["feePairs"]),4)
        for p in a["feePairs"].values():
            self.assertAlmostEqual(sum(r["totalMtmDelta"] for r in p["byRunner"].values()),p["equityDelta"],places=6)
            for r in p["byRunner"].values():
                self.assertAlmostEqual(r["commonNetPnlDelta"]+r["only10NetPnl"]-r["only30NetPnl"]+r["terminalMtmDelta"],r["totalMtmDelta"],places=6)
        p=a["feePairs"]["PROXY-CURRENT_EQUITY"];self.assertEqual(p["byRunner"]["V4"]["closed10"],712);self.assertEqual(p["byRunner"]["V4"]["closed30"],63)
        self.assertIsNotNone(p["byRunner"]["V4"]["firstDd30"]);self.assertIsNone(p["byRunner"]["V4"]["firstDd10"])
        for z in a["arms"].values():
            self.assertEqual(sum(x["rows"] for x in z["episodes"]),z["driftRows"])
            self.assertEqual(z["changedActiveSetRows"],0)
            for x in z["firstCapCrossings"]:self.assertAlmostEqual(x["ratio"]-x["previousRatio"],x["exposureTerm"]+x["equityTerm"],places=9)
if __name__=="__main__":unittest.main()
