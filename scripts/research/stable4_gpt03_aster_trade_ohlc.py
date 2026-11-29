"""Audit ASTER public trade-only OHLC vs clock OHLC; no source mutation."""
import argparse,collections,gzip,hashlib,json,math
from pathlib import Path
M=300000;H=3600000;START=1759276800000;END=1790812800000
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:
        for l in f:yield json.loads(l)
def ohlc(rows):
    if not rows:raise ValueError("no trades")
    return [rows[0][1],max(x[2] for x in rows),min(x[3] for x in rows),rows[-1][4]]
def equal(a,b):
    return all(math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8) for x,y in zip(a,b))
def classify(m,h):
    t=h[0]
    if len(m)!=12 or t%H or any(x[0]!=t+i*M or x[6]!=x[0]+M-1 for i,x in enumerate(m)) or h[6]!=t+H-1:raise ValueError("incomplete closed hour")
    if equal(ohlc(m),h[1:5]):return "CLOCK_MATCH"
    active=[x for x in m if x[5]>0]
    if not active:return "NO_TRADE_UNRESOLVED"
    if equal(ohlc(active),h[1:5]):return "TRADE_ONLY_MATCH"
    return "UNRESOLVED"
def run(root,manifest,output):
    d=json.loads(manifest.read_bytes())
    index={(g["venue"],g["symbol"],g["sourceInterval"]):g["outputs"][0] for g in d["groups"]}
    totals=collections.Counter();result=[]
    for v,s,tf in sorted(index):
        if v!="ASTER" or tf!="5m" or (v,s,"1h") not in index:continue
        sources=[index[(v,s,x)] for x in ("5m","1h")]
        for x in sources:
            if sha(root/x["path"])!=x["sha256"]:raise ValueError("source SHA mismatch")
        hs={r[0]:r for r in rows(root/sources[1]["path"])}
        counts=collections.Counter();examples=[];b=[]
        for r in rows(root/sources[0]["path"]):
            if b and r[0]//H!=b[0][0]//H:b=[]
            b.append(r)
            if len(b)!=12:continue
            m=b;b=[];t=m[0][0]
            if not START<=t<END or t%H or any(x[0]!=t+i*M for i,x in enumerate(m)):continue
            if t not in hs:counts["MISSING_NATIVE_H1"]+=1;continue
            status=classify(m,hs[t]);counts[status]+=1
            if status.endswith("UNRESOLVED") and len(examples)<10:examples.append(t)
        totals.update(counts)
        result.append({"symbol":s,"counts":dict(counts),"sources":[{"path":x["path"],"sha256":x["sha256"]} for x in sources],"unresolvedExamples":examples})
        print(s,dict(counts),flush=True)
    doc={"schema":"gpt03-aster-zero-volume-ohlc-audit/v1","sourceClass":"PUBLIC_MARKET_ONLY","orderAuthority":False,"nativeParityCertified":False,"window":[START,END],"sourceManifestSha256":sha(manifest),"classification":dict(totals),"series":result,"rules":["Compare only complete closed M5 hours with native H1","CLOCK_MATCH is regular OHLC aggregation, TRADE_ONLY_MATCH excludes volume-zero children for OHLC only","Never discard volume-zero clocks or forward-fill a missing candle","Native H1 remains source for existing native signal; do not replace or alter adopted logic","Zero-volume M5 is not proof of executable quote, stop fill or tradability","This is empirical explanation for compared hours, not a formal exchange specification or general proof of higher-timeframe parity"]}
    output.write_text(json.dumps(doc,sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
    print("TOTAL",dict(totals),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("root","manifest","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();run(a.root,a.manifest,a.output)
