import json,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class Q102FundingRawLineage(unittest.TestCase):
    def test_public_rate_and_modeled_event_receipt(self):
        d=json.loads((D/"q102-funding-raw-lineage-audit.json").read_bytes())
        self.assertEqual(d["seriesCount"],28)
        self.assertEqual(d["rawFilesVerified"],189)
        self.assertEqual(d["rawRateRowsVerified"],51551)
        self.assertEqual(d["modeledEventCounts"],{"ASTER":941,"BINANCE":68})
        self.assertEqual(sum(x["rows"] for x in d["series"]),d["rawRateRowsVerified"])
        self.assertEqual(sum(x["rawFiles"] for x in d["series"]),d["rawFilesVerified"])
        self.assertEqual(d["sameVenueBoundaryRatesExcluded"],{"exit":8})
        self.assertEqual(d["otherVenueOrMissingMarkRatesExcluded"],665)
        self.assertEqual(d["rateMismatch"],0)
        self.assertEqual(d["modeledEventMismatch"],0)
        self.assertFalse(d["orderAuthority"])
        self.assertFalse(d["officialAccountFundingCertified"])
        prior=json.loads((D/"peer01-overdue-independent-source-audit.json").read_bytes())
        self.assertEqual(prior["overdueTapeSha256"],d["tapeSha256"])
        self.assertEqual(prior["fundingMarkCashflowEventsChecked"],sum(d["modeledEventCounts"].values()))
