"""T15 shared synthetic partial evidence regression; no native certification."""
import hashlib,json,pathlib,unittest,ast
ROOT=pathlib.Path(__file__).resolve().parents[1];DOC=ROOT/"docs/research"
class T15SharedPartial(unittest.TestCase):
    def test_summary_and_audit(self):
        p=DOC/"STABLE4_T15_SHARED_PARTIAL_WALLET_20261129.json";s=json.loads(p.read_bytes())
        a=json.loads((DOC/"STABLE4_T15_SHARED_PARTIAL_AUDIT_20261129.json").read_bytes())
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),a["reportSha256"])
        self.assertFalse(s["fullSevenRunnerBt"]);self.assertFalse(s["orderAuthority"]);self.assertTrue(s["syntheticOnly"])
        self.assertEqual(set(s["excluded"]),{"V4_OTHER_ROUTES","PENGU","Q102","V52"})
        self.assertEqual(len(s["results"]),16);self.assertEqual(len(a["arms"]),16)
        self.assertEqual(sum(x["all"] for x in a["candidateCounts"].values()),12338)
        self.assertEqual(len(a["sourcePins"]),10)
        for r in s["results"]:
            k=f'{r["regime"]}-{r["bps"]}-{r["mode"]}';x=a["arms"][k]
            self.assertEqual(x["admissionsAfterObservedDd30"],0);self.assertEqual(x["admissionsAfterOwnObservedDd30"],0)
            self.assertEqual(x["entryGrossBreaches"],0);self.assertEqual(x["observedGrossBreachRows"],0)
            self.assertEqual(x["mtmRows"],78337);self.assertGreater(x["maxDd"],.30)
            self.assertAlmostEqual(x["finalEquity"],r["finalEquity"],places=8)
            self.assertEqual(len(r["ledgerSha256"]),3)
        self.assertEqual(sum(x["mtmRows"] for x in a["arms"].values()),1253392)
    def test_python_scripts_parse(self):
        for n in ("stable4_t15_shared_partial_wallet.py","stable4_t15_shared_partial_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf-8-sig"))
if __name__=="__main__":unittest.main()
