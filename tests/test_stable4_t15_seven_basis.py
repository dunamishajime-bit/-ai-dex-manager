import hashlib,json,pathlib,unittest,ast
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
class SevenBasis(unittest.TestCase):
    def test_bull(self):
        p=D/"STABLE4_T15_SEVEN_BASIS_BULL_WALLET_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T15_SEVEN_BASIS_BULL_AUDIT_20261130.json").read_bytes())
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),a["reportSha256"])
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"])
        self.assertEqual(s["period"],[1759276800000,1790812800000]);self.assertEqual(len(s["results"]),4)
        self.assertEqual(sum(x["stockClosed"] for x in a["arms"].values()),607)
        self.assertEqual(sum(x["stockDailyTrips"] for x in a["arms"].values()),60)
        self.assertEqual(sum(x["stockDailyCloses"] for x in a["arms"].values()),67)
        for x in s["results"]:
            z=a["arms"][f'BULL-{x["bps"]}-{x["mode"]}']
            self.assertEqual(z["mtmRows"],105121);self.assertEqual(z["entryGrossBreaches"],0)
            self.assertEqual(z["admissionsAfterObservedRunnerDD30"],0);self.assertEqual(z["admissionsAfterV52DailyTrip"],0)
            self.assertAlmostEqual(sum(v["pnl"] for v in z["byRunner"].values())+10000,x["finalEquity"],places=6)
    def test_scripts(self):
        for n in ("stable4_t15_seven_basis_stress.py","stable4_t15_seven_basis_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf-8"))
if __name__=="__main__":unittest.main()
