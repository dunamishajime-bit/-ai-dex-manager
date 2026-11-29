import hashlib,json,pathlib,unittest,ast,gzip,collections
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class AnnualPublicDiagnostic(unittest.TestCase):
    def test_public_evidence(self):
        p=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json";q=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_AUDIT_20261130.json";t=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"
        s=json.loads(p.read_bytes());a=json.loads(q.read_bytes());cs=json.loads(gzip.decompress(t.read_bytes()))["candidates"]
        self.assertEqual(sha(p),a["reportSha256"]);self.assertEqual(sha(t),s["candidateTapeSha256"]);self.assertEqual(sha(t),a["candidateTapeSha256"])
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["fullNativeSevenRunnerBt"])
        self.assertEqual(s["period"],[1759276800000,1790812800000]);self.assertEqual(len(s["results"]),4)
        self.assertEqual(len(cs),2465);self.assertEqual(len({c["id"] for c in cs}),2465)
        self.assertEqual(sum(c["entryFilter"] is None for c in cs),1750)
        self.assertEqual(sum(len(c["fundingEvents"]) for c in cs),7043);self.assertEqual(a["verifiedFundingEvents"],7043)
        self.assertEqual(sum(s["entryOpenParity"].values()),1750)
        self.assertFalse(any(k.endswith("DIFF") for k in s["entryOpenParity"]))
        for x in s["results"]:
            z=a["arms"][f'ANNUAL-{x["bps"]}-{x["mode"]}']
            self.assertEqual(z["mtmRows"],105121);self.assertEqual(z["entryGrossBreaches"],0);self.assertEqual(z["markGrossBreaches"],0);self.assertEqual(z["afterObservedRunnerDD30"],0)
            self.assertEqual(z["terminalOpen"],1);self.assertEqual(z["closed"],x["closed"])
            self.assertAlmostEqual(z["funding"],x["funding"],places=6);self.assertAlmostEqual(z["fees"],x["fees"],places=6)
    def test_scripts(self):
        for n in ("stable4_t14_annual_public_diagnostic.py","stable4_t14_annual_public_diagnostic_audit.py"):
            ast.parse((ROOT/"scripts/research"/n).read_text(encoding="utf-8"))
if __name__=="__main__":unittest.main()
