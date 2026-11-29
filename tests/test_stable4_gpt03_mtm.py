import unittest
from scripts.research.stable4_gpt03_mtm import receipts,reconcile
class MTMContract(unittest.TestCase):
    def test_prior_receipt(self):
        r=receipts();self.assertEqual(r["funding"]["unresolved"],26);self.assertFalse(r["mtmCertified"]);self.assertEqual(r["actualRowsReprocessed"],0)
    def test_exact_only_and_large_id(self):
        order={"accountScope":"a","symbol":"BTCUSDT","orderId":"9007199254740999","clientOrderId":"id"}
        trade={**order,"tradeId":"9007199254741000","quantity":"1","price":"10","realizedPnl":"2","commission":".01"}
        d={"sourceClass":"OFFICIAL_SIGNED_GET_PRIVATE_EXPORT","trades":[trade,trade],"orders":[order],"ownerEvidence":[{**order,"owner":"V4","evidenceClass":"CANDIDATE"}],"income":[]}
        x=reconcile(d);self.assertEqual(x["ownerCounts"],{"UNRESOLVED_OWNER":1});self.assertEqual(x["duplicateTradeKeys"],1)
        d["ownerEvidence"][0]["evidenceClass"]="EXACT_ORDER_OWNER_ATTESTED"
        self.assertEqual(reconcile(d)["ownerCounts"],{"EXACT_OWNER":1})
        d["trades"][0]["tradeId"]=9007199254741000.0
        with self.assertRaises(ValueError):reconcile(d)
