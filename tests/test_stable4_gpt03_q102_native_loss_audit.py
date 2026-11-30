import json,unittest
from pathlib import Path
from scripts.research.stable4_gpt03_q102_native_loss_audit import H,features,direction
D=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class Q102LossAudit(unittest.TestCase):
    def test_confirmed_features_do_not_read_current_or_future_bar(self):
        t=200*H
        rows={i*H:[i*H,100+i,100+i,100+i,100+i,1] for i in range(201)}
        before=features(rows,t)
        rows[t][4]=1e9
        self.assertEqual(features(rows,t),before)
        self.assertEqual(direction(before,"LONG"),"ALIGNED")
        self.assertEqual(direction(before,"SHORT"),"NOT_ALIGNED")
    def test_sealed_receipt(self):
        d=json.loads((D/"q102-native-selected-loss-audit.json").read_bytes())
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeAnnualReplay"])
        self.assertEqual(d["candidateCount"],38)
        self.assertEqual(d["nativeReadyHours"]+d["nativeBlockedHours"],8760)
        self.assertEqual(d["closedTradeCount"],8)
        self.assertEqual(sum(x["effectiveSideDiffersFromGrid"] for x in d["candidates"]),4)
        fet=[x for x in d["candidates"] if x["symbol"]=="FETUSDT" and x["family"]=="PB" and x["side"]=="LONG" and x["jointClosed"]]
        self.assertEqual(len(fet),3)
        self.assertAlmostEqual(sum(x["jointClosed"]["netPnl"] for x in fet),-24823.86373651198,places=6)
        for x in fet:
            self.assertEqual(x["sourceSignal"]["requestedGross"],2)
            self.assertEqual(x["sourceSignal"]["hardStop"],.05)
            self.assertEqual(set(x["directionDiagnostic"].values()),{"NOT_ALIGNED"})
        self.assertEqual(fet[0]["priceModelExcursion"]["exitReason"],"Q102_PB_LONG_INITIAL_ADVERSE_1P5")
        self.assertTrue(all(x["priceModelExcursion"]["firstPbInitialAdverseClose"] is None for x in fet[1:]))
