import pathlib,sys,tempfile,gzip,json,unittest
import numpy as np
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"scripts/research"))
import dd30_shared_daily_replay as r
import stable4_t15_seven_basis_stress as seven
class RiskTest(unittest.TestCase):
    def test_sticky_exact_threshold_and_rollover(self):
        x=r.SharedDaily();n=dict.fromkeys(r.CRYPTO,0.);x.begin(0,n)
        held,z=x.observe(0,10000,n,dict(n,V4=-750.));self.assertTrue(held);self.assertEqual(z["loss"],.075)
        self.assertTrue(x.observe(300000,10000,n,n)[0]);self.assertEqual(len(x.events),1)
        x.begin(r.DAY,n);self.assertFalse(x.observe(r.DAY,10000,n,n)[0])
    def test_stock_pnl_excluded_but_wallet_reference_included(self):
        x=r.SharedDaily();n=dict.fromkeys((*r.CRYPTO,"V52"),0.);x.begin(0,n)
        n["V52"]=-2000.;p=dict(n)
        held,z=x.observe(300000,8000,n,p);self.assertFalse(held);self.assertEqual(z["reference"],8000)
    def test_realized_fee_funding_net_and_boundary(self):
        x=r.SharedDaily();n=dict.fromkeys(r.CRYPTO,0.);x.begin(0,n)
        n["Q102"]=-200.;n["PENGU"]=-100.;p=dict(n,Q102=-650.)
        held,z=x.observe(0,9700,n,p);self.assertTrue(held);self.assertEqual(z["settled"],-300.);self.assertEqual(z["unrealized"],-450.);self.assertEqual(z["reference"],10000.)
        x.begin(r.DAY,n);held,z=x.observe(r.DAY,9700,n,n);self.assertFalse(held);self.assertEqual(z["settled"],0.)
    def test_invalid_reference_not_healthy(self):
        x=r.SharedDaily();n=dict.fromkeys(r.CRYPTO,0.);x.begin(0,n)
        with self.assertRaises(ValueError):x.observe(0,0,n,n)
    def test_joint_scoped_flatten(self):
        M=300000;start=1760000400000;end=start+5*M
        def c(id,runner,route,sym,g):
            return dict(id=id,runner=runner,symbol=sym,route=route,side="LONG",family="CORE",rank=1,entryTs=start,requestedGross=g,entryPrice=100.,exitTs=start+3*M,exitPrice=90.,exitReason="TIME",entryFilter=None,fundingEvents=[],partialExits=[dict(ts=start+3*M,price=90.,fraction=1.,reason="TIME")] if runner=="PENGU" else [],cooldownUntilTs=start+6*r.H,hardStop=False)
        tape=dict(regime="UNIT",period=[start,start+M,end],candidates=[c("p","PENGU","LONG_V2_FINAL","PENGUUSDT",.75),c("q","Q102","Q","UNIUSDT",1.),c("v","V4","R21_TEST","BTCUSDT",.3)])
        bars={}
        for z in tape["candidates"]:
            a=np.full((10*24*12+20,6),100.);a[10*24*12:,4]=80.;bars[z["symbol"]]=a
        class Stock:
            events=[];daily=[]
            def tick(self,t):pass
            def step(self,*args):pass
        ns=dict(vars(seven.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])};ns["SharedDaily"]=r.SharedDaily
        exec(compile(r.patch_source(seven.source()),"<test>","exec"),ns)
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp)/"run"
            z=ns["replay"](tape,bars,30,"CURRENT_EQUITY",out,Stock())
            self.assertEqual(z["sharedRiskTrips"],1);self.assertEqual(z["sharedRiskFlattens"],2);self.assertEqual(z["closed"],3)
            trades=[json.loads(a) for a in gzip.decompress((out/"trades.jsonl.gz").read_bytes()).splitlines()]
            self.assertEqual({a["runner"] for a in trades if a["exitReason"]=="SHARED_RISK_FLATTEN"},{"PENGU","Q102"})
            self.assertEqual(next(a for a in trades if a["runner"]=="V4")["exitReason"],"TIME")
            self.assertAlmostEqual(sum(a["netPnl"] for a in trades)+10000,z["terminalCash"],places=6)
if __name__=="__main__":unittest.main()
