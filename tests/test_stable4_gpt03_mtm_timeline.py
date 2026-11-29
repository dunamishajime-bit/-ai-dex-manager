import unittest
from scripts.research.stable4_gpt03_mtm_timeline import REQUIRED,rebuild
class MTMTimelineContract(unittest.TestCase):
    def fixture(self):
        return {"sourceClass":"OFFICIAL_SIGNED_GET_PRIVATE_EXPORT","coverage":dict.fromkeys(REQUIRED,True),"start":0,"end":20,"startingWalletUSDT":{"a":"100"},"startingPositions":[],"events":[{"time":1,"sequence":0,"accountScope":"a","kind":"FILL","symbol":"BTCUSDT","id":"9007199254740999","signedQuantity":"2","price":"10","realizedPnl":"0","commission":"1"},{"time":12,"sequence":0,"accountScope":"a","kind":"FILL","symbol":"BTCUSDT","id":"9007199254741000","signedQuantity":"-1","price":"13","realizedPnl":"3","commission":".5"},{"time":13,"sequence":0,"accountScope":"a","kind":"FUNDING","symbol":"BTCUSDT","id":"9007199254741001","amount":"-.1"}],"markSnapshots":[{"time":0,"marks":[],"officialEquityUSDT":{"a":"100"}},{"time":10,"marks":[{"time":10,"accountScope":"a","symbol":"BTCUSDT","markPrice":"12"}],"officialEquityUSDT":{"a":"103"}},{"time":20,"marks":[{"time":20,"accountScope":"a","symbol":"BTCUSDT","markPrice":"13"}],"officialEquityUSDT":{"a":"104.4"}}]}
    def test_partial_close_and_funding(self):
        r=rebuild(self.fixture());self.assertEqual(r["status"],"EXACT_ACCOUNT_COMPARISON_REVIEW_ONLY");self.assertEqual(r["timeline"][-1]["equity"],"104.4");self.assertFalse(r["mtmCertified"])
    def test_missing_or_stale_marks(self):
        d=self.fixture();d["markSnapshots"][1]["marks"]=[]
        self.assertEqual(rebuild(d)["status"],"BLOCKED_MISSING_EXACT_MARKS")
        d=self.fixture();d["markSnapshots"][1]["marks"][0]["time"]=9
        with self.assertRaises(ValueError):rebuild(d)
    def test_no_inferred_coverage_or_equity(self):
        d=self.fixture();d["coverage"]["initialWalletVerified"]=False
        self.assertEqual(rebuild(d)["status"],"BLOCKED_INCOMPLETE_COVERAGE")
        d=self.fixture();d["markSnapshots"][-1]["officialEquityUSDT"]["a"]="100"
        self.assertEqual(rebuild(d)["status"],"RECONSTRUCTED_WITH_DIFFERENCES")
