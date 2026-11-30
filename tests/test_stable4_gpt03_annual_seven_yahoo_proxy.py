import json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class AnnualSevenYahooProxy(unittest.TestCase):
    def test_pinned_eight_arm_joint_receipt(self):
        d=json.loads((ROOT/"annual-seven-yahoo-proxy-audit.json").read_bytes())
        self.assertEqual(d["period"],[1759276800000,1790812800000])
        self.assertEqual(set(d["scope"]),{"V52","V4","PENGU","Q102","FET","HYPE","IDLE"})
        self.assertFalse(d["orderAuthority"])
        self.assertFalse(d["fullNativeSevenRunnerBt"])
        self.assertFalse(d["officialMtmCertified"])
        self.assertEqual(len(d["peerSourcePins"]),7)
        self.assertEqual(len(d["cryptoBaseline"]),4)
        self.assertEqual({(x["priorVolumeDiagnostic"],x["bps"],x["mode"]) for x in d["results"]},{(g,b,m) for g in (False,True) for b in (10,30) for m in ("FIXED_INITIAL","CURRENT_EQUITY")})
        for x in d["results"]:
            a=x["audit"]
            self.assertTrue(a["cashReconciled"])
            self.assertEqual(a["mtmRows"],105121)
            self.assertEqual(a["admissionsAfterObservedRunnerDD30"],0)
            self.assertEqual(a["admissionsAfterV52DailyTrip"],0)
            self.assertEqual(x["entryGrossBreaches"],0)
            self.assertEqual(x["markGrossBreachRows"],0)
            self.assertEqual(set(a["byRunner"]),set(d["scope"]))
            if x["priorVolumeDiagnostic"]:
                self.assertEqual(a["stockAdmissions"],6)
                self.assertEqual(a["stockZeroVolume"]["priorZero"],0)
        base=next(x for x in d["results"] if not x["priorVolumeDiagnostic"] and x["bps"]==30 and x["mode"]=="CURRENT_EQUITY")
        conservative=next(x for x in d["results"] if x["priorVolumeDiagnostic"] and x["bps"]==30 and x["mode"]=="CURRENT_EQUITY")
        self.assertAlmostEqual(base["finalEquity"],82028.22481982848,places=5)
        self.assertAlmostEqual(conservative["finalEquity"],61811.00639634129,places=5)
        self.assertGreater(base["maxDd"],.30)
        self.assertGreater(conservative["maxDd"],.30)
