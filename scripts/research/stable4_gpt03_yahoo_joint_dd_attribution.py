"""Attribute existing annual joint-model drawdowns without altering trades or optimizing.
Read only sealed MTM, candidate and decision ledgers. End-of-M5 attribution, not tick-exact.
"""
import argparse,collections,datetime,gzip,hashlib,json,math,subprocess
from pathlib import Path
START=1759276800000;END=1790812800000;M=300000
PIN="816c36e09a160b70815b2f570de4a63aae1f1123"
TAPE="docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"
TAPE_SHA="e984a0e387f9d8dfbcde062b05c7583cb939dfbb0d848acf2ff6b84174906670"
def sha(b):return hashlib.sha256(b).hexdigest()
def iso(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
def records(p):
    with gzip.open(p,"rt",encoding="utf8") as f:return list(map(json.loads,f))
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def period(peak,trough):
    contributions={r:trough["runnerMtm"][r]-v for r,v in peak["runnerMtm"].items()}
    loss=peak["equity"]-trough["equity"]
    assert near(sum(contributions.values()),-loss)
    return {"peakUtc":iso(peak["atMs"]),"troughUtc":iso(trough["atMs"]),"peakTs":peak["atMs"],"troughTs":trough["atMs"],"peakEquity":peak["equity"],"troughEquity":trough["equity"],"loss":loss,"drawdown":loss/peak["equity"],"runnerDelta":contributions,"lossContributionPctOfNet":{r:-100*v/loss if loss else 0 for r,v in contributions.items()},"peakActive":peak["active"],"troughActive":trough["active"]}
def group(rows,key):
    d={}
    for r in rows:
        k=key(r);z=d.setdefault(k,{"closed":0,"wins":0,"netPnl":0.,"grossLoss":0.,"grossProfit":0.,"fees":0.,"funding":0.})
        z["closed"]+=1;z["wins"]+=r["netPnl"]>0;z["netPnl"]+=r["netPnl"];z["grossLoss"]+=min(0,r["netPnl"]);z["grossProfit"]+=max(0,r["netPnl"]);z["fees"]+=r["entryFee"]+r["exitFee"];z["funding"]+=r["funding"]
    return dict(sorted(d.items(),key=lambda x:x[1]["netPnl"]))
def audit(root,res,cs):
    p=root/f'{"PRIOR_VOLUME" if res["priorVolumeDiagnostic"] else "BASE"}-{res["bps"]}-{res["mode"]}'
    for n,h in res["ledgerSha256"].items():assert sha((p/n).read_bytes())==h
    mtm=records(p/"mtm.jsonl.gz");tr=records(p/"trades.jsonl.gz");de=records(p/"decisions.jsonl.gz")
    assert len(mtm)==105121 and all(x["atMs"]==START+i*M for i,x in enumerate(mtm))
    peak=mtm[0];worst=period(peak,peak);peak_row=trough_row=peak;first={};prev=mtm[0];indices={r:1. for r in prev["runnerMtm"]};ipeak=indices.copy();ipeak_rows={r:prev for r in indices};worst_runner={}
    for z in mtm:
        if z["equity"]>peak["equity"]:peak=z
        dd=1-z["equity"]/peak["equity"]
        if dd>worst["drawdown"]:
            worst=period(peak,z);peak_row=peak;trough_row=z
        for r,v in z["runnerMaxDd"].items():
            if v>.30:first.setdefault(r,z)
            indices[r]*=1+(z["runnerMtm"][r]-prev["runnerMtm"][r])/prev["equity"]
            if indices[r]>ipeak[r]:ipeak[r]=indices[r];ipeak_rows[r]=z
            d=1-indices[r]/ipeak[r]
            if d>worst_runner.get(r,{}).get("reconstructedEndM5Dd",0):
                worst_runner[r]={"reconstructedEndM5Dd":d,"peakUtc":iso(ipeak_rows[r]["atMs"]),"troughUtc":iso(z["atMs"]),"peakTs":ipeak_rows[r]["atMs"],"troughTs":z["atMs"],"peakIndex":ipeak[r],"troughIndex":indices[r],"runnerMtmDelta":z["runnerMtm"][r]-ipeak_rows[r]["runnerMtm"][r]}
        prev=z
    assert worst["drawdown"]<=res["maxDd"]+1e-9 and near(mtm[-1]["equity"],res["finalEquity"])
    for t in tr:
        if t["id"] in cs:t["route"]=cs[t["id"]]["route"];t["side"]=cs[t["id"]]["side"]
        else:t["route"]=t["id"].split(":")[1];t["side"]="V52_MODEL_SIDE"
        t["hoursHeld"]=(t["exitTs"]-t["entryTs"])/3600000
    ad={x["id"]:x for x in de if x["reason"]=="MODEL_ADMITTED"}
    def overlap(a,b,r=None):
        rows=[x for x in tr if (r is None or x["runner"]==r) and x["entryTs"]<=b and x["exitTs"]>=a]
        return [{"id":x["id"],"runner":x["runner"],"symbol":x["symbol"],"route":x["route"],"side":x["side"],"entryUtc":iso(x["entryTs"]),"exitUtc":iso(x["exitTs"]),"hoursHeld":x["hoursHeld"],"notional":ad[x["id"]]["notional"],"netPnlWholeTrade":x["netPnl"],"exitReason":x["exitReason"],"entryPrice":x["entryPrice"],"exitPrice":x["exitPrice"]} for x in sorted(rows,key=lambda x:x["netPnl"])]
    v4=[x for x in tr if x["runner"]=="V4"]
    assert near(sum(x["netPnl"] for x in v4),res["audit"]["byRunner"]["V4"]["pnl"])
    stops={r:{"timeUtc":iso(z["atMs"]),"equity":z["equity"],"runnerDd":z["runnerMaxDd"][r],"active":[i for i in z["active"] if i.startswith(r+":")],"subsequentAdmitted":sum(x["runner"]==r and x["atMs"]>z["atMs"] for x in ad.values())} for r,z in first.items()}
    assert all(x["subsequentAdmitted"]==0 for x in stops.values())
    worst["overlappingTrades"]=overlap(worst["peakTs"],worst["troughTs"])
    v4dd=worst_runner.get("V4",{})
    if v4dd:v4dd["overlappingTrades"]=overlap(v4dd["peakTs"],v4dd["troughTs"],"V4")
    return {"feeBps":res["bps"],"mode":res["mode"],"priorVolumeDiagnostic":res["priorVolumeDiagnostic"],"finalEquity":res["finalEquity"],"reportedAccountDd":res["maxDd"],"reportedRunnerDd":res["runnerMaxDd"],"worstAccountEndM5":worst,"runnerEndM5Reconstruction":worst_runner,"firstObservedRunnerDD30":stops,"V4":{"byRoute":group(v4,lambda x:x["route"]),"bySymbol":group(v4,lambda x:x["symbol"]),"bySide":group(v4,lambda x:x["side"]),"byExit":group(v4,lambda x:x["exitReason"]),"decisionReasons":dict(collections.Counter(x["reason"] for x in de if x["runner"]=="V4"))},"limits":["Whole-trade net PnL of overlapping trades is not interval PnL. Interval contributions are exact difference of runner marked PnL in sealed M5 ledger.","Runner index reconstructed from end-of-clock equity; original engine also advances within clock, so reported cumulative DD controls, not reconstructed DD. No counterfactual strategy changes."]}
def main():
    p=argparse.ArgumentParser()
    for n in ("root","report","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();b=a.report.read_bytes();d=json.loads(b)
    assert (a.root/"summary.json").read_bytes()==b
    raw=subprocess.check_output(["git","show",PIN+":"+TAPE]);assert sha(raw)==TAPE_SHA
    cs={x["id"]:x for x in json.loads(gzip.decompress(raw))["candidates"]};assert len(cs)==2465
    out={"schema":"gpt03-seven-yahoo-dd-attribution/v1","sourceReportSha256":sha(b),"candidateTapeSha256":TAPE_SHA,"orderAuthority":False,"fullNativeSevenRunnerBt":False,"results":[]}
    for x in d["results"]:
        r=audit(a.root,x,cs);out["results"].append(r)
        w=r["worstAccountEndM5"]
        print(r["feeBps"],r["mode"],r["priorVolumeDiagnostic"],w["peakUtc"],w["troughUtc"],round(w["drawdown"]*100,4),{k:round(v,2) for k,v in w["runnerDelta"].items()},flush=True)
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2,sort_keys=True,allow_nan=False);f.write("\n")
if __name__=="__main__":main()
