"""Independent reconciliation of joint seven-sleeve synthetic stress ledger."""
import pathlib,sys,json,gzip,hashlib,math,collections
import numpy as np
from stable4_t15_seven_basis_stress import peer,ROOT,START,END,M
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def records(p):
    with gzip.open(p,"rt",encoding="utf-8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def audit(folder):
    sp=folder/"summary.json";s=json.loads(sp.read_bytes());assert not s["orderAuthority"] and not s["fullNativeSevenRunnerBt"]
    reg=s["regime"];p,ph=peer();assert ph==s["peerSourceSha256"]
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
    m=shared/"aligned-manifest.json";assert sha(m)==s["commonManifestSha256"]
    a,r,ip=p.load_case(shared,json.loads(m.read_bytes()),reg);assert ip==s["marketPins"];overlay=p.make_overlay(a,reg)
    tape=pathlib.Path.home()/f"disdex-t15-common-six-{reg}-20261130/candidate-tape.json.gz";assert sha(tape)==s["cryptoTapeSha256"]
    cs={x["id"]:x for x in json.loads(gzip.decompress(tape.read_bytes()))["candidates"]}
    def quote(sym,t,side):
        i=(t-p.ORIGIN)//M;assert a[sym][i,8] and START<=t<END
        basis,spread,depth=overlay[sym];mid=float(a[sym][i,1])*(1+float(basis[i])/10000)
        return mid*(1+side*float(spread[i])/20000)
    result=dict(schema="stable4-t15-seven-basis-audit/v1",reportSha256=sha(sp),orderAuthority=False,fullNativeSevenRunnerBt=False,arms={})
    for z in s["results"]:
        k=f'{reg}-{z["bps"]}-{z["mode"]}';d=folder/k
        for f,h in z["ledgerSha256"].items():assert sha(d/f)==h
        de=list(records(d/"decisions.jsonl.gz"));tr={x["id"]:x for x in records(d/"trades.jsonl.gz")};daily=list(records(d/"v52daily.jsonl.gz"))
        ad={x["id"]:x for x in de if x["reason"]=="MODEL_ADMITTED"}
        assert len(de)==len(cs)+z["stockDecisions"] and len({x["id"] for x in de})==len(de)
        assert {x["id"] for x in de if x["runner"]!="V52"}==set(cs)
        assert len(ad)==len(tr)+z["terminalOpen"] and len(tr)==z["closed"]
        assert set(ad)-set(tr)==set(z["terminalOpenIds"])
        fee=z["bps"]/20000;maxerr=0.;terminal_delta=0.;stock_count=0;daily_closes=0
        for id,x in ad.items():
            if x["runner"]=="V52":
                stock_count+=1;c=x["candidate"];sym=c["symbol"];t=x["atMs"];sg=1 if c["side"]=="BUY" else -1
                ep=quote(sym,t,-sg);assert near(ep,c["entryPrice"])
                if id in tr:
                    v=tr[id];assert v["runner"]=="V52" and v["symbol"]==sym
                    xp=quote(sym,v["exitTs"],-sg);assert near(xp,v["exitPrice"])
                    if v["exitReason"]=="V52_STRATEGY_DAILY_LOSS_3P5":daily_closes+=1
                    xs=[{"fraction":1.,"price":xp}]
                else:xs=[]
            else:
                c=cs[id];ep=c["entryPrice"];sg=1 if c["side"]=="LONG" else -1
                xs=c["partialExits"] if c["runner"]=="PENGU" else ([{"fraction":1.,"price":c["exitPrice"]}] if id in tr else [])
            q=x["notional"]/ep;ef=x["notional"]*fee;gain=sum(sg*q*u["fraction"]*(u["price"]-ep) for u in xs);xf=sum(q*u["fraction"]*u["price"]*fee for u in xs)
            if id in tr:
                v=tr[id];assert near(v["entryPrice"],ep) and near(v["qty"],q) and near(v["entryFee"],ef) and near(v["exitFee"],xf)
                assert near(v["netPnl"],gain-ef-xf);maxerr=max(maxerr,abs(v["netPnl"]-gain+ef+xf))
            else:terminal_delta+=gain-ef-xf
        assert near(z["terminalCash"],10000+sum(v["netPnl"] for v in tr.values())+terminal_delta)
        assert len(daily)==z["stockDailyTrips"]
        trips={x["at"]//86400000:x["at"] for x in daily};assert all(x["latch"]["tripped"] and not x["latch"]["failClosed"] for x in daily)
        assert not any(x["runner"]=="V52" and x["atMs"]//86400000 in trips and x["atMs"]>=trips[x["atMs"]//86400000] for x in ad.values())
        first={};n=0;last=None;peak=10000.;dd=0.;drifts=[0,0,0];anydrift=0
        for x in records(d/"mtm.jsonl.gz"):
            n+=1
            if last:assert x["atMs"]-last["atMs"]==M
            eq=x["equity"];peak=max(peak,eq);dd=max(dd,1-eq/peak)
            assert near(10000+sum(x["runnerMtm"].values()),eq) and x["dd"]+1e-10>=dd
            assert near(x["cryptoGross"]+x["stockGross"],x["gross"])
            drift=[x["cryptoGross"]>3+1e-9,x["stockGross"]>4+1e-9,x["gross"]>4.25+1e-9];drifts=[a+b for a,b in zip(drifts,drift)];anydrift+=any(drift)
            for runner,v in x["runnerMaxDd"].items():
                if v>.30+1e-12:first.setdefault(runner,x["atMs"])
            last=x
        assert n==z["mtmRows"]==105121 and near(last["equity"],z["finalEquity"]) and near(last["dd"],z["maxDd"])
        assert drifts==[z["cryptoDriftRows"],z["stockDriftRows"],z["totalDriftRows"]] and anydrift==z["markGrossBreachRows"]
        assert sum(x["runner"] in first and x["atMs"]>first[x["runner"]] for x in ad.values())==0 and z["entryGrossBreaches"]==0
        result["arms"][k]=dict(mtmRows=n,stockAdmissions=stock_count,stockClosed=sum(x["runner"]=="V52" for x in tr.values()),stockDailyTrips=len(daily),stockDailyCloses=daily_closes,entryGrossBreaches=0,admissionsAfterObservedRunnerDD30=0,admissionsAfterV52DailyTrip=0,markGrossBreachRows=anydrift,cryptoDriftRows=drifts[0],stockDriftRows=drifts[1],totalDriftRows=drifts[2],maxTradeComponentError=maxerr,byRunner={r:{"closed":sum(x["runner"]==r for x in tr.values()),"pnl":sum(x["netPnl"] for x in tr.values() if x["runner"]==r),"wins":sum(x["runner"]==r and x["netPnl"]>0 for x in tr.values())} for r in last["runnerMtm"]})
        print(k,json.dumps(result["arms"][k]),flush=True)
    (folder/"audit.json").write_bytes((json.dumps(result,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":audit(pathlib.Path(sys.argv[1]))
