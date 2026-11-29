"""Verify offline repair patch and new peer receipts without changing source."""
import hashlib,json,pathlib,subprocess,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class PostFinal(unittest.TestCase):
    def test_patch_receipt(self):
        p=D/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.json";r=json.loads(p.read_bytes())
        self.assertFalse(r["orderAuthority"]);self.assertFalse(r["productionChanged"])
        self.assertEqual(r["testsPassed"],10);self.assertEqual(r["testsFailed"],0);self.assertEqual(r["guardMs"],900000)
        patch=D/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.patch"
        self.assertEqual(sha(patch),r["patchSha256"])
        self.assertEqual(sha(D/"STABLE4_T16_V4_EXPIRY_REPAIR_FIXTURE_20261130.ts.txt"),r["fixtureSha256"])
        for name,h in r["sourcePins"].items():
            raw=subprocess.check_output(["git","show","HEAD:"+name],cwd=ROOT)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),h)
        subprocess.check_call(["git","apply","--cached","--check",str(patch)],cwd=ROOT)
    def test_postfinal_scope(self):
        r=json.loads((D/"STABLE4_T16_POST_FINAL_REMEDIATION_20261130.json").read_bytes())
        self.assertFalse(r["orderAuthority"]);self.assertFalse(r["productionChanged"]);self.assertFalse(r["releaseRecommended"])
        self.assertFalse(r["fullNativeSevenRunnerBt"]);self.assertFalse(r["officialMtmCertified"])
        self.assertEqual(r["q102"]["evaluatedReadyClocks"],942);self.assertEqual(r["q102"]["blockedClocks"],7818);self.assertEqual(r["q102"]["signalContentDifferences"],0)
        self.assertEqual(r["v52"]["annualFileKeys"],87600);self.assertEqual(r["v52"]["verifiedLocalFiles"],22)
        self.assertEqual(r["official"]["recoveredRawRows"],0)
        self.assertEqual(r["v4"]["reportSha256"],sha(D/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.json"))
        self.assertEqual(r["priorAuditSha256"],sha(D/"STABLE4_T16_FINAL_RESEARCH_AUDIT_20261130.json"))
if __name__=="__main__":unittest.main()
