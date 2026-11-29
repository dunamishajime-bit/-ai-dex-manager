"""Recompute all trade components, daily latch, and MTM for annual joint proxy."""
import collections,gzip,hashlib,json,math,pathlib,sys
import numpy as np
from stable4_t14_annual_yahoo_joint import inputs,D,START,END,M
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main(root):
    sp=root/"summary.json";s=json.loads(sp.read_bytes());assert len(s["results"])==8 and not s["orderAuthority"] and not s["fullNativeSevenRunnerBt"]
    shared,p,a,r,vol,ages,overlay,pins=inputs();assert pins==s["stockPins"]
    tp=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz";assert sha(tp)==s["cryptoTapeSha256"]
    cs={c["id"]:c for c in json.loads(gzip.decompress(tp.read_bytes()))["candidates"]};assert len(cs)==2465
    original=json.loads((D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json").read_bytes())
    for f,h in original["marketPins"].items():assert sha(shared/f)==h
    terminal_marks={}
    for sym in {c["symbol"] for c in cs.values() if c["entryFilter"] is None}:
        z=next(x for x in rows(shared/f"public-v4/ASTER/{sym}/5m.jsonl.gz") if x[0]==END-M) if sym in {c["symbol"] for c in cs.values() if c["entryFilter"] is None and c["exitTs"] is None} else None
        if z:terminal_marks[sym]=z[4]
    def quote(sym,t,side):
        i=(t-START)//M;assert 0<=i<len(a[sym]) and a[sym][i,8]
        return float(a[sym][i,1])*(1+side*4/20000)
    result={"schema":"stable4-t14-annual-yahoo-joint-audit/v1","reportSha256":sha(sp),"orderAuthority":False,"fullNativeSevenRunnerBt":False,"arms":{}}
    for z in s["results"]:
        k=f'{z["variant"]}-{z["bps"]}-{z["mode"]}';d=root/k
        for f,h in z["ledgerSha256"].items():assert sha(d/f)==h
        de=list(rows(d/"decisions.jsonl.gz"));tr={v["id"]:v for v in rows(d/"trades.jsonl.gz")};daily=list(rows(d/"v52daily.jsonl.gz"))
        ad={x["id"]:x for x in de if x["reason"]=="MODEL_ADMITTED"}
        assert len(de)==len(cs)+z["stockDecisions"] and len({v["id"] for v in de})==len(de)
        assert {x["id"] for x in de if x["runner"]!="V52"}==set(cs)
        assert len(ad)==len(tr)+z["terminalOpen"] and len(tr)==z["closed"] and set(ad)-set(tr)==set(z["terminalOpenIds"])
        fee=z["bps"]/20000;fundsum=feesum=terminal_delta=terminal_unreal=err=0.;stock_count=zero_prior=zero_current=zero_exit=daily_closes=0
        for id,x in ad.items():
            if x["runner"]=="V52":
                stock_count+=1;c=x["candidate"];sym=c["symbol"];t=x["atMs"];sg=1 if c["side"]=="BUY" else -1;i=(t-START)//M
                ep=quote(sym,t,-sg);assert near(ep,c["entryPrice"])
                zero_prior+=int(vol[sym][i-1]==0);zero_current+=int(vol[sym][i]==0)
                if id in tr:
                    v=tr[id];assert v["runner"]=="V52" and v["symbol"]==sym
                    xp=quote(sym,v["exitTs"],-sg);assert near(xp,v["exitPrice"])
                    zero_exit+=int(vol[sym][(v["exitTs"]-START)//M]==0);daily_closes+=v["exitReason"]=="V52_STRATEGY_DAILY_LOSS_3P5"
                    xs=[{"fraction":1.,"price":xp,"ts":v["exitTs"]}]
                else:xs=[]
                fs=[];mark=float(a[sym][np.flatnonzero(a[sym][:,8])[-1],1])
            else:
                c=cs[id];assert c["entryFilter"] is None;ep=c["entryPrice"];sg=1 if c["side"]=="LONG" else -1;sym=c["symbol"];fs=c["fundingEvents"]
                xs=c["partialExits"] if c["runner"]=="PENGU" else ([{"fraction":1.,"price":c["exitPrice"],"ts":c["exitTs"]}] if id in tr else [])
                mark=terminal_marks.get(sym)
            q=x["notional"]/ep;ef=x["notional"]*fee
            fund=sum(e["cashflowPerUnit"]*q*(1-sum(u["fraction"] for u in xs if u["ts"]<e["atMs"])) for e in fs)
            gain=sum(sg*q*u["fraction"]*(u["price"]-ep) for u in xs);xf=sum(q*u["fraction"]*u["price"]*fee for u in xs)
            fundsum+=fund;feesum+=ef+xf
            if id in tr:
                v=tr[id];assert near(v["entryPrice"],ep) and near(v["qty"],q) and near(v["entryFee"],ef) and near(v["exitFee"],xf) and near(v["funding"],fund)
                assert near(v["netPnl"],gain-ef-xf+fund);err=max(err,abs(v["netPnl"]-(gain-ef-xf+fund)))
            else:
                terminal_delta+=gain-ef-xf+fund;assert mark is not None;terminal_unreal+=sg*q*(1-sum(u["fraction"] for u in xs))*(mark-ep)
        assert near(z["terminalCash"],10000+sum(v["netPnl"] for v in tr.values())+terminal_delta)
        assert near(z["finalEquity"],z["terminalCash"]+terminal_unreal) and near(z["funding"],fundsum) and near(z["fees"],feesum)
        assert len(daily)==z["stockDailyTrips"]
        trips={v["at"]//86400000:v["at"] for v in daily};assert all(v["latch"]["tripped"] and not v["latch"]["failClosed"] for v in daily)
        assert not any(v["runner"]=="V52" and v["atMs"]//86400000 in trips and v["atMs"]>=trips[v["atMs"]//86400000] for v in ad.values())
        if z["variant"]=="PRIOR_VOLUME":assert zero_prior==0
        first={};n=0;last=None;peak=10000.;dd=0.;drifts=[0,0,0];anydrift=0
        for v in rows(d/"mtm.jsonl.gz"):
            n+=1
            if last:assert v["atMs"]-last["atMs"]==M
            eq=v["equity"];peak=max(peak,eq);dd=max(dd,1-eq/peak)
            assert near(10000+sum(v["runnerMtm"].values()),eq) and v["dd"]+1e-10>=dd and near(v["cryptoGross"]+v["stockGross"],v["gross"])
            drift=[v["cryptoGross"]>3+1e-9,v["stockGross"]>4+1e-9,v["gross"]>4.25+1e-9];drifts=[a+b for a,b in zip(drifts,drift)];anydrift+=any(drift)
            for r1,v1 in v["runnerMaxDd"].items():
                if v1>.30+1e-12:first.setdefault(r1,v["atMs"])
            last=v
        assert n==z["mtmRows"]==105121 and near(last["equity"],z["finalEquity"]) and near(last["dd"],z["maxDd"])
        assert drifts==[z["cryptoDriftRows"],z["stockDriftRows"],z["totalDriftRows"]] and anydrift==z["markGrossBreachRows"]
        assert sum(v["runner"] in first and v["atMs"]>first[v["runner"]] for v in ad.values())==0 and z["entryGrossBreaches"]==0
        result["arms"][k]=dict(mtmRows=n,closed=len(tr),wins=z["wins"],stockAdmissions=stock_count,stockClosed=sum(v["runner"]=="V52" for v in tr.values()),stockDailyTrips=len(daily),stockDailyCloses=daily_closes,stockPriorVolumeZero=zero_prior,stockCurrentVolumeZero=zero_current,stockExitVolumeZero=zero_exit,entryGrossBreaches=0,afterRunnerDD30=0,afterV52DailyTrip=0,markGrossBreachRows=anydrift,terminalOpen=z["terminalOpen"],funding=fundsum,fees=feesum,maxComponentError=err,byRunner={rr:{"closed":sum(v["runner"]==rr for v in tr.values()),"pnl":sum(v["netPnl"] for v in tr.values() if v["runner"]==rr),"wins":sum(v["runner"]==rr and v["netPnl"]>0 for v in tr.values())} for rr in last["runnerMtm"]})
        print(k,result["arms"][k],flush=True)
    (root/"audit.json").write_bytes((json.dumps(result,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
