import hashlib,json,tempfile,unittest
from pathlib import Path
from scripts.research.stable4_gpt03_mtm_linked_review import projection,bind_timeline
from scripts.research.stable4_gpt03_mtm import reconcile
from scripts.research.stable4_gpt03_mtm_timeline import rebuild,REQUIRED
class LinkedPrivateMtmReview(unittest.TestCase):
    def fixture(self,root):
        tr=[{"id":9007199254740993,"orderId":9007199254740999,"symbol":"BTCUSDT","time":1,"side":"BUY","positionSide":"BOTH","qty":"2","price":"10","realizedPnl":"0","commission":"1","commissionAsset":"USDT"},{"id":9007199254740994,"orderId":9007199254741000,"symbol":"BTCUSDT","time":12,"side":"SELL","positionSide":"BOTH","qty":"1","price":"13","realizedPnl":"3","commission":".5","commissionAsset":"USDT"}]
        inc=[{"tranId":9007199254741001,"symbol":"BTCUSDT","incomeType":"FUNDING_FEE","time":13,"asset":"USDT","income":"-.1"}]
        order=[{"orderId":x["orderId"],"symbol":x["symbol"],"clientOrderId":"test-order-"+str(i)} for i,x in enumerate(tr)]
        m={"responses":[]}
        for kind,rs in (("userTrades",tr),("income",inc),("order",order)):
            b=json.dumps(rs).encode();p=root/(kind+".json");p.write_bytes(b)
            m["responses"].append({"path":p.name,"kind":kind,"accountScope":"a","symbol":"BTCUSDT","sha256":hashlib.sha256(b).hexdigest()})
        return m
    def test_exact_raw_projection_no_owner_inference(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);m=self.fixture(root);d=projection(m,root)
            self.assertEqual(d["trades"][0]["tradeId"],"9007199254740993")
            self.assertEqual(reconcile(d)["ownerCounts"],{"UNRESOLVED_OWNER":2})
            d["ownerEvidence"]=[{"accountScope":"a","symbol":"BTCUSDT","orderId":"9007199254740999","clientOrderId":"test-order-0","owner":"V4","evidenceClass":"EXACT_ORDER_OWNER_ATTESTED"}]
            self.assertEqual(reconcile(d)["ownerCounts"],{"EXACT_OWNER":1,"UNRESOLVED_OWNER":1})
            m["responses"].append(m["responses"][0])
            with self.assertRaises(ValueError):projection(m,root)
    def test_raw_timeline_economic_binding(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);d=projection(self.fixture(root),root)
            q={"sourceClass":"OFFICIAL_SIGNED_GET_PRIVATE_EXPORT","coverage":dict.fromkeys(REQUIRED,True),"start":0,"end":20,"startingWalletUSDT":{"a":"100"},"startingPositions":[],"events":[{"time":1,"sequence":0,"accountScope":"a","kind":"FILL","symbol":"BTCUSDT","id":"9007199254740993","signedQuantity":"2","price":"10","realizedPnl":"0","commission":"1"},{"time":12,"sequence":0,"accountScope":"a","kind":"FILL","symbol":"BTCUSDT","id":"9007199254740994","signedQuantity":"-1","price":"13","realizedPnl":"3","commission":".5"},{"time":13,"sequence":0,"accountScope":"a","kind":"FUNDING","symbol":"BTCUSDT","id":"9007199254741001","amount":"-.1"}],"markSnapshots":[{"time":0,"marks":[],"officialEquityUSDT":{"a":"100"}},{"time":20,"marks":[{"time":20,"accountScope":"a","symbol":"BTCUSDT","markPrice":"13"}],"officialEquityUSDT":{"a":"104.4"}}]}
            self.assertEqual(bind_timeline(d,q)["matchedFillAndFundingRebateEvents"],3)
            self.assertEqual(rebuild(q)["status"],"EXACT_ACCOUNT_COMPARISON_REVIEW_ONLY")
            q["events"][1]["commission"]=".4"
            with self.assertRaises(ValueError):bind_timeline(d,q)
            q["events"][1]["commission"]=".5";q["events"].pop()
            with self.assertRaises(ValueError):bind_timeline(d,q)
