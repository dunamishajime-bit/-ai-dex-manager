"""Independent accounting evidence checks for bounded V4 and P91 offline models."""
import collections,gzip,hashlib,json,math,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
P=ROOT/"docs/research/stable4-dd30-gpt01"
S=1759276800000;E=1790812800000;M=300000;H=3600000
def load(p):
    with gzip.open(p,"rt",encoding="utf-8") as f:return json.load(f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7)
def pins(r):
    for path,pin in r["sourcePins"].items():
        b=subprocess.check_output(["git","show",r["sourceCommit"]+":"+path],cwd=ROOT)
        assert hashlib.sha256(b).hexdigest()==pin,path
        assert (ROOT/path).read_bytes().replace(b"\r\n",b"\n")==b.replace(b"\r\n",b"\n"),path
class Evidence(unittest.TestCase):
    def test_v4_model(self):
        p=P/"v4-exit";s=json.loads((p/"T03-exit-summary.json").read_bytes());pins(s)
        self.assertFalse(s["fullNativeBt"]);self.assertFalse(s["orderAuthority"]);self.assertFalse(s["venueFillCertified"])
        a=load(p/"T03-independent-model-exits.json.gz");self.assertEqual(len(a["models"]),1464);models={m["key"]:m for m in a["models"]};self.assertEqual(len(models),1464)
        self.assertEqual(collections.Counter(m["reason"] for m in models.values()),s["modelExitCounts"])
        for r in s["results"]:
            d=load(p/f'T03-{r["bps"]}-{r["sizing"]}.json.gz');self.assertEqual(d["summary"],r)
            self.assertEqual(len(d["admission"]),1464);self.assertEqual({x["key"] for x in d["admission"]},set(models))
            self.assertEqual([x["ts"] for x in d["marks"]],list(range(S,E+M,M)));self.assertEqual(len(d["ledger"]),r["closed"])
            self.assertEqual(sum(x["reason"]=="MODEL_ENTER" for x in d["admission"]),r["entered"])
            self.assertEqual(sum(x["netPnl"]>0 for x in d["ledger"]),r["wins"])
            fee=r["bps"]/20000;fund=collections.defaultdict(float)
            for x in d["fundEvents"]:fund[x["key"]]+=x["amount"]
            for x in d["ledger"]:
                self.assertTrue(x["modelOnly"]);self.assertLess(x["exitTs"],E)
                self.assertTrue(near(x["entryFee"],x["qty"]*x["entryPrice"]*fee));self.assertTrue(near(x["exitFee"],x["qty"]*x["exitPrice"]*fee));self.assertTrue(near(fund[x["key"]],x["funding"]))
                sg=1 if x["side"]=="LONG" else -1
                self.assertTrue(near(x["netPnl"],sg*x["qty"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"]+x["funding"]))
            for x in d["marks"]:
                live=[models[k]["candidate"] for k in x["active"]];self.assertLessEqual(sum(c["route"].startswith("R21_") for c in live),1)
                bysym=collections.defaultdict(set)
                for c in live:bysym[c["symbol"]].add(c["effectiveSide"])
                self.assertTrue(all(len(v)==1 for v in bysym.values()))
            latched=next((x["ts"] for x in d["marks"] if x["latched"]),None)
            if latched is not None:self.assertFalse(any(x["reason"]=="MODEL_ENTER" and x["ts"]>latched for x in d["admission"]))
            self.assertTrue(near(d["marks"][-1]["equity"],r["terminalMarkedEquity"]))
            self.assertTrue(near(100*max(x["dd"] for x in d["marks"]),r["maxObservedDdPct"]))
    def test_p91_model(self):
        p=P/"p91";s=json.loads((p/"T04-summary.json").read_bytes());pins(s)
        self.assertFalse(s["fullNativeBt"]);self.assertFalse(s["orderAuthority"]);self.assertFalse(s["venueFillCertified"])
        d=load(p/"T04-candidates-and-exits.json.gz");self.assertEqual(len(d["decisions"]),8760);self.assertEqual(len(d["models"]),76)
        self.assertEqual([x["decisionTs"] for x in d["decisions"]],list(range(S+M,E+M,H)))
        self.assertEqual(collections.Counter(x["status"] for x in d["decisions"]),s["statusCounts"])
        models={x["id"]:x for x in d["models"]};self.assertEqual(len(models),76)
        for x in models.values():
            self.assertEqual(x["entryTs"],x["review"]["modelEntryEarliestTs"]);self.assertEqual(x["review"]["sourceCutoffTs"],x["entryTs"]-M-H)
            self.assertTrue(all(x["entryTs"]<f["ts"]<E for f in x["exits"]))
            self.assertTrue(near(sum(f["fraction"] for f in x["exits"]),1))
        for r in s["results"]:
            a=load(p/f'T04-{r["bps"]}-{r["sizing"]}.json.gz');self.assertEqual(a["summary"],r)
            self.assertEqual(len(a["admission"]),76);self.assertEqual({x["id"] for x in a["admission"]},set(models))
            self.assertEqual([x["ts"] for x in a["marks"]],list(range(S,E+M,M)))
            l=a["ledger"];self.assertEqual(len(l),r["closed"]);self.assertEqual(sum(x["netPnl"]>0 for x in l),r["wins"])
            self.assertTrue(all(x["exitTs"]<=y["entryTs"] for x,y in zip(l,l[1:])))
            funding=collections.defaultdict(float);realized=collections.defaultdict(float);fees=collections.defaultdict(float)
            for f in a["fundEvents"]:funding[f["id"]]+=f["amount"]
            for f in a["partialEvents"]:realized[f["id"]]+=f["pnl"];fees[f["id"]]+=f["fee"]
            for x in l:
                self.assertTrue(near(x["funding"],funding[x["id"]]));self.assertTrue(near(x["exitFee"],fees[x["id"]]))
                self.assertTrue(near(x["netPnl"],realized[x["id"]]-x["entryFee"]-x["exitFee"]+x["funding"]))
            self.assertTrue(near(a["marks"][-1]["equity"],r["terminalMarkedEquity"]))
            self.assertTrue(near(100*max(x["dd"] for x in a["marks"]),r["maxObservedDdPct"]))
if __name__=="__main__":unittest.main()
