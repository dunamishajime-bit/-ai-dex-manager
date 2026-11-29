"""Independently audit six-sleeve synthetic candidate and quantity ledger."""
import pathlib,sys,gzip,json,hashlib,math,collections
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def records(p):
    with gzip.open(p,"rt",encoding="utf-8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def audit(root):
    sp=root/"summary.json";s=json.loads(sp.read_bytes());assert not s["orderAuthority"] and not s["fullSevenRunnerBt"]
    tp=root/"candidate-tape.json.gz";assert sha(tp)==s["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(tp.read_bytes()));c={x["id"]:x for x in tape["candidates"]};assert len(c)==len(tape["candidates"])
    assert dict(collections.Counter(x["runner"] for x in c.values()))==s["candidateCounts"]
    report={"schema":"stable4-t15-common-six-audit/v1","reportSha256":sha(sp),"orderAuthority":False,"fullSevenRunnerBt":False,"arms":{}}
    for a in s["results"]:
        k=f'{tape["regime"]}-{a["bps"]}-{a["mode"]}';d=root/k
        for f,h in a["ledgerSha256"].items():assert sha(d/f)==h
        de=list(records(d/"decisions.jsonl.gz"));tr={x["id"]:x for x in records(d/"trades.jsonl.gz")}
        ad={x["id"]:x for x in de if x["reason"]=="MODEL_ADMITTED"}
        assert len(de)==len(c) and {x["id"] for x in de}==set(c)
        assert len(tr)==a["closed"] and len(ad)==len(tr)+a["terminalOpen"]
        assert set(ad)-set(tr)==set(a["terminalOpenIds"])
        rate=a["bps"]/20000.;partial=0;terminal_partial=0.;terminal_fee=0.;maxerr=0.
        for id,decision in ad.items():
            m=c[id];n=decision["notional"];ep=m["entryPrice"];q=n/ep;sign=1 if m["side"]=="LONG" else -1
            entryfee=n*rate
            if m["runner"]=="PENGU":
                xs=m["partialExits"];profit=sum(sign*q*z["fraction"]*(z["price"]-ep) for z in xs);exitfee=sum(q*z["fraction"]*z["price"]*rate for z in xs)
                if len(xs)>1:partial+=1
            elif id in tr:
                profit=sign*q*(m["exitPrice"]-ep);exitfee=q*m["exitPrice"]*rate
            else:profit=exitfee=0.
            if id in tr:
                z=tr[id];assert near(z["qty"],q) and near(z["entryFee"],entryfee) and near(z["exitFee"],exitfee)
                err=abs(z["netPnl"]-(profit-entryfee-exitfee));assert near(z["netPnl"],profit-entryfee-exitfee);maxerr=max(maxerr,err)
            else:terminal_partial+=profit-exitfee;terminal_fee+=entryfee
        assert near(a["terminalCash"],10000+sum(z["netPnl"] for z in tr.values())+terminal_partial-terminal_fee)
        n=0;first={};last=None;peak=10000.;dd=0.;gross=0.;cross=0
        for x in records(d/"mtm.jsonl.gz"):
            n+=1
            if last:assert x["atMs"]-last["atMs"]==300000
            eq=x["equity"];peak=max(peak,eq);dd=max(dd,1-eq/peak)
            assert near(eq,10000+sum(x["runnerMtm"].values())) and x["dd"]+1e-10>=dd
            for runner,v in x["runnerMaxDd"].items():
                if v>.30+1e-12:first.setdefault(runner,x["atMs"])
            gross=max(gross,x["gross"]);cross+=x["gross"]>3+1e-9;last=x
        assert n==a["mtmRows"]==105121 and near(last["equity"],a["finalEquity"]) and near(last["dd"],a["maxDd"]) and near(gross,a["markGrossMax"]) and cross==a["markGrossBreachRows"]
        late=sum(z["runner"] in first and z["atMs"]>first[z["runner"]] for z in ad.values())
        assert late==0 and a["entryGrossBreaches"]==0
        report["arms"][k]={"mtmRows":n,"candidateRows":len(c),"admitted":len(ad),"closed":len(tr),"terminalOpen":a["terminalOpen"],"partialModelsAdmitted":partial,"maxTradeComponentError":maxerr,"afterObservedRunnerDD30":late,"entryGrossBreaches":0,"markGrossBreaches":cross,"byRunner":{r:{"closed":sum(z["runner"]==r for z in tr.values()),"pnl":sum(z["netPnl"] for z in tr.values() if z["runner"]==r),"wins":sum(z["runner"]==r and z["netPnl"]>0 for z in tr.values())} for r in s["scope"]}}
        print(k,report["arms"][k],flush=True)
    (root/"audit.json").write_bytes((json.dumps(report,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":audit(pathlib.Path(sys.argv[1]))
