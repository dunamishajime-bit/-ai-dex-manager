import json,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class PeerOverdueSourceAudit(unittest.TestCase):
    def test_sealed_source_receipt(self):
        d=json.loads((D/"peer01-overdue-independent-source-audit.json").read_bytes())
        self.assertEqual(d["candidateIdentitiesChecked"],459)
        self.assertEqual(d["changedCandidates"],34)
        self.assertEqual(d["unchangedCandidates"],425)
        self.assertEqual(d["entryVenueCounts"],{"ASTER":272,"BINANCE":55})
        self.assertEqual(d["statuses"],{"MODELED_EXIT_NOT_FILL":326,"FIRST_CONFIRMED_M5_ZERO_VOLUME":132,"STUDY_END_OPEN_POSITION":1})
        self.assertEqual(d["holdingM5RowsChecked"],62857)
        self.assertEqual(d["fundingMarkCashflowEventsChecked"],1009)
        self.assertEqual(sum(d["delayMinutesHistogram"].values()),34)
        for x in d["changes"]:
            self.assertEqual(x["deadlineVolume"],0)
            self.assertGreater(x["exitVolume"],0)
            self.assertEqual(x["exitTs"]-x["deadline"],x["delayMinutes"]*60000)
        self.assertEqual(d["firstJointStrictBlocker"]["symbol"],"UNIUSDT")
        self.assertEqual(d["firstJointStrictBlocker"]["delayMinutes"],5)
        self.assertFalse(d["orderAuthority"])
        self.assertFalse(d["fullNativeSevenRunnerBt"])
