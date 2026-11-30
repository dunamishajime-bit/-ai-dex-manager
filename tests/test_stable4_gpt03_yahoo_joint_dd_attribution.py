import json,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class JointDdAttribution(unittest.TestCase):
    def test_all_eight_arms_reconcile(self):
        d=json.loads((D/"yahoo-joint-dd-attribution.json").read_bytes())
        self.assertFalse(d["orderAuthority"]);self.assertEqual(len(d["results"]),8)
        for x in d["results"]:
            w=x["worstAccountEndM5"]
            self.assertAlmostEqual(sum(w["runnerDelta"].values()),-w["loss"],places=6)
            self.assertLessEqual(w["drawdown"],x["reportedAccountDd"]+1e-9)
            self.assertTrue(all(z["subsequentAdmitted"]==0 for z in x["firstObservedRunnerDD30"].values()))
        x=next(x for x in d["results"] if x["feeBps"]==30 and x["mode"]=="CURRENT_EQUITY" and not x["priorVolumeDiagnostic"])
        w=x["worstAccountEndM5"]
        self.assertAlmostEqual(w["drawdown"],.389885428829439,places=9)
        self.assertAlmostEqual(w["runnerDelta"]["Q102"],-25098.414924919693,places=5)
        self.assertEqual(w["runnerDelta"]["V4"],0)
        self.assertEqual(x["V4"]["bySymbol"]["ATOMUSDT"]["closed"],3)
        self.assertEqual(x["V4"]["bySymbol"]["ATOMUSDT"]["wins"],0)
        self.assertGreater(x["reportedRunnerDd"]["V4"],.30)
