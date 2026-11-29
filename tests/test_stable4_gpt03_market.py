import unittest
from scripts.research.stable4_gpt03_market import M,START,END,norm,aggregate,closed_at,coverage
class MarketContract(unittest.TestCase):
    def row(self,t):return norm([t,1,2,.5,1.5,10,t+M-1,12,3,4,5],M)
    def test_aggregate_requires_complete_children(self):
        t=START
        a=[self.row(t+i*M) for i in range(3)]
        b=list(aggregate(a,M,3*M))
        self.assertEqual(len(b),1);self.assertEqual(b[0][5],30)
        self.assertEqual(list(aggregate(a[1:],M,3*M)),[])
        self.assertEqual(closed_at(b,t+3*M-1),[])
        self.assertEqual(len(closed_at(b,t+3*M)),1)
    def test_invalid_and_missing(self):
        with self.assertRaises(ValueError):norm([START,1,0,1,1,1,START+M-1],M)
        with self.assertRaises(ValueError):norm([END,1,2,1,1,1,END+M-1],M)
        self.assertEqual(coverage([self.row(START)],M)["missingBars"],105119)
