import hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
class AlignedBull(unittest.TestCase):
    def test_evidence(self):
        p=D/"STABLE4_T15_ALIGNED_BULL_WALLET_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T15_ALIGNED_BULL_AUDIT_20261130.json").read_bytes())
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),a["reportSha256"])
        self.assertFalse(s["fullSevenRunnerBt"]);self.assertFalse(s["orderAuthority"])
        self.assertEqual(s["candidateCounts"],{"V4":2402,"FET":44,"HYPE":46,"IDLE":1503})
        self.assertEqual(s["seed"],202611272401);self.assertEqual(len(a["arms"]),4)
        for r in s["results"]:
            k=f'BULL-{r["bps"]}-{r["mode"]}';x=a["arms"][k]
            self.assertEqual(x["admissionsAfterObservedRunnerDD30"],0)
            self.assertEqual(x["entryGrossBreaches"],0);self.assertEqual(x["mtmRows"],105121)
            self.assertEqual(x["closed"],r["closed"])
            self.assertGreater(r["maxDd"],.5)
if __name__=="__main__":unittest.main()
