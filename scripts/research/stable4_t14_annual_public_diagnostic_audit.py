"""Independent annual accounting audit, public marks and rates only."""
import pathlib,sys,json,gzip,math,hashlib,collections
from stable4_t14_annual_public_diagnostic import START,END,M
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf-8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main(root):
    sp=root/"summary.json";s=json.loads(sp.read_bytes());assert not s["orderAuthority"] and not s["fullNativeSevenRunnerBt"]
    tp=root/"candidate-tape.json.gz";assert sha(tp)==s["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(tp.read_bytes()));cs={c["id"]:c for c in tape["candidates"]};assert len(cs)==2465
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03"
    assert sha(shared/"public-v4/data-manifest.json")==s["marketManifestSha256"]
    assert sha(shared/"public-funding-reference/reference-manifest.json")==s["fundingManifestSha256"]
    assert sha(shared/"aster-funding-supplement/supplement-manifest.json")==s["fundingSupplementSha256"]
    for f,h in s["marketPins"].items():assert sha(shared/f)==h
    rates={};marks={}
    for sym in sorted({c["symbol"] for c in cs.values() if c["entryFilter"] is None}):
        f=next(shared/x for x in s["marketPins"] if x.endswith(f"ASTER/{sym}/funding.jsonl.gz"))
        rates[sym]=[(int(z[0]),float(z[1])) for z in rows(f)]
        marks[sym]={int(z[0]):float(z[4]) for z in rows(shared/f"public-v4/ASTER/{sym}/5m.jsonl.gz")}
    count=0
    for c in cs.values():
        if c["entryFilter"] is not None:assert not c["fundingEvents"];continue
        t=c["entryTs"];end=c["exitTs"] or END;sg=1 if c["side"]=="LONG" else -1
        expected=[(ft,rate) for ft,rate in rates[c["symbol"]] if t<ft<end]
        assert len(expected)==len(c["fundingEvents"])
        for (ft,rate),z in zip(expected,c["fundingEvents"]):
            price=marks[c["symbol"]][ft//M*M-M]
            assert z["sourceTs"]==ft and z["rate"]==rate and z["atMs"]==((ft+M-1)//M)*M
            assert near(z["markProxy"],price) and near(z["cashflowPerUnit"],-sg*rate*price)
            count+=1
    assert count==7043
    report=dict(schema="stable4-t14-public-diagnostic-audit/v1",reportSha256=sha(sp),candidateTapeSha256=sha(tp),verifiedFundingEvents=count,orderAuthority=False,fullNativeSevenRunnerBt=False,arms={})
    for a in s["results"]:
        key=f'ANNUAL-{a["bps"]}-{a["mode"]}';d=root/key
        for f,h in a["ledgerSha256"].items():assert sha(d/f)==h
        de=list(rows(d/"decisions.jsonl.gz"));ad={x["id"]:x for x in de if x["reason"]=="MODEL_ADMITTED"};tr={x["id"]:x for x in rows(d/"trades.jsonl.gz")}
        assert len(de)==len(cs) and {x["id"] for x in de}==set(cs)
        assert len(tr)==a["closed"] and len(ad)==len(tr)+a["terminalOpen"] and set(ad)-set(tr)==set(a["terminalOpenIds"])
        fee=a["bps"]/20000;fundsum=feesum=terminal_delta=0.;terminal_pnl=0.;err=0.;partial=0
        for id,x in ad.items():
            c=cs[id];assert c["entryFilter"] is None
            ep=c["entryPrice"];q=x["notional"]/ep;sg=1 if c["side"]=="LONG" else -1;ef=x["notional"]*fee
            exits=c["partialExits"] if c["runner"]=="PENGU" else ([{"fraction":1.,"price":c["exitPrice"],"ts":c["exitTs"]}] if id in tr else [])
            if len(exits)>1:partial+=1
            fund=sum(z["cashflowPerUnit"]*q*(1-sum(e["fraction"] for e in exits if e["ts"]<z["atMs"])) for z in c["fundingEvents"])
            gain=sum(sg*q*e["fraction"]*(e["price"]-ep) for e in exits);xf=sum(q*e["fraction"]*e["price"]*fee for e in exits)
            fundsum+=fund;feesum+=ef+xf
            if id in tr:
                v=tr[id];assert near(v["qty"],q) and near(v["entryFee"],ef) and near(v["exitFee"],xf) and near(v["funding"],fund)
                net=gain-ef-xf+fund;assert near(v["netPnl"],net);err=max(err,abs(v["netPnl"]-net))
            else:
                terminal_delta+=gain-ef-xf+fund;terminal_pnl+=sg*q*(1-sum(e["fraction"] for e in exits))*(marks[c["symbol"]][END-M]-ep)
        assert near(fundsum,a["funding"]) and near(feesum,a["fees"])
        assert near(10000+sum(v["netPnl"] for v in tr.values())+terminal_delta,a["terminalCash"])
        assert near(a["terminalCash"]+terminal_pnl,a["finalEquity"])
        n=0;first={};last=None;peak=10000.;dd=0.;gross=0.;drift=0
        for z in rows(d/"mtm.jsonl.gz"):
            n+=1
            if last:assert z["atMs"]-last["atMs"]==M
            eq=z["equity"];peak=max(peak,eq);dd=max(dd,1-eq/peak)
            assert near(10000+sum(z["runnerMtm"].values()),eq) and z["dd"]+1e-10>=dd
            for r,v in z["runnerMaxDd"].items():
                if v>.30+1e-12:first.setdefault(r,z["atMs"])
            gross=max(gross,z["gross"]);drift+=z["gross"]>3+1e-9;last=z
        assert n==105121 and near(last["equity"],a["finalEquity"]) and near(last["dd"],a["maxDd"])
        assert near(gross,a["markGrossMax"]) and drift==a["markGrossBreachRows"]
        late=sum(x["runner"] in first and x["atMs"]>first[x["runner"]] for x in ad.values())
        assert late==0 and a["entryGrossBreaches"]==0
        report["arms"][key]=dict(mtmRows=n,admitted=len(ad),closed=len(tr),terminalOpen=a["terminalOpen"],terminalUnrealized=terminal_pnl,funding=fundsum,fees=feesum,firstRunnerDdCrossing=first,afterObservedRunnerDD30=late,entryGrossBreaches=0,markGrossBreaches=drift,partialModelsAdmitted=partial,maxTradeComponentError=err,byRunner={r:{"closed":sum(v["runner"]==r for v in tr.values()),"pnl":sum(v["netPnl"] for v in tr.values() if v["runner"]==r),"wins":sum(v["runner"]==r and v["netPnl"]>0 for v in tr.values())} for r in s["scope"]})
        print(key,report["arms"][key],flush=True)
    (root/"audit.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
