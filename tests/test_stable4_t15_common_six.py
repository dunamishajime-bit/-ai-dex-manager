"""Regression of six shared-market diagnostics, not full native certification."""
import hashlib,json,pathlib,unittest
D=pathlib.Path(__file__).resolve().parents[1]/"docs/research"
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","SQUEEZE","REVERSAL")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class CommonSix(unittest.TestCase):
    def test_all_regimes(self):
        t=json.loads((D/"STABLE4_T15_COMMON_SIX_MATRIX_20261130.json").read_bytes())
        self.assertFalse(t["fullSevenRunnerBt"]);self.assertFalse(t["orderAuthority"])
        self.assertEqual(len(t["results"]),24)
        self.assertEqual(t["mtmRows"],2522904)
        self.assertEqual(t["afterObservedRunnerDD30"],0);self.assertEqual(t["entryGrossBreaches"],0)
        for regime in REGIMES:
            p=D/f"STABLE4_T15_COMMON_SIX_{regime}_WALLET_20261130.json"
            q=D/f"STABLE4_T15_COMMON_SIX_{regime}_AUDIT_20261130.json"
            s=json.loads(p.read_bytes());a=json.loads(q.read_bytes())
            self.assertEqual(sha(p),a["reportSha256"]);self.assertEqual(t["files"][p.name],sha(p));self.assertEqual(t["files"][q.name],sha(q))
            self.assertFalse(s["fullSevenRunnerBt"]);self.assertFalse(s["orderAuthority"])
            self.assertEqual(s["seed"],202611272401);self.assertEqual(s["period"],[1759276800000,1790812800000])
            self.assertEqual(s["commonReceipt"]["V52ControlEntries"],0)
            self.assertEqual(len(s["results"]),4)
            for x in s["results"]:
                k=f'{regime}-{x["bps"]}-{x["mode"]}';z=a["arms"][k]
                self.assertEqual(z["candidateRows"],sum(s["candidateCounts"].values()))
                self.assertEqual(z["mtmRows"],105121)
                self.assertEqual(z["afterObservedRunnerDD30"],0);self.assertEqual(z["entryGrossBreaches"],0)
                self.assertEqual(z["closed"],x["closed"])
                self.assertEqual(z["terminalOpen"],x["terminalOpen"])
if __name__=="__main__":unittest.main()
