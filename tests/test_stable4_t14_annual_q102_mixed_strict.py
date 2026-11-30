import ast,gzip,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class MixedStrictJoint(unittest.TestCase):
    def test_receipts(self):
        p=D/"STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_20261130.json";s=json.loads(p.read_bytes())
        a=json.loads((D/"STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_AUDIT_20261130.json").read_bytes())
        t=D/"STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_TAPE_20261130.json.gz"
        self.assertEqual(sha(p),a["reportSha256"])
        self.assertEqual(sha(t),a["candidateTapeSha256"]);self.assertEqual(sha(t),s["inputReceipt"]["candidateTapeSha256"])
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"]);self.assertFalse(s["actualVenueFillCertified"])
        self.assertEqual(s["period"],[1759276800000,1790812800000]);self.assertEqual(s["inputReceipt"]["decisionClocks"],8760)
        c=json.loads(gzip.decompress(t.read_bytes()))["candidates"]
        self.assertEqual(len(c),2886);q=[x for x in c if x["runner"]=="Q102"];self.assertEqual(len(q),459)
        self.assertEqual(sum(x["unknownFrom"] is not None for x in q),34)
        self.assertEqual(sum(x["referenceVenue"]=="BINANCE" for x in q),55)
        self.assertEqual(len(s["results"]),8);self.assertEqual(len(a["arms"]),8)
        self.assertEqual(sum(x["mtmRows"] for x in a["arms"].values()),23536)
        for z in s["results"]:
            k=f'{z["variant"]}-{z["bps"]}-{z["mode"]}';r=a["arms"][k]
            self.assertIsNone(z["finalEquity"]);self.assertIsNone(r["finalEquity"])
            self.assertEqual(z["lastKnownTs"],1760159100000);self.assertEqual(r["firstUnknownTs"],1760159400000)
            self.assertEqual(z["notEvaluatedCandidates"],2813);self.assertEqual(r["entryGrossBreaches"],0);self.assertEqual(r["admissionsAfterObservedDd30"],0)
            self.assertAlmostEqual(r["lastKnownEquity"],z["lastKnownEquity"],places=6)
    def test_scripts(self):
        for n in ("stable4_t14_annual_q102_mixed_strict.py","stable4_t14_annual_q102_mixed_strict_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf-8"))
if __name__=="__main__":unittest.main()
