import unittest
from scripts.research.stable4_gpt03_q102_readiness import ready_clocks,H
class Q102Readiness(unittest.TestCase):
    def test_gap_and_current_open(self):
        def bar(t,q=10):return [t,1,2,.5,1,10,t+H-1,q]
        rows=[bar(i*H) for i in range(7)]
        self.assertEqual(ready_clocks(rows,3*H,7*H,3),set(range(3*H,7*H,H)))
        rows[2]=bar(2*H,None)
        self.assertEqual(ready_clocks(rows,3*H,7*H,3),{6*H})
        rows=[bar(i*H) for i in range(7)]
        rows[3][1]=0
        self.assertEqual(ready_clocks(rows,3*H,7*H,3),set())
