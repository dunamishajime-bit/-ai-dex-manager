import unittest
from scripts.research.stable4_gpt03_aster_trade_ohlc import M,H,classify
class AsterTradeOHLC(unittest.TestCase):
    def test_no_trade_clock_diff(self):
        m=[[i*M,9 if i==0 else 10,9 if i==0 else 11,9 if i==0 else 10,9 if i==0 else 11,0 if i==0 else 1,(i+1)*M-1] for i in range(12)]
        h=[0,10,11,10,11,11,H-1]
        self.assertEqual(classify(m,h),"TRADE_ONLY_MATCH")
        self.assertEqual(classify(m,[0,9,11,9,11,11,H-1]),"CLOCK_MATCH")
        self.assertEqual(classify(m,[0,10,12,10,11,11,H-1]),"UNRESOLVED")
        with self.assertRaises(ValueError):classify(m[:-1],h)
    def test_all_zero_not_inferred(self):
        m=[[i*M,9,9,9,9,0,(i+1)*M-1] for i in range(12)]
        self.assertEqual(classify(m,[0,9,9,9,9,0,H-1]),"CLOCK_MATCH")
        self.assertEqual(classify(m,[0,10,10,10,10,0,H-1]),"NO_TRADE_UNRESOLVED")
