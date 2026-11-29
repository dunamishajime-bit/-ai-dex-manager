"""Independent T10 byte, cross-resolution and outlier checks; no data mutation."""
import argparse,gzip,hashlib,json,math
from pathlib import Path
from collections import defaultdict
if __package__:
    from .stable4_gpt03_market import aggregate,H,M,START,END,sha
else:
    from stable4_gpt03_market import aggregate,H,M,START,END,sha
def rows(path):
    with gzip.open(path,"rt",encoding="utf8") as f:
        for line in f:yield json.loads(line)
def compare(lower,higher):
    by={r[0]:r for r in higher}
    counts={"completeM5Hours":0,"matching":0,"missingNativeH1":0,"priceMismatch":0,"baseVolumeMismatch":0,"quoteOrTakerMismatch":0}
    examples=[];max_relative=0.0;severity={"atLeast1bps":0,"atLeast10bps":0,"atLeast100bps":0}
    for r in aggregate(lower,M,H):
        if not START<=r[0]<END:continue
        counts["completeM5Hours"]+=1
        h=by.get(r[0])
        if h is None:
            counts["missingNativeH1"]+=1;continue
        bad=[]
        for name,idx,tolerance in [("priceMismatch",(1,2,3,4),1e-10),("baseVolumeMismatch",(5,),1e-7),("quoteOrTakerMismatch",(7,9,10),1e-6)]:
            if any(r[i] is not None and h[i] is not None and not math.isclose(r[i],h[i],rel_tol=tolerance,abs_tol=1e-8) for i in idx):
                counts[name]+=1;bad.append(name)
        relative=max(abs(r[k]-h[k])/abs(h[k]) for k in (1,2,3,4))
        max_relative=max(max_relative,relative)
        for label,threshold in (("atLeast1bps",.0001),("atLeast10bps",.001),("atLeast100bps",.01)):
            severity[label]+=relative>=threshold
        if not bad:counts["matching"]+=1
        elif len(examples)<10:examples.append({"openTime":r[0],"fields":bad,"maxRelativePriceDiff":relative})
    return {**counts,"examples":examples,"maxRelativePriceDiff":max_relative,"priceDifferenceSeverity":severity}
def extremes(series,step):
    previous=None;large=[];n=0;bad=0
    for r in series:
        t,o,h,l,c,v=r[:6]
        if START<=t<END:
            swing=max(abs(math.log(h/o)),abs(math.log(l/o)),abs(math.log(c/o)))
            gap=abs(math.log(o/previous[4])) if previous is not None and t-previous[0]==step else 0
            if max(swing,gap)>=math.log(1.30):
                n+=1
                if len(large)<10:large.append({"time":t,"maxAbsLogMove":max(swing,gap)})
        if previous and t<=previous[0]:bad+=1
        previous=r
    return {"largeMoveFlags":n,"examples":large,"nonAscending":bad,"threshold":"absolute log move >= log(1.30); review flag, not fabricated or discarded"}
def run(root,manifest,output):
    d=json.loads(manifest.read_bytes());groups=d["groups"];by={}
    files=[];cross=[];moves=[]
    for g in groups:
        key=(g["venue"],g["symbol"],g["sourceInterval"])
        for x in g["outputs"]:
            p=root/x["path"]
            if not p.is_file() or p.is_symlink() or sha(p)!=x["sha256"]:raise ValueError("DATA_DIGEST_MISMATCH:"+x["path"])
            files.append(x["path"])
        p=root/g["outputs"][0]["path"];by[key]=p
        moves.append({"venue":key[0],"symbol":key[1],"interval":key[2],**extremes(rows(p),M if key[2]=="5m" else H)})
    for (v,s,tf),p in sorted(by.items()):
        if tf=="5m" and (v,s,"1h") in by:
            cross.append({"venue":v,"symbol":s,**compare(rows(p),rows(by[(v,s,"1h")]))})
    report={"schema":"gpt03-public-cross-timeframe-audit/v1","sourceClass":"PUBLIC_CANDLE_REVIEW_ONLY","orderAuthority":False,"verifiedFiles":len(files),"crossTimeframe":cross,"outlierReview":moves,"limits":["Native H1 and complete M5 aggregation are compared independently; discrepancies are not overwritten","Volume tolerances disclosed; large moves are review flags, not proof of bad data","Native market-data completeness does not imply executable quotes or fills"]}
    output.write_text(json.dumps(report,sort_keys=True,separators=(",",":"))+"\n",encoding="utf8",newline="\n")
    print("verified",len(files),"cross",len(cross),"price mismatches",sum(x["priceMismatch"] for x in cross),"volume mismatches",sum(x["baseVolumeMismatch"] for x in cross),"large move flags",sum(x["largeMoveFlags"] for x in moves),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("root","manifest","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();run(a.root,a.manifest,a.output)
