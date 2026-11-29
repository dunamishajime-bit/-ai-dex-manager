import hashlib,json,pathlib,unittest,subprocess
D=pathlib.Path(__file__).resolve().parents[1]/"docs/research"
class FinalResearchAudit(unittest.TestCase):
    def test_final_receipts(self):
        x=json.loads((D/"STABLE4_T16_FINAL_RESEARCH_AUDIT_20261130.json").read_bytes())
        self.assertEqual(x["status"],"RESEARCH_AUDIT_COMPLETE_CERTIFICATION_BLOCKED")
        self.assertFalse(x["releaseRecommended"]);self.assertFalse(x["orderAuthority"]);self.assertFalse(x["officialMtmCertified"]);self.assertFalse(x["fullNativeSevenRunnerBt"])
        self.assertEqual(x["baselineModifiedFiles"],0);self.assertEqual(x["peerPathOverlaps"],{})
        self.assertEqual(len(x["officialReceipts"]),14)
        self.assertEqual(x["officialEvidence"]["rawRowsReprocessed"],0)
        for name,h in x["officialReceipts"].items():
            raw=subprocess.check_output(["git","show","HEAD:"+name],cwd=D.parent.parent)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),h)
            self.assertEqual((D.parent.parent/name).read_bytes().replace(b"\r\n",b"\n"),raw.replace(b"\r\n",b"\n"))
        for k,h in x["inputPins"].items():
            if k.startswith("gpt04/"):
                p=D.parent.parent/k.split("/",1)[1]
                raw=subprocess.check_output(["git","show","HEAD:"+k.split("/",1)[1]],cwd=D.parent.parent)
                self.assertEqual(hashlib.sha256(raw).hexdigest(),h)
                self.assertEqual(p.read_bytes().replace(b"\r\n",b"\n"),raw.replace(b"\r\n",b"\n"))
        self.assertEqual(len(x["tasks"]),16)
        self.assertEqual(len(x["blockers"]),6)
        for key in ("six","seven"):
            m=x["matrix"][key];self.assertEqual(m["cases"],24);self.assertEqual(m["portfolioDd30Overshoots"],24);self.assertEqual(m["runnerDd30Overshoots"],24);self.assertEqual(m["entryGrossBreaches"],0);self.assertEqual(m["afterObservedRunnerDD30"],0)
        self.assertEqual(x["matrix"]["annual"]["modelReady"],1750)
        self.assertEqual(x["matrix"]["annual"]["verifiedFundingEvents"],7043)
if __name__=="__main__":unittest.main()
