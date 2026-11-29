import hashlib,json,pathlib,unittest
D=pathlib.Path(__file__).resolve().parents[1]/"docs/research"
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","SQUEEZE","REVERSAL")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class SevenBasisMatrix(unittest.TestCase):
    def test_24_arms(self):
        t=json.loads((D/"STABLE4_T15_SEVEN_BASIS_MATRIX_20261130.json").read_bytes())
        self.assertFalse(t["fullNativeSevenRunnerBt"]);self.assertFalse(t["orderAuthority"]);self.assertTrue(t["allSevenModeled"])
        self.assertEqual(len(t["results"]),24);self.assertEqual(t["mtmRows"],2522904)
        for key in ("entryGrossBreaches","admissionsAfterObservedRunnerDD30","admissionsAfterV52DailyTrip"):self.assertEqual(t[key],0)
        for reg in REGIMES:
            p=D/f"STABLE4_T15_SEVEN_BASIS_{reg}_WALLET_20261130.json";q=D/f"STABLE4_T15_SEVEN_BASIS_{reg}_AUDIT_20261130.json"
            s=json.loads(p.read_bytes());a=json.loads(q.read_bytes())
            self.assertEqual(sha(p),a["reportSha256"]);self.assertEqual(sha(p),t["files"][p.name]);self.assertEqual(sha(q),t["files"][q.name])
            self.assertFalse(s["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"])
            self.assertEqual(s["period"],t["period"]);self.assertEqual(s["seed"],t["seed"])
            for x in s["results"]:
                z=a["arms"][f'{reg}-{x["bps"]}-{x["mode"]}']
                self.assertEqual(z["mtmRows"],105121)
                for key in ("entryGrossBreaches","admissionsAfterObservedRunnerDD30","admissionsAfterV52DailyTrip"):self.assertEqual(z[key],0)
if __name__=="__main__":unittest.main()
