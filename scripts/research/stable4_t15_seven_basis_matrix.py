"""Summarize and hash audited seven-sleeve synthetic basis stress outputs."""
import pathlib,hashlib,json,shutil,sys
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","SQUEEZE","REVERSAL")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def aggregate(root,doc):
    r=dict(schema="stable4-t15-seven-basis-matrix/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,allSevenModeled=True,period=[1759276800000,1790812800000],seed=202611272401,results=[],files={},mtmRows=0,stockDecisions=0,stockAdmissions=0,stockClosed=0,stockDailyTrips=0,stockDailyCloses=0,entryGrossBreaches=0,admissionsAfterObservedRunnerDD30=0,admissionsAfterV52DailyTrip=0,markGrossBreachRows=0,cryptoDriftRows=0,stockDriftRows=0,totalDriftRows=0,limits=["Shared-market synthetic basis overlay, not actual L2 or official fills. Native candidate and management methods run on joint equity and exposure. No virtual preemption or pending/partial order simulation.","Runner-only cumulative DD30. V52 daily 3.5% modeled using joint equity at first tradable observation; closed-session stock marks carried from last tradable quote. Diagnostic daily equity hold, fee-net crypto compound sizing, HYPE ceiling assumption and FET24 retained."])
    for reg in REGIMES:
        p=root/f"disdex-t15-seven-basis-{reg}-20261130-v2";s=json.loads((p/"summary.json").read_bytes());a=json.loads((p/"audit.json").read_bytes())
        assert sha(p/"summary.json")==a["reportSha256"] and not s["orderAuthority"] and not s["fullNativeSevenRunnerBt"]
        assert s["regime"]==reg and s["period"]==r["period"] and s["seed"]==r["seed"] and len(s["results"])==4
        for name,kind in (("summary.json","WALLET"),("audit.json","AUDIT")):
            dst=doc/f"STABLE4_T15_SEVEN_BASIS_{reg}_{kind}_20261130.json"
            if dst.exists():assert sha(dst)==sha(p/name)
            else:shutil.copyfile(p/name,dst)
            r["files"][dst.name]=sha(dst)
        for x in s["results"]:
            z=a["arms"][f'{reg}-{x["bps"]}-{x["mode"]}']
            r["results"].append({"regime":reg,**{f:x[f] for f in ("bps","mode","finalEquity","maxDd","runnerMaxDd","closed","wins","terminalOpen","entryGrossMax","maxCryptoGross","maxStockGross","markGrossMax","stockDecisions")},"audit":z})
            r["stockDecisions"]+=x["stockDecisions"]
            for k in ("mtmRows","stockAdmissions","stockClosed","stockDailyTrips","stockDailyCloses","entryGrossBreaches","admissionsAfterObservedRunnerDD30","admissionsAfterV52DailyTrip","markGrossBreachRows","cryptoDriftRows","stockDriftRows","totalDriftRows"):r[k]+=z[k]
    assert len(r["results"])==24 and r["mtmRows"]==2522904
    assert r["entryGrossBreaches"]==r["admissionsAfterObservedRunnerDD30"]==r["admissionsAfterV52DailyTrip"]==0
    (doc/"STABLE4_T15_SEVEN_BASIS_MATRIX_20261130.json").write_bytes((json.dumps(r,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
    print(json.dumps({k:v for k,v in r.items() if k not in ("results","files")},ensure_ascii=True))
    for x in r["results"]:print(x["regime"],x["bps"],x["mode"],round(x["finalEquity"],2),round(x["maxDd"]*100,4),x["closed"],x["wins"],x["audit"]["stockClosed"])
if __name__=="__main__":aggregate(pathlib.Path.home(),pathlib.Path("docs/research"))
