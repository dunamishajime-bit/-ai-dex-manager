"""Audit Q102 closed history readiness on SHA-pinned shared public data; no signal changes."""
import argparse,collections,gzip,hashlib,json,math
from datetime import datetime,timezone
from pathlib import Path
H=3600000;START=1759276800000;END=1790812800000;N=5400
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def finite(x):
    return isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x)
def valid_bar(r):
    t,o,h,l,c,v,e,q=r[:8]
    return e==t+H-1 and all(finite(x) for x in (o,h,l,c,v,q)) and min(o,l,c)>0 and h>=max(o,c) and l<=min(o,c) and min(v,q)>=0
def ready_clocks(rows,start=START,end=END,n=N):
    by={};dup=set()
    for r in rows:
        t=r[0]
        if t%H or not start-n*H<=t<end:continue
        if t in by:dup.add(t)
        by[t]=r
    for t in dup:by.pop(t,None)
    valid=set(t for t,r in by.items() if valid_bar(r))
    opens=set(t for t,r in by.items() if finite(r[1]) and r[1]>0)
    out=set();miss=0
    for t in range(start-n*H,start,H):miss+=t not in valid
    for t in range(start,end,H):
        if miss==0 and t in opens:out.add(t)
        miss-=int(t-n*H not in valid)
        miss+=int(t not in valid)
    return out
def utc(t):return datetime.fromtimestamp(t/1000,timezone.utc).isoformat() if t is not None else None
def run(root,manifest,reference,output):
    m=json.loads(manifest.read_bytes());r=json.loads(reference.read_bytes())
    assert r["historyHours"]==N and len(r["symbols"])==20
    idx={(g["venue"],g["symbol"],g["sourceInterval"]):g["outputs"][0] for g in m["groups"]}
    result=[]
    for venue in ("ASTER","BINANCE"):
        allready=set(range(START,END,H));symbols=[]
        for s in r["symbols"]:
            g=idx[(venue,s,"1h")];p=root/g["path"]
            if sha(p)!=g["sha256"]:raise ValueError("source digest mismatch")
            with gzip.open(p,"rt",encoding="utf8") as f:ok=ready_clocks(json.loads(x) for x in f)
            allready.intersection_update(ok)
            symbols.append({"symbol":s,"sha256":g["sha256"],"ready":len(ok),"blocked":8760-len(ok),"firstReady":utc(min(ok) if ok else None),"lastReady":utc(max(ok) if ok else None)})
        bymonth=collections.Counter(utc(t)[:7] for t in allready)
        result.append({"venue":venue,"nativeAster":venue=="ASTER","ready":len(allready),"blocked":8760-len(allready),"firstReady":utc(min(allready) if allready else None),"lastReady":utc(max(allready) if allready else None),"readyByMonth":dict(sorted(bymonth.items())),"symbols":symbols})
        print(venue,len(allready),"ready",8760-len(allready),"blocked",flush=True)
    doc={"schema":"gpt03-q102-public-v4-readiness/v1","sourceClass":"PUBLIC_HISTORY_COVERAGE_ONLY","orderAuthority":False,"fullQ102AnnualReplay":False,"window":[START,END],"historyHours":N,"sourceManifestSha256":sha(manifest),"referenceSha256":sha(reference),"priorNativeReadyClocks":r["readyClocks"],"results":result,"syntheticClockOnly":{"warmupHours":240,"earliestPossibleDecisionUtc":utc(START+(N-240)*H),"potentialClocksAfterWarmup":8760-(N-240),"fullNativeReadiness":False},"limits":["ASTER history and current-hour open must exist for all 20 symbols; closed quoteVolume required","This is coverage only, no native signal or trade replay","Binance is separate counterfactual coverage and is not a substitute for the adopted ASTER source","Synthetic 10-day common tape has insufficient initial Q102 history, and synthetic quote volume requires separately labeled modeling; do not treat absent decisions as no signal"]}
    output.write_text(json.dumps(doc,sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("root","manifest","reference","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();run(a.root,a.manifest,a.reference,a.output)
