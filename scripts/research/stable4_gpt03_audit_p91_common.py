"""Audit standalone P91 common tape evidence; keep candidate and wallet outputs separate."""
import argparse,gzip,hashlib,json,math
from pathlib import Path
START=1759276800000;END=1790812800000;M=300000;H=3600000
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def load(p):
    with gzip.open(p,"rt",encoding="utf8") as f:return json.load(f)
def eq(x,y):return math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-7)
def require(condition,msg):
    if not condition:raise ValueError(msg)
def audit(root,addon,regime):
    m=json.loads((addon/"prehistory-manifest.json").read_bytes())
    c=next(x for x in m["cases"] if x["regime"]==regime)
    p=addon/c["p91"]["path"];require(sha(p)==c["p91"]["sha256"],"input mismatch")
    summary=root/"T04-summary.json";d=json.loads(summary.read_bytes())
    require(d["inputSha256"]==sha(p) and d["scenario"]["commonManifestSha256"]==m["commonManifestSha256"],"wrong common input")
    require(d["grossMode"]=="STRICT_FIXED_1X" and d["marketMode"]=="SYNTHETIC" and d["clocks"]==8760,"wrong mode/period")
    require(d["orderAuthority"] is False and d["venueFillCertified"] is False,"not offline")
    require(d["scenario"]["seed"]==m["seed"] and d["scenario"]["regime"]==regime and d["scenario"]["studyDays"]==365,"wrong scenario")
    require(all(v==0 for v in d["invalidBars"].values()),"invalid source row")
    cp=root/"T04-candidates-and-exits.json.gz";can=load(cp)
    require(len(can["decisions"])==8760 and len(can["models"])==d["candidateCount"],"candidate counts")
    require(len({x["id"] for x in can["models"]})==len(can["models"]),"duplicate models")
    for x in can["models"]:
        require(START<=x["entryTs"]<END,"outside evaluation")
        last=x["entryTs"];total=0.
        for y in x["exits"]:
            require(last<y["ts"]<END and y["price"]>0 and 0<y["fraction"]<=1,"exit invalid")
            last=y["ts"];total+=y["fraction"]
        require(total<=1+1e-9,"over-close")
        if x["status"]=="MODELED_EXIT_NOT_FILL":require(eq(total,1),"closed quantity")
    files=[{"name":summary.name,"sha256":sha(summary)},{"name":cp.name,"sha256":sha(cp)}]
    checks=[]
    for r in d["results"]:
        p=root/f'T04-{r["bps"]}-{r["sizing"]}.json.gz';v=load(p)
        files.append({"name":p.name,"sha256":sha(p)})
        require(v["summary"]==r,"summary mismatch")
        ledger=v["ledger"];marks=v["marks"];admission=v["admission"]
        require(len(marks)==(END-START)//M+1 and marks[0]["ts"]==START and marks[-1]["ts"]==END,"marks timeline")
        require(all(x["ts"]==START+i*M for i,x in enumerate(marks)),"missing mark")
        require(len(ledger)==r["closed"] and sum(x["netPnl"]>0 for x in ledger)==r["wins"],"closed/wins mismatch")
        require(sum(x["reason"]=="MODEL_ENTER" for x in admission)==r["entered"],"entry count")
        require(not v["fundEvents"],"synthetic funding present")
        for x in ledger:
            require(x["entryFee"]>=0 and x["exitFee"]>=0 and x["exitTs"]>x["entryTs"],"fee/time")
        if not r["unknown"] and r["terminalOpen"] is None:
            require(eq(10000+sum(x["netPnl"] for x in ledger),r["terminalMarkedEquity"]),"cash reconciliation")
        require(marks[-1]["equity"]==r["terminalMarkedEquity"],"terminal mark mismatch")
        for a in admission:
            if a["reason"]=="MODEL_ENTER":
                z=marks[(a["ts"]-START)//M]
                require(z["positionId"]==a["id"],"admitted id not marked")
        checks.append({"bps":r["bps"],"sizing":r["sizing"],"closed":r["closed"],"wins":r["wins"],"terminalMarkedEquity":r["terminalMarkedEquity"],"maxObservedDdPct":r["maxObservedDdPct"],"ddLatched":r["ddLatched"],"terminalOpen":r["terminalOpen"],"unknown":r["unknown"],"cashReconciled":not r["unknown"] and r["terminalOpen"] is None})
    return {"schema":"gpt03-p91-common-replay-audit/v1","regime":regime,"start":START,"end":END,"seed":m["seed"],"commonManifestSha256":m["commonManifestSha256"],"prehistoryManifestSha256":sha(addon/"prehistory-manifest.json"),"inputSha256":d["inputSha256"],"candidateCount":d["candidateCount"],"modeledExitCounts":d["modelStatusCounts"],"grossMode":d["grossMode"],"fundingPolicy":m["fundingPolicy"],"orderAuthority":False,"fullNativeBt":False,"files":files,"checks":checks,"limits":["Standalone modeled P91, no venue fills or seven-runner wallet parity. Reported DD is peer model's observation; not separately reconstructed from pre-admission marks.","Input common market shares venue OHLC; separate independent-venue stress needed. No synthetic funding."]}
def main():
    p=argparse.ArgumentParser()
    for n in ("root","addon","report"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--regime",required=True);a=p.parse_args()
    d=audit(a.root,a.addon,a.regime)
    a.report.parent.mkdir(parents=True,exist_ok=True)
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,sort_keys=True,indent=2);f.write("\n")
    print(json.dumps(d,sort_keys=True),flush=True)
if __name__=="__main__":main()
