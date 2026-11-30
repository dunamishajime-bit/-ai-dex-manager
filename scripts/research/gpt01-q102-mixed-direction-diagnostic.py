"""Extend GPT03's already fixed causal direction diagnostic to mixed historical records.
Descriptive only: no strategy gating, optimization, or new trading decisions."""
import collections,gzip,hashlib,json,math,subprocess,sys
from pathlib import Path
CORE="a555e507d5c09441daf35c976a90181775cbf07f"
PEER="ae46b6ebe44593018236115d7787b903d8e5d367"
P="docs/research/stable4-dd30-gpt01/"
H=3600000
def sha(b):return hashlib.sha256(b).hexdigest()
def main(root,merged):
    pins={}
    def get(rev,p):
        b=subprocess.check_output(["git","show",rev+":"+p]);pins[rev+":"+p]=sha(b)
        return json.loads(gzip.decompress(b) if p.endswith(".gz") else b)
    m=get(CORE,P+"q102/T05-aster-first-binance-gap-data.json")
    peer=get(PEER,"docs/research/gpt03-data-infrastructure/q102-native-selected-loss-audit.json")
    native=get(CORE,P+"q102/T05-d126-reconciled-screen.json")
    old={x["decisionTs"]:x["signal"] for x in native["observations"] if x["signal"]["side"]}
    raw=(root/"public-v4/data-manifest.json").read_bytes();assert sha(raw)==m["marketManifestSha256"]
    mm={(g["venue"],g["symbol"],x["interval"]):x for g in json.loads(raw)["groups"] for x in g["outputs"]}
    rows=get(CORE,P+"q102-aster-first-overdue-exits/T05-independent-exits.json.gz")["rows"]
    assert len(rows)==459
    cache={};dataPins={}
    def load(v,s):
        k=(v,s)
        if k not in cache:
            if v=="MIXED":
                x=next(x for x in m["rows"] if x["symbol"]==s and x["interval"]=="1h")
                b=(merged/x["outputFile"]).read_bytes();assert sha(b)==x["outputSha256"]
            else:
                x=mm[v,s,"1h"];b=(root/"public-v4"/x["path"]).read_bytes();assert sha(b)==x["sha256"]
            rr=list(map(json.loads,gzip.decompress(b).splitlines()))
            cache[k]={r[0]:r for r in rr if all(math.isfinite(float(x)) for x in r[1:5]) and float(r[4])>0}
            assert len(cache[k])<=len(rr);dataPins[v+"/"+s]=sha(b)
        return cache[k]
    def feature(rr,t):
        out={}
        for n in (6,12,24):
            b=t//(n*H)*(n*H);a=b-(n+1)*H;z=b-H
            assert z+H<=t
            out[str(n)]=100*(float(rr[z][4])/float(rr[a][4])-1) if all(k in rr for k in range(a,z+H,H)) else None
        return out
    def direction(f,sg):
        return "UNKNOWN" if any(x is None for x in f.values()) else "ALIGNED" if all(sg*x>0 for x in f.values()) else "NOT_ALIGNED"
    records=[]
    for r in rows:
        t=r["decisionTs"];s=r["signal"];sym=s["symbol"];sg=s["side"]
        f={v:feature(load(v,sym),t) for v in ("ASTER","BINANCE","MIXED")}
        records.append({"decisionTs":t,"symbol":sym,"family":s["family"],"side":sg,"dataCutoffTs":t-H,"entryVenue":r["entryVenue"],"exitStatus":r["exit"]["status"],"features":f,"direction":{v:direction(x,sg) for v,x in f.items()}})
    by={r["decisionTs"]:r for r in records};assert len(by)==459
    # Compare peer's raw feature values on the 38 overlapping native signals.
    import datetime
    checks=0
    for x in peer["candidates"]:
        t=int(datetime.datetime.fromisoformat(x["decisionUtc"]).timestamp()*1000)
        r=by[t];assert t in old and r["symbol"]==x["symbol"]
        for v in ("ASTER","BINANCE"):
            for n,y in x["causalFeatures"][v]["closedAlignedReturnPct"].items():
                z=r["features"][v][n]
                assert (z is None and y is None) or math.isclose(z,y,rel_tol=1e-10,abs_tol=1e-10),(t,v,n,z,y)
                checks+=1
    assert checks==228
    arms=[]
    for bps in (10,30):
      for sizing in ("FIXED_INITIAL","CURRENT_EQUITY"):
        d=get(CORE,P+f"q102-aster-first-overdue-wallet/T05-{bps}-{sizing}.json.gz")
        g={}
        for v in ("ASTER","BINANCE","MIXED"):
            for label in ("ALIGNED","NOT_ALIGNED","UNKNOWN"):
                rr=[r for r in d["ledger"] if by[r["decisionTs"]]["direction"][v]==label]
                g[v+"/"+label]={"closed":len(rr),"wins":sum(r["netPnl"]>0 for r in rr),"netPnl":sum(r["netPnl"] for r in rr)}
            assert sum(g[v+"/"+x]["closed"] for x in ("ALIGNED","NOT_ALIGNED","UNKNOWN"))==170
        arms.append({"bps":bps,"sizing":sizing,"groups":g})
    out={"schema":"gpt01-q102-fixed-direction-diagnostic/v1","coreCommit":CORE,"peerCommit":PEER,"inputPins":pins,"dataPins":dataPins,"candidateCount":459,"peerFeatureValuesMatched":checks,"records":records,"arms":arms,"orderAuthority":False,"releaseRecommended":False,"limits":["Extends GPT03 fixed completed UTC D/12H/6H close-return diagnostic; no new filters or parameter search.","Direction group cashflows are historical descriptive attribution, not counterfactual returns, and not evidence of future predictive power. Model fills only."]}
    Path(P+"handoff/q102-mixed-direction-diagnostic.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("PEER_VALUES_MATCH",checks)
    for a in arms:print(a["bps"],a["sizing"],json.dumps(a["groups"]))
if __name__=="__main__":main(Path(sys.argv[1]),Path(sys.argv[2]))
