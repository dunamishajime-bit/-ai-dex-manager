"""Independent accounting check of the known prefix; no extrapolation through unknown."""
import pathlib,json,gzip,hashlib,math,sys,collections
from stable4_t14_annual_q102_mixed_strict import joint,prepare,START,END,M,D
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main(out):
    sp=out/"summary.json";s=json.loads(sp.read_bytes());assert len(s["results"])==8
    assert not s["orderAuthority"] and not s["fullNativeSevenRunnerBt"]
    shared,p,a,r,vol,ages,overlay,pins=joint.inputs();assert pins==s["stockPins"]
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tape,bars,rec=prepare(shared,pathlib.Path(td))
        assert rec==s["inputReceipt"] and sha(out/"candidate-tape.json.gz")==rec["candidateTapeSha256"]
    cs={c["id"]:c for c in tape["candidates"]};assert len(cs)==2886
    report={"schema":"stable4-t14-q102-mixed-strict-prefix-audit/v1","orderAuthority":False,"fullNativeSevenRunnerBt":False,"reportSha256":sha(sp),"candidateTapeSha256":rec["candidateTapeSha256"],"arms":{}}
    for z in s["results"]:
        key=f'{z["variant"]}-{z["bps"]}-{z["mode"]}';d=out/key
        for f,h in z["ledgerSha256"].items():assert sha(d/f)==h
        assert z["finalEquity"] is None and z["unresolved"] and z["lastKnownTs"]+M==z["unresolved"]["firstUnknownTs"]
        last=z["lastKnownTs"];dec=list(rows(d/"decisions.jsonl.gz"));tr={v["id"]:v for v in rows(d/"trades.jsonl.gz")}
        assert len({v["id"] for v in dec})==len(dec)
        assert {v["id"] for v in dec if v["runner"]!="V52"}=={c["id"] for c in cs.values() if c["entryTs"]<=last}
        assert all(v["atMs"]<=last for v in dec)
        ad={v["id"]:v for v in dec if v["reason"]=="MODEL_ADMITTED"};assert len(ad)==len(tr)+z["terminalOpen"]
        assert set(ad)-set(tr)==set(z["terminalOpenIds"])
        assert len(cs)-sum(v["runner"]!="V52" for v in dec)==z["notEvaluatedCandidates"]
        fee=z["bps"]/20000.;changes=collections.defaultdict(list);positions={}
        for id,v in ad.items():
            t=v["atMs"];notional=v["notional"]
            if v["runner"]=="V52":
                c=v["candidate"];sym=c["symbol"];sg=1 if c["side"]=="BUY" else -1
                i=(t-START)//M;assert a[sym][i,8];ep=float(a[sym][i,1])*(1-sg*4/20000);assert near(ep,c["entryPrice"])
                xs=[]
                if id in tr:
                    xt=tr[id]["exitTs"];j=(xt-START)//M;assert a[sym][j,8];xp=float(a[sym][j,1])*(1-sg*4/20000);assert near(xp,tr[id]["exitPrice"]);xs=[dict(ts=xt,price=xp,fraction=1.)]
                fs=[];venue="STOCK_PROXY"
            else:
                c=cs[id];assert c["entryFilter"] is None;sg=1 if c["side"]=="LONG" else -1;sym=c["symbol"];ep=c["entryPrice"];venue=c.get("referenceVenue") or "ASTER"
                xs=c["partialExits"] if c["runner"]=="PENGU" else ([dict(ts=c["exitTs"],price=c["exitPrice"],fraction=1.)] if id in tr else [])
                fs=c["fundingEvents"]
                if c.get("unknownFrom") is not None:assert c["unknownFrom"]>last
            q=notional/ep;ef=q*ep*fee
            positions[id]=dict(runner=v["runner"],symbol=sym,venue=venue,sign=sg,ep=ep,q=q,remaining=q,entryTs=t)
            changes[t].append(("entry",id,ef,0))
            for f in fs:
                if f["atMs"]<=last:changes[f["atMs"]].append(("fund",id,f["cashflowPerUnit"],0))
            gain=xf=fund=0.
            for x in xs:
                if x["ts"]<=last:
                    changes[x["ts"]].append(("exit",id,x["price"],x["fraction"]))
                    gain+=sg*q*x["fraction"]*(x["price"]-ep);xf+=q*x["fraction"]*x["price"]*fee
            fund=sum(f["cashflowPerUnit"]*q*(1-sum(x["fraction"] for x in xs if x["ts"]<f["atMs"])) for f in fs if f["atMs"]<=last)
            if id in tr:
                v1=tr[id];assert near(v1["qty"],q) and near(v1["entryFee"],ef) and near(v1["exitFee"],xf) and near(v1["funding"],fund) and near(v1["netPnl"],gain-ef-xf+fund)
        cash=10000.;net={r:0. for r in ("V52","PENGU","V4","Q102","FET","HYPE","IDLE")};active={};fees=funding=0.;lastStock={};n=0;maxerr=0.;first={};peak=10000.;dd=0.
        for row in rows(d/"mtm.jsonl.gz"):
            t=row["atMs"];assert t==START+n*M and t<=last;n+=1
            i=(t-START)//M
            if i<len(a[next(iter(a))]) and a[next(iter(a))][i,8]:
                lastStock={sym:float(ar[i,1]) for sym,ar in a.items()}
            for kind,id,x,y in sorted(changes.get(t,[]),key=lambda x:{"fund":0,"exit":1,"entry":2}[x[0]]):
                v=positions[id];r=v["runner"]
                if kind=="entry":cash-=x;net[r]-=x;fees+=x;active[id]=v
                elif kind=="fund":
                    amt=v["remaining"]*x;cash+=amt;net[r]+=amt;funding+=amt
                else:
                    q=min(v["remaining"],v["q"]*y);gain=v["sign"]*q*(x-v["ep"]);xf=q*x*fee
                    cash+=gain-xf;net[r]+=gain-xf;fees+=xf;v["remaining"]-=q
                    if v["remaining"]<=v["q"]*1e-9:del active[id]
            pnl=dict(net);gross={"crypto":0.,"stock":0.}
            for id,v in active.items():
                price=lastStock[v["symbol"]] if v["venue"]=="STOCK_PROXY" else v["ep"] if v["entryTs"]==t else float(bars[(v["venue"],v["symbol"])][i,4])
                assert math.isfinite(price) and price>0
                pnl[v["runner"]]+=v["sign"]*v["remaining"]*(price-v["ep"])
                gross["stock" if v["runner"]=="V52" else "crypto"]+=v["remaining"]*price
            eq=10000+sum(pnl.values());assert set(row["active"])==set(active)
            assert near(row["cash"],cash) and near(row["equity"],eq)
            assert all(near(row["runnerMtm"][r],pnl[r]) for r in pnl)
            assert near(row["cryptoGross"],gross["crypto"]/eq) and near(row["stockGross"],gross["stock"]/eq)
            maxerr=max(maxerr,abs(eq-row["equity"]));peak=max(peak,eq);dd=max(dd,1-eq/peak)
            for r,x in row["runnerMaxDd"].items():
                if x>.30+1e-12:first.setdefault(r,t)
        assert n==z["mtmRows"] and near(eq,z["lastKnownEquity"]) and near(cash,z["terminalCash"]) and near(fees,z["fees"]) and near(funding,z["funding"])
        assert dd<=z["maxDd"]+1e-10 and not any(v["runner"] in first and v["atMs"]>first[v["runner"]] for v in ad.values())
        assert all(u["id"] in active and cs[u["id"]]["unknownFrom"]==last+M for u in z["unresolved"]["positions"])
        report["arms"][key]=dict(mtmRows=n,closed=len(tr),terminalOpen=len(active),notEvaluatedCandidates=z["notEvaluatedCandidates"],lastKnownTs=last,lastKnownEquity=eq,firstUnknownTs=last+M,finalEquity=None,entryGrossBreaches=z["entryGrossBreaches"],maxComponentError=maxerr,admissionsAfterObservedDd30=0)
        print(key,report["arms"][key],flush=True)
    (out/"audit.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
