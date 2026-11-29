"""Audit annual artificial R21 tapes, never infer official fills."""
import collections,gzip,hashlib,json,math,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
P=ROOT/"docs/research/stable4-dd30-gpt01/synthetic"
START=1759276800000; END=1790812800000; M=300000; H=3600000
REGIMES=("BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL")
SEED=202611272401
def load(path):
    with gzip.open(path,"rt",encoding="utf-8") as f:return json.load(f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7)
class SyntheticEvidence(unittest.TestCase):
    def test_six_annual_scenarios(self):
        self.assertEqual({p.parent.name for p in P.glob("*/T02-summary.json")},{f"{r}-{SEED}" for r in REGIMES})
        for regime in REGIMES:
            with self.subTest(regime=regime):
                p=P/f"{regime}-{SEED}"; r=json.loads((p/"T02-summary.json").read_bytes())
                self.assertEqual(r["marketMode"],"SYNTHETIC")
                self.assertEqual(r["scenario"]["regime"],regime); self.assertEqual(r["scenario"]["seed"],SEED)
                self.assertEqual(r["scenario"]["fundingPolicy"],"SYNTHETIC_NO_FUNDING_BY_DESIGN")
                self.assertFalse(r["orderAuthority"]);self.assertFalse(r["venueFillCertified"]);self.assertFalse(r["fullNativeBt"])
                self.assertEqual(r["clocks"],8760);self.assertEqual(len(r["symbols"]),13);self.assertIsNone(r["parity"])
                for path,pin in r["sourcePins"].items():
                    raw=subprocess.check_output(["git","show",r["sourceCommit"]+":"+path],cwd=ROOT)
                    self.assertEqual(hashlib.sha256(raw).hexdigest(),pin["gitSha256"])
                c=load(p/"T02-candidates-and-independent-model-exits.json.gz")
                ids=[i for d in c["decisions"] for i in d["candidateIds"]]
                self.assertEqual(len(ids),len(set(ids)));self.assertEqual(len(ids),r["candidates"])
                self.assertEqual([d["ts"] for d in c["decisions"]],list(range(START,END,H)))
                self.assertEqual(ids,[m["candidate"]["id"] for m in c["models"]])
                self.assertTrue(all(not m["funding"] for m in c["models"]))
                self.assertEqual({(s["bps"],s["sizing"]) for s in r["results"]},{(b,m) for b in (10,30) for m in ("FIXED_INITIAL","CURRENT_EQUITY")})
                for s in r["results"]:
                    a=load(p/f'T02-{s["bps"]}-{s["sizing"]}.json.gz')
                    self.assertEqual(a["summary"],s);self.assertFalse(a["fundEvents"])
                    l=a["ledger"];m=a["marks"];d=a["admission"]
                    self.assertEqual({x["id"] for x in d},set(ids));self.assertEqual(len(d),len(ids))
                    self.assertEqual(len(l),s["closed"]);self.assertEqual(sum(x["reason"]=="MODEL_ENTER" for x in d),s["entered"])
                    self.assertTrue(all(x["exitTs"]<=y["entryTs"] for x,y in zip(l,l[1:])))
                    self.assertTrue(all(x["exitTs"]<END and x["funding"]==0 and x["modelOnly"] for x in l))
                    self.assertEqual([x["ts"] for x in m],list(range(START,END+M,M)))
                    self.assertFalse(s["unresolved"])
                    peak=10000;dd=0;first_latched=None
                    opened={x["ts"] for x in d if x["reason"]=="MODEL_ENTER"}
                    fee=s["bps"]/20000
                    for x in m:
                        # The replay observes pre-admission equity and then fee-debited equity at the same clock.
                        # The saved MTM is post-admission; reconstruct the pre-admission value exactly.
                        e=x["equity"]
                        if x["ts"] in opened:
                            pre=e+3000*fee if s["sizing"]=="FIXED_INITIAL" else e/(1-.3*fee)
                            peak=max(peak,pre);dd=max(dd,1-pre/peak)
                        peak=max(peak,e);dd=max(dd,1-e/peak)
                        self.assertTrue(near(x["dd"],1-x["equity"]/peak))
                        if x["latched"] and first_latched is None:first_latched=x["ts"]
                    self.assertTrue(near(100*dd,s["maxObservedDdPct"]))
                    self.assertTrue(near(m[-1]["equity"],s["terminalMarkedEquity"]))
                    self.assertEqual(first_latched is not None,s["ddLatched"])
                    if first_latched is not None:self.assertFalse(any(x["reason"]=="MODEL_ENTER" and x["ts"]>first_latched for x in d))
                    self.assertEqual(sum(x["netPnl"]>0 for x in l),s["wins"])
                    self.assertTrue(near(sum(x["netPnl"] for x in l),s["netRealizedPnl"]))
                    fee=s["bps"]/20000; cooldown={}
                    for x in l:
                        self.assertGreaterEqual(x["entryTs"],cooldown.get(x["symbol"],0));cooldown[x["symbol"]]=x["exitTs"]+12*H
                        self.assertTrue(near(x["entryFee"],x["quantityModel"]*x["entryPrice"]*fee));self.assertTrue(near(x["exitFee"],x["quantityModel"]*x["exitPrice"]*fee))
                        self.assertTrue(near(x["netPnl"],x["quantityModel"]*(x["entryPrice"]-x["exitPrice"])-x["entryFee"]-x["exitFee"]))
if __name__=="__main__":unittest.main()
