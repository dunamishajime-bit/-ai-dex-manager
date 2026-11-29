"""Offline evidence checks for GPT01 R21. No market downloads or order access."""
import collections,gzip,hashlib,json,math,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
P=ROOT/"docs/research/stable4-dd30-gpt01"
S=1759276800000; E=1790812800000; M=300000; H=3600000
def load(name):
    with gzip.open(P/name,"rt",encoding="utf-8") as f:return json.load(f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7)
class R21Evidence(unittest.TestCase):
    def test_pinned_sources_and_candidates(self):
        r=json.loads((P/"T02-summary.json").read_bytes())
        self.assertEqual(r["sourceCommit"],"41a7674285f6db85714d7030beac9c7c458655ff")
        for path,pin in r["sourcePins"].items():
            raw=subprocess.check_output(["git","show",r["sourceCommit"]+":"+path],cwd=ROOT)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),pin["gitSha256"])
            self.assertEqual((ROOT/path).read_bytes().replace(b"\r\n",b"\n"),raw.replace(b"\r\n",b"\n"))
        self.assertEqual((r["clocks"],r["candidates"],len(r["symbols"])),(8760,390,13))
        self.assertEqual((r["parity"]["expected"],r["parity"]["missing"],len(r["parity"]["extra"])),(378,[],12))
        self.assertFalse(r["orderAuthority"]);self.assertFalse(r["venueFillCertified"]);self.assertFalse(r["fullNativeBt"])
        a=load("T02-candidates-and-independent-model-exits.json.gz")
        self.assertEqual([x["ts"] for x in a["decisions"]],list(range(S,E,H)))
        ids=[i for x in a["decisions"] for i in x["candidateIds"]]
        self.assertEqual(ids,[x["candidate"]["id"] for x in a["models"]])
        self.assertEqual(len(set(ids)),390)
        self.assertEqual(collections.Counter(x["candidate"]["route"] for x in a["models"]),{"R21_OLD24":307,"R21_NEW48":83})
        for x in a["models"]:
            c=x["candidate"];self.assertEqual(c["side"],"SHORT");self.assertEqual(c["gross"],.3)
            if x["exitTs"] is not None:
                self.assertTrue(c["ts"]<x["exitTs"]<E)
                self.assertLessEqual(x["exitTs"]-c["ts"],(24 if c["route"]=="R21_OLD24" else 48)*H)
                self.assertTrue(all(c["ts"]<f["ts"]<x["exitTs"] for f in x["funding"]))
    def test_all_four_models(self):
        r=json.loads((P/"T02-summary.json").read_bytes())
        candidates=load("T02-candidates-and-independent-model-exits.json.gz")["models"]
        byid={x["candidate"]["id"]:x for x in candidates}
        self.assertEqual(len(r["results"]),4)
        for s in r["results"]:
            b=s["bps"]; mode=s["sizing"]; fee=b/20000
            a=load(f"T02-{b}-{mode}.json.gz");self.assertEqual(a["summary"],s)
            l=a["ledger"];m=a["marks"];d=a["admission"]
            self.assertEqual(len(d),len(candidates));self.assertEqual({x["id"] for x in d},set(byid))
            self.assertEqual((len(l),s["entered"],s["closed"]),(114,115,114))
            self.assertEqual(len(m),105121);self.assertEqual([x["ts"] for x in m],list(range(S,E+M,M)))
            self.assertTrue(all(x["exitTs"]<=y["entryTs"] for x,y in zip(l,l[1:])))
            self.assertEqual([x["id"] for x in d if x["ts"]==1777132800000 and x["reason"]=="MODEL_ENTER"],["R21_OLD24|BNB|1777132800000"])
            mark={x["ts"]:x for x in m};fund=collections.defaultdict(float);cooldown={}
            for f in a["fundEvents"]:fund[f["id"]]+=f["amount"]
            for x in l:
                self.assertTrue(x["modelOnly"]);self.assertEqual(x["grossRequest"],.3)
                self.assertGreaterEqual(x["entryTs"],cooldown.get(x["symbol"],0))
                cooldown[x["symbol"]]=x["exitTs"]+12*H
                q=x["quantityModel"];ep=x["entryPrice"];xp=x["exitPrice"]
                self.assertTrue(near(x["entryFee"],q*ep*fee));self.assertTrue(near(x["exitFee"],q*xp*fee))
                self.assertTrue(near(x["funding"],fund[x["id"]]))
                self.assertTrue(near(x["netPnl"],q*(ep-xp)-x["entryFee"]-x["exitFee"]+x["funding"]))
                self.assertTrue(near(x["notional"],3000 if mode=="FIXED_INITIAL" else .3*(mark[x["entryTs"]]["equity"]+x["entryFee"])))
            self.assertEqual(sum(x["netPnl"]>0 for x in l),s["wins"])
            self.assertTrue(near(sum(x["netPnl"] for x in l),s["netRealizedPnl"]))
            self.assertTrue(near(m[-1]["equity"],s["terminalMarkedEquity"]))
            peak=10000;dd=0
            for x in m:
                peak=max(peak,x["equity"]);dd=max(dd,1-x["equity"]/peak)
                self.assertTrue(near(x["dd"],1-x["equity"]/peak))
            self.assertTrue(near(dd*100,s["maxObservedDdPct"]))
            self.assertEqual(m[-1]["positionId"],s["terminalOpen"]);self.assertFalse(s["unresolved"])
if __name__=="__main__":unittest.main()

