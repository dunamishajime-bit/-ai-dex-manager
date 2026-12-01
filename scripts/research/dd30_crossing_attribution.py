"""Audit all latest offline arms: DD first crossing, held exposure, admissions and gross drift."""
import pathlib,json,gzip,hashlib,collections,math
HOME=pathlib.Path.home()
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
RUNNERS=("V4","PENGU","Q102","FET","HYPE","IDLE","V52")
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    return json.loads(p.read_bytes())
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:
        for line in f:yield json.loads(line)
def audit_arm(p,pins,result):
    for name,h in pins.items():assert sha(p/name)==h,(p,name)
    decisions=list(rows(p/"decisions.jsonl.gz"));trades=list(rows(p/"trades.jsonl.gz"))
    admitted=[x for x in decisions if x["reason"]=="MODEL_ADMITTED"]
    id_owner={x["id"]:x["runner"] for x in admitted}
    assert len(id_owner)==len(admitted)
    stats={k:dict(admitted=sum(x["runner"]==k for x in admitted),closed=0,wins=0,netClosedPnl=0.,firstCross=None,postCrossAdmissions=[],sameClockAdmissions=[],maxDd=0.,blockedDd=0) for k in RUNNERS}
    for x in trades:
        k=x["runner"];s=stats[k];s["closed"]+=1;s["wins"]+=x["netPnl"]>0;s["netClosedPnl"]+=x["netPnl"]
    for x in decisions:
        if "DD30" in x["reason"]:stats[x["runner"]]["blockedDd"]+=1
    prev=None;count=0;drift=collections.Counter();max_recon=0.
    for x in rows(p/"mtm.jsonl.gz"):
        count+=1;t=x["atMs"];assert x["equity"]>0
        max_recon=max(max_recon,abs(x["equity"]-10000-sum(x["runnerMtm"].values())))
        if prev:assert t-prev["atMs"]==300000
        for k in RUNNERS:
            s=stats[k];v=x["runnerMaxDd"][k]
            assert v+1e-12>=s["maxDd"]
            if v>.30+1e-12 and s["firstCross"] is None:
                prevhold=[i for i in (prev["active"] if prev else []) if id_owner.get(i)==k]
                nowhold=[i for i in x["active"] if id_owner.get(i)==k]
                exit_ids=[z["id"] for z in trades if z["runner"]==k and z["exitTs"]==t]
                same=[z["id"] for z in admitted if z["runner"]==k and z["atMs"]==t]
                s["firstCross"]=dict(atMs=t,ddBefore=s["maxDd"],ddAfter=v,accountEquity=x["equity"],runnerPnlDelta=x["runnerMtm"][k]-(prev["runnerMtm"][k] if prev else 0.),priorHeld=prevhold,currentHeld=nowhold,sameClockExits=exit_ids,sameClockAdmissions=same,classification="EXISTING_POSITION_OR_EXIT" if prevhold and not same else "SAME_CLOCK_ORDER_REQUIRES_EVENT_TRACE" if same else "NO_PRIOR_POSITION_REQUIRES_TRACE")
            s["maxDd"]=v
        for f,cap in (("cryptoGross",3.),("stockGross",4.),("gross",4.25)):
            drift[f]+=x[f]>cap+1e-9
        prev=x
    assert count==result.get("mtmRows",count)
    assert max_recon<1e-6*max(10000,prev["equity"])
    for k,s in stats.items():
        c=s["firstCross"]
        if c:
            s["postCrossAdmissions"]=[x["id"] for x in admitted if x["runner"]==k and x["atMs"]>c["atMs"]]
            s["sameClockAdmissions"]=c["sameClockAdmissions"]
        assert math.isclose(s["maxDd"],result["runnerMaxDd"][k],rel_tol=1e-10,abs_tol=1e-10),(p,k)
    assert result.get("entryGrossBreaches",0)==0
    return dict(mtmRows=count,maxAccountReconciliationError=max_recon,entryGrossBreaches=result.get("entryGrossBreaches",0),markDrift=dict(drift),accountMaxDd=result["maxDd"],runners=stats)
def main():
    a=DOC/"updated-annual";s=DOC/"updated-synthetic"
    ap=read(a/"ledger-pins.json")["results"];sp=read(s/"ledger-pins.json")
    ar=read(a/"summary.json")["results"];sr=read(s/"matrix.json")["results"]
    arms={}
    for x in ar:
        name=x["exitPolicy"]+"/"+x["variant"]+"-"+str(x["bps"])+"-"+x["mode"]
        arms["annual/"+name]=audit_arm(HOME/"disdex-dd30-updated-annual-20261130"/name,ap[name],x)
    for x in sr:
        reg=x["regime"];arm=reg+"-"+str(x["bps"])+"-"+x["mode"]
        arms["synthetic/"+reg+"/"+arm]=audit_arm(HOME/"disdex-dd30-updated-synthetic-20261130"/reg/"joint"/arm,sp[reg+"/"+arm],x)
    assert len(arms)==40
    totals=collections.Counter();by=collections.Counter()
    for a in arms.values():
        totals["mtmRows"]+=a["mtmRows"];totals["entryGrossBreaches"]+=a["entryGrossBreaches"]
        for k,z in a["runners"].items():
            if z["firstCross"]:
                totals["ddCrossings"]+=1;by[z["firstCross"]["classification"]]+=1
                totals["admissionsStrictlyAfterObservedDD30"]+=len(z["postCrossAdmissions"])
                totals["sameClockAdmissions"]+=len(z["sameClockAdmissions"])
    out=DOC/"dd30-crossing-attribution-20261130.json"
    out.write_text(json.dumps(dict(schema="dd30-crossing-attribution/v1",orderAuthority=False,arms=arms,totals=dict(totals),classification=dict(by),limitations=["Model-only ledger; first observed crossing is end-of-5m-clock, same-clock ordering not inferred. Existing exposure can cross after admission; not a hard ceiling.","No official account reconciliation or authorization. Gross drift is marked exposure, not entry breach."]),indent=2)+"\n",encoding="utf8")
    print("TOTALS",dict(totals),dict(by),flush=True)
    for name,a in arms.items():
        if name.endswith("30-CURRENT_EQUITY"):print(name,[(k,round(z["maxDd"]*100,4),z["firstCross"]["classification"] if z["firstCross"] else None,len(z["postCrossAdmissions"])) for k,z in a["runners"].items()],flush=True)
if __name__=="__main__":main()
