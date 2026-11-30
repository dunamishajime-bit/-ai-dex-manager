import json,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class Peer04OverdueJointAudit(unittest.TestCase):
    def test_pinned_joint_lineage_and_completed_clocks(self):
        d=json.loads((D/"peer04-overdue-joint-independent-audit.json").read_bytes())
        self.assertEqual(d["q102MappedCandidates"],459)
        self.assertEqual(d["unchangedOtherCandidates"],2427)
        self.assertEqual(d["overdueRowsCrossChecked"],34)
        self.assertEqual(len(d["arms"]),8)
        self.assertFalse(d["orderAuthority"])
        self.assertFalse(d["fullNativeSevenRunnerBt"])
        for a in d["arms"]:
            self.assertAlmostEqual(a["endM5Dd"],a["reportedDd"],places=9)
            w=a["worstEndM5"]
            self.assertAlmostEqual(sum(w["runnerDelta"].values()),w["troughEquity"]-w["peakEquity"],places=6)
            self.assertEqual(a["entryGrossBreachesReported"],0)
        x={a["key"]:a for a in d["arms"]}
        low=x["PROXY-10-CURRENT_EQUITY"];high=x["PROXY-30-CURRENT_EQUITY"]
        self.assertEqual(low["byRunner"]["V4"]["closed"],712)
        self.assertEqual(high["byRunner"]["V4"]["closed"],63)
        self.assertEqual(set(low["firstObservedRunnerDd30"]),{"Q102"})
        self.assertEqual(set(high["firstObservedRunnerDd30"]),{"V4","PENGU","HYPE"})
        self.assertEqual(high["markGrossDriftRows"]["any"],54)
