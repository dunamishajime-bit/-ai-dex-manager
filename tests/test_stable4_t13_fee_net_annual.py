"""Fee-net annual model comparison evidence, not native approval."""
import hashlib,json,pathlib,sys,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];DOC=ROOT/"docs/research"
sys.path.insert(0,str(ROOT/"scripts/research"))
from stable4_t13_fee_net_annual import fee_net_gross
class T13FeeNet(unittest.TestCase):
    def test_formula(self):
        for g in (.3,.75,1.,1.5,2.):
            for f in (.0005,.0015):
                r=fee_net_gross(g,f)
                self.assertAlmostEqual(r/(1-r*f),g,places=10)
                self.assertEqual(fee_net_gross(g,f,True),g)
    def test_report(self):
        p=DOC/"STABLE4_T13_FEE_NET_ANNUAL_20261129.json";r=json.loads(p.read_bytes())
        a=json.loads((DOC/"STABLE4_T13_FEE_NET_ANNUAL_20261129_LEDGER_AUDIT.json").read_bytes())
        q=DOC/"STABLE4_T13_CORRECTED_ANNUAL_20261129.json";s=json.loads(q.read_bytes())
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),a["sourceReportSha256"])
        self.assertEqual(hashlib.sha256(q.read_bytes()).hexdigest(),r["strictReportSha256"])
        self.assertFalse(r["orderAuthority"]);self.assertFalse(r["currentNativeBtComplete"])
        self.assertEqual(set(a["arms"]),set(s["arms"]));self.assertEqual(sum(x["admissions"] for x in a["arms"].values()),4723)
        for k,x in a["arms"].items():
            self.assertEqual(x["entryCapBreaches"],0);self.assertEqual(x["mtmRows"],105121);self.assertEqual(x["maxFillComponentError"],0)
            for cap,limit in (("crypto",3.),("stock",4.),("total",4.25),("v4",2.)):self.assertLessEqual(x["maxAfterEntry"][cap],limit+1e-9)
            if k.startswith("FIXED_INITIAL"):self.assertEqual(r["arms"][k]["result"],s["arms"][k]["result"])
        self.assertEqual(r["arms"]["CURRENT_EQUITY/10"]["result"]["admitted_by_runner"]["PENGU"],42)
        self.assertGreater(a["arms"]["CURRENT_EQUITY/30"]["markedGrossBreachRows"]["crypto"],0)
if __name__=="__main__":unittest.main()
