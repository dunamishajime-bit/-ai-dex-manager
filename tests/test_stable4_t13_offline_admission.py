import unittest
from decimal import Decimal as D
from scripts.research.stable4_t13_offline_admission import Exposure,project
def row(id,runner,n,phase="OPEN",fee=0):
    return Exposure(id,runner,D(str(n)),phase,D(str(fee)))
class T13Admission(unittest.TestCase):
    def test_exact_cap_without_fee(self):
        p=project(10000,[row("a","V4",20000)],row("b","Q102",10000,"PENDING"),.3,.3)
        self.assertTrue(p.allowed);self.assertEqual(p.ratios["crypto"],D(3));self.assertFalse(p.order_authority)
    def test_fee_induced_crossing(self):
        p=project(10000,[row("a","V4",20000)],row("b","Q102",10000,"PENDING",5),0,0)
        self.assertFalse(p.allowed);self.assertIn("GROSS_CRYPTO_CAP",p.reasons)
    def test_same_clock_pending_reserved(self):
        p=project(10000,[row("a","V4",18000,"PENDING",9)],row("b","Q102",12000,"PENDING",6),0,0)
        self.assertFalse(p.allowed);self.assertEqual(p.post_fee_equity,D(9985))
    def test_cross_asset_total(self):
        p=project(10000,[row("a","V52",35000)],row("b","PENGU",8000,"PENDING"),0,0)
        self.assertIn("GROSS_TOTAL_CAP",p.reasons);self.assertNotIn("GROSS_CRYPTO_CAP",p.reasons)
    def test_runner_cumulative_not_reset(self):
        p=project(10000,[],row("a","IDLE",2500,"PENDING"),.30001,0)
        self.assertEqual(p.reasons,("RUNNER_CUMULATIVE_MAX_DD_EXCEEDED",))
    def test_portfolio_cumulative_not_reset(self):
        p=project(10000,[],row("a","IDLE",2500,"PENDING"),0,.30001)
        self.assertEqual(p.reasons,("PORTFOLIO_CUMULATIVE_MAX_DD_EXCEEDED",))
    def test_pending_and_exit_pending_are_counted(self):
        p=project(10000,[row("a","V52",20000,"EXIT_PENDING"),row("b","V52",20000,"PENDING",10)],row("c","IDLE",1000,"PENDING",1),0,0)
        self.assertIn("GROSS_STOCK_CAP",p.reasons)
    def test_unknown_or_duplicate_fails(self):
        for x in [row("a","V4",1000,"UNKNOWN"),row("b","V4",1000),row("a","V4",1000,"OPEN",1)]:
            with self.assertRaises(ValueError):project(10000,[x],row("b","Q102",1000,"PENDING"),0,0)
    def test_preexisting_mark_breach_blocks_new(self):
        p=project(10000,[row("a","V4",20100),row("b","Q102",10100)],row("c","V52",1000,"PENDING"),0,0)
        self.assertIn("GROSS_CRYPTO_CAP",p.reasons)
    def test_invalid_mark_or_dd(self):
        for v in [float("nan"),-1,0]:
            with self.assertRaises(ValueError):project(v,[],row("c","V52",1000,"PENDING"),0,0)
if __name__=="__main__":unittest.main()
