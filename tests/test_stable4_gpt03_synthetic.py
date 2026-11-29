import unittest
from datetime import datetime,timezone
import numpy as np
from scripts.research.stable4_gpt03_synthetic import M,T,seed,sessions,path,auxiliary,aggregate,validate,rng
class SyntheticContract(unittest.TestCase):
    def test_market_clock_and_fixed_seed(self):
        t=np.arange(T,T+36*M,M,dtype=np.int64)
        a=auxiliary(path(t,np.zeros(len(t)),.04,rng(1,'a')),rng(1,'aux'),np.ones(len(t),bool))
        b=auxiliary(path(t,np.zeros(len(t)),.04,rng(1,'a')),rng(1,'aux'),np.ones(len(t),bool))
        self.assertTrue(np.array_equal(a,b))
        self.assertNotEqual(seed(1,'a'),seed(2,'a'))
        validate(a,M)
        h=aggregate(a,12*M)
        validate(h,12*M)
        self.assertEqual(len(h),3)
        self.assertEqual(h[0,1],a[0,1]);self.assertEqual(h[0,4],a[11,4])
        self.assertAlmostEqual(h[0,5],sum(a[:12,5]))
        self.assertEqual(int(h[0,6]),int(a[11,6]))
    def test_holiday_early_close_dst(self):
        for day,n in [('2025-01-01',0),('2025-01-02',78),('2025-01-09',0),('2025-07-03',42),('2025-07-04',0),('2025-07-07',78)]:
            t=int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()*1000)
            self.assertEqual(int(sessions(np.arange(t,t+288*M,M)).sum()),n,day)
    def test_stock_not_executable_off_session(self):
        t=np.arange(T,T+36*M,M,dtype=np.int64);active=np.zeros(len(t),bool);active[10:20]=True
        a=auxiliary(path(t,np.full(len(t),.001),.02,rng(1,'s'),active),rng(1,'aux'),active)
        self.assertTrue(np.all(a[~active,5]==0))
        self.assertTrue(np.all(a[~active,11]==0))
        self.assertGreater(a[10,1],a[9,4])
        validate(a,M)
