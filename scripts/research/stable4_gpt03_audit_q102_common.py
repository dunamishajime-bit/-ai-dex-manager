"""Independent audit for the Q102 shared-tape annual candidate and wallet replay."""
import argparse,gzip,hashlib,json,math
from pathlib import Path
START=1759276800000;END=1790812800000;H=3600000;M=300000
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def require(c,msg):
    if not c:raise ValueError(msg)
def eq(x,y):return math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-7)
def loadgz(p):
    with gzip.open(p,"rt",encoding="utf8") as f:return json.load(f)
def audit(cp,wallet,addon,common,regime):
    cm=common/"aligned-manifest.json";am=addon/"prehistory-manifest.json"
    cmsha,amsha=sha(cm),sha(am)
    identity=hashlib.sha256(cm.read_bytes()+am.read_bytes()).hexdigest()
    require(cp.name.endswith("."+regime+"."+identity+".monthly"),"checkpoint identity")
    summary=wallet/"T05-wallet-summary.json";d=json.loads(summary.read_bytes())
    require(d["commonManifestSha256"]==cmsha and d["prehistoryManifestSha256"]==amsha,"manifest mismatch")
    require(d["regime"]==regime and d["seed"]==202611272401 and d["periodUtc"]==[START,END] and d["completeAnnual"] and d["clocks"]==8760,"period mismatch")
    require(d["orderAuthority"] is False and d["venueFillCertified"] is False,"authority")
    rows=[];files=[];cursor=START;parity=0
    for p in sorted(cp.glob("????-??.json")):
        v=json.loads(p.read_bytes())
        require(sha(p)==d["inputPins"][p.name],"checkpoint bytes")
        require(v["begin"]==cursor and v["orderAuthority"] is False,"checkpoint sequence")
        for r in v["records"]:
            require(r["decisionTs"]==cursor,"decision clock")
            rows.append(r);cursor+=H
        require(cursor==v["finish"],"checkpoint end")
        parity=v["parityChecks"];files.append({"role":"decision","name":p.name,"sha256":sha(p)})
    require(len(files)==12 and cursor==END and len(rows)==8760,"incomplete clocks")
    candidates={r["decisionTs"]:r for r in rows if r.get("signal",{}).get("side",0)!=0 and r.get("exit")}
    require(len(candidates)==d["candidateCount"],"candidate count")
    for t,r in candidates.items():
        s,e=r["signal"],r["exit"];require(s["dataCutoffTs"]==t-H and s["referenceTs"]==t,"future decision")
        if "entryPrice" in e:require(e["modelEntryTs"]==t+M and e["entryPrice"]>0,"entry clock")
        if "exitTs" in e:require(e["exitTs"]>t+M and e["exitTs"]<=END and e["exitPrice"]>0,"exit clock")
    files.append({"role":"wallet","name":summary.name,"sha256":sha(summary)})
    checks=[]
    for r in d["results"]:
        p=wallet/f'T05-{r["bps"]}-{r["sizing"]}.json.gz';v=loadgz(p);files.append({"role":"wallet","name":p.name,"sha256":sha(p)})
        require(v["summary"]==r and not v["fundEvents"],"wallet summary/funding")
        ledger,admission,marks=v["ledger"],v["admission"],v["marks"]
        require(len(marks)==(END-START)//M+1 and all(m["ts"]==START+i*M for i,m in enumerate(marks)),"mark clocks")
        require(len(ledger)==r["closed"] and sum(x["netPnl"]>0 for x in ledger)==r["wins"],"closed/wins")
        require(sum(a["reason"]=="MODEL_ENTER" for a in admission)==r["entered"],"admission count")
        require(len(admission)==len(candidates),"candidate admission count")
        for a in admission:
            require(a["decisionTs"] in candidates and a["ts"]==a["decisionTs"]+M,"admission identity")
        fee=r["bps"]/20000;last=START
        for x in ledger:
            e=candidates[x["decisionTs"]]["exit"]
            require(x["entryTs"]>=last and x["exitTs"]>x["entryTs"] and x["entryPrice"]==e["entryPrice"] and x["exitPrice"]==e["exitPrice"] and x["exitTs"]==e["exitTs"],"position overlap or price")
            require(eq(x["entryFee"],x["quantity"]*x["entryPrice"]*fee) and eq(x["exitFee"],x["quantity"]*x["exitPrice"]*fee),"fee arithmetic")
            require(eq(x["netPnl"],x["side"]*x["quantity"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"]),"PnL arithmetic")
            last=x["exitTs"]
        reconciled=not r["unknown"] and r["terminalOpen"] is None
        if reconciled:require(eq(10000+sum(x["netPnl"] for x in ledger),r["terminalMarkedEquity"]),"cash reconciliation")
        require(marks[-1]["equity"]==r["terminalMarkedEquity"],"terminal mark")
        peak=10000;dd=0.
        for m in marks:
            if m["equity"] is not None:
                peak=max(peak,m["equity"]);dd=max(dd,1-m["equity"]/peak)
        require(100*dd<=r["maxObservedDdPct"]+1e-7,"reported DD below observed marks")
        checks.append({**r,"cashReconciled":reconciled,"postMarkDdPct":100*dd})
    return {"schema":"gpt03-q102-common-replay-audit/v1","regime":regime,"start":START,"end":END,"seed":202611272401,"commonManifestSha256":cmsha,"prehistoryManifestSha256":amsha,"decisionClocks":len(rows),"candidateCount":len(candidates),"nativeParityClocks":parity,"files":files,"checks":checks,"orderAuthority":False,"fullNativeBt":False,"limitations":["Standalone wallet and necessary-condition screening, sampled native parity only. No actual fills or joint wallet.","Postmark DD is a lower bound on pre/post admission model DD. No synthetic funding."]}
def main():
    p=argparse.ArgumentParser()
    for n in ("cp","wallet","addon","common","report"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--regime",required=True);a=p.parse_args()
    d=audit(a.cp,a.wallet,a.addon,a.common,a.regime)
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,sort_keys=True,indent=2);f.write("\n")
    print(json.dumps({k:v for k,v in d.items() if k!="files"},sort_keys=True),flush=True)
if __name__=="__main__":main()
