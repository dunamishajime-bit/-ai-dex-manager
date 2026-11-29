import unittest
from scripts.research.stable4_gpt03_market import START,M,H,norm,aggregate
from scripts.research.stable4_gpt03_public_cross_audit import compare
class CrossAuditContract(unittest.TestCase):
    def test_exact_mismatch_and_missing(self):
        a=[norm([START+i*M,10,11,9,10,2,START+(i+1)*M-1,20,1,1,10],M) for i in range(12)]
        b=list(aggregate(a,M,H))
        self.assertEqual(compare(a,b)["matching"],1)
        self.assertEqual(compare(a,[])["missingNativeH1"],1)
        changed=list(b[0]);changed[4]=10.1
        d=compare(a,[changed])
        self.assertEqual(d["priceMismatch"],1)
        self.assertEqual(d["priceDifferenceSeverity"]["atLeast10bps"],1)
        self.assertEqual(d["baseVolumeMismatch"],0)
