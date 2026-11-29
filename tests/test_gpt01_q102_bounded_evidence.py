import gzip,json,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1]/"docs/research/stable4-dd30-gpt01/q102"
def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())
class Q102Evidence(unittest.TestCase):
    def test_annual_readiness_and_independent_candidates(self):
        s=read(D/"T05-summary.json")
        a=read(D/"T05-annual-clock-candidates.json.gz")
        self.assertEqual(len(a["decisions"]),8760)
        self.assertEqual([r["t"] for r in a["decisions"]],list(range(1759276800000,1790812800000,3600000)))
        self.assertEqual(s["statusCounts"]["BLOCKED_REQUIRED_225D_SOURCE"],7818)
        self.assertEqual(len(a["candidateModels"]),38)
        self.assertEqual(sum(r["status"]=="NATIVE_CANDIDATE" for r in a["decisions"]),38)
        self.assertFalse(s["fullNativeBt"])
        self.assertFalse(a["venueFillCertified"])
        for r in a["candidateModels"]:
            self.assertEqual(r["signal"]["dataCutoffTs"],r["entryTs"]-3600000)
    def test_bounded_one_slot_accounting(self):
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                r=read(D/f"T05-{bps}-{mode}.json.gz")
                s=r["summary"]
                self.assertEqual((s["entered"],s["closed"]),(2,1))
                self.assertEqual(s["admissionCounts"]["ONE_SLOT_OCCUPIED"],34)
                self.assertTrue(s["unresolved"])
                self.assertIsNone(s["terminalMarkedEquity"])
                self.assertEqual(len(r["marks"]),105121)
                cash=10000.
                for tr in r["ledger"]:
                    p=tr["side"]*tr["quantity"]*(tr["exitPrice"]-tr["entryPrice"])
                    self.assertAlmostEqual(tr["netPnl"],p-tr["entryFee"]-tr["exitFee"]+tr["funding"],places=8)
                    self.assertTrue(tr["modelOnly"])
if __name__=="__main__":unittest.main()
