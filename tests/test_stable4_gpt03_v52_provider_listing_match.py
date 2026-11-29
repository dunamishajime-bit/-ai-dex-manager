import unittest
from scripts.research.stable4_gpt03_v52_provider_listing_match import match
class ProviderListingMatch(unittest.TestCase):
    def test_partial_and_case(self):
        a="aster_futures/2025-12-10/16/AMZNUSDT_orderbook.parquet"
        h="hyperliquid_futures/2025-12-10/16/xyz:AMZN_orderbook.parquet"
        missing=h.replace("AMZN","MSFT")
        rows=[{"path":k,"priority":"REGULAR_SESSION_INTERSECT","status":"NOT_ACQUIRED"} for k in (a,h,missing)]
        listing={"schema":"gpt03-v52-provider-s3-listing/v1","prefixes":[{"prefix":"hyperliquid_futures/","pages":[{"Prefix":"hyperliquid_futures/","IsTruncated":False,"KeyCount":1,"Contents":[{"Key":h.replace("xyz:","XYZ:"),"Size":10}]}]}]}
        r=match(rows,listing)
        self.assertEqual(r["statusCounts"],{"UNCONFIRMED_PARTIAL_LISTING":1,"LISTED_NOT_ACQUIRED":1,"NOT_LISTED_COMPLETE_PREFIX":1})
        self.assertEqual(r["candidateBytes"],10);self.assertFalse(r["fullAnnualL2Certified"])
        p=listing["prefixes"][0]["pages"][0]
        p["IsTruncated"]=True;p["NextContinuationToken"]="next"
        self.assertEqual(match(rows,listing)["statusCounts"]["UNCONFIRMED_PARTIAL_LISTING"],2)
        p["Contents"].append({"Key":h,"Size":20});p["KeyCount"]=2
        self.assertEqual(match(rows,listing)["statusCounts"]["AMBIGUOUS_CASE_KEYS"],1)
    def test_bad_continuation_rejected(self):
        listing={"schema":"gpt03-v52-provider-s3-listing/v1","prefixes":[{"prefix":"aster_futures/","pages":[{"Prefix":"aster_futures/","IsTruncated":True,"KeyCount":0}]}]}
        with self.assertRaises(ValueError):match([],listing)
