import hashlib,json,pathlib,subprocess,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
class AnnualDdClockParity(unittest.TestCase):
    def test_clock_parity(self):
        r=json.loads((D/"STABLE4_T13_ANNUAL_DD_CLOCK_PARITY_20261130.json").read_bytes())
        self.assertFalse(r["orderAuthority"]);self.assertFalse(r["officialMtmCertified"]);self.assertFalse(r["fullNativeSevenRunnerBt"])
        self.assertEqual(r["mtmRows"],1681936);self.assertEqual(len(r["results"]),16)
        for k in ("admissionsAfterEventCrossing","admissionsAfterSampledCrossing","thresholdClassificationDifferences"):self.assertEqual(r[k],0)
        self.assertLess(r["maxAbsRunnerDdDelta"],0.00005)
        src=subprocess.check_output(["git","show","HEAD:lib/disdex-runner-cumulative-dd.ts"],cwd=ROOT)
        self.assertEqual(hashlib.sha256(src).hexdigest(),r["ddSourceSha256"])
        for x in r["results"]:
            p=D/("STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json" if x["scope"]=="BASE" else "STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json")
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),x["sourceReportSha256"])
            self.assertEqual(x["mtmRows"],105121);self.assertEqual(x["thresholdClassificationDifferences"],[])
            self.assertEqual(x["admissionsAfterSampledCrossing"],0)
if __name__=="__main__":unittest.main()
