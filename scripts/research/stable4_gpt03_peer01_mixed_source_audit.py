"""Independent audit of GPT01's ASTER-first Q102 inputs, not a trading replay.
Every combined row is checked against frozen exchange source bytes.
"""
import argparse,collections,csv,gzip,hashlib,io,json,math,subprocess,zipfile
from pathlib import Path
H=3600000;M=300000;START=1759276800000;END=1790812800000;LO=START-5400*H
PIN="4411545f223d1d0ae8851dae0bd7da517d309685"
BASE="docs/research/stable4-dd30-gpt01/q102/"
def sha(b):return hashlib.sha256(b).hexdigest()
def pinned(name):
    return subprocess.check_output(["git","show",PIN+":"+BASE+name])
def read(path,digest):
    b=path.read_bytes()
    if sha(b)!=digest:raise ValueError("hash mismatch "+str(path))
    return b
def valid(row,t,step):
    if row is None or len(row)!=11 or row[0]!=t or row[6]!=t+step-1:return False
    o,h,l,c,v,q=(row[i] for i in (1,2,3,4,5,7))
    return all(isinstance(x,(int,float)) and math.isfinite(x) for x in (o,h,l,c,v,q)) and 0<l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0
def load(path,digest):
    rows=[json.loads(l) for l in gzip.decompress(read(path,digest)).splitlines()]
    out={r[0]:r for r in rows}
    if len(out)!=len(rows):raise ValueError("duplicate source timestamp")
    return out
def choose(a,b,t,step):
    if valid(a,t,step):return a,"ASTER"
    if valid(b,t,step):return b,"BINANCE"
    raise ValueError("missing both sources")
def february(path,digest):
    raw=read(path,digest)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names=z.namelist()
        if names!=[path.stem+".csv"]:raise ValueError("unexpected archive entry")
        data={}
        for r in csv.reader(io.TextIOWrapper(z.open(names[0]),encoding="utf-8-sig")):
            if r[0]=="open_time":continue
            x=[int(r[0]),*[float(v) for v in r[1:6]],int(r[6]),float(r[7]),int(r[8]),float(r[9]),float(r[10])]
            if x[0] in data or not valid(x,x[0],H):raise ValueError("invalid February source")
            data[x[0]]=x
        return data
def audit_series(row,a,b,mix,lo,step):
    counts=collections.Counter();clocks=[];switches=[];prev=None;source_by_hour=collections.defaultdict(set)
    if len(mix)!=(END-lo)//step:raise ValueError("series length")
    for t in range(lo,END,step):
        x,v=choose(a.get(t),b.get(t),t,step)
        actual=mix.get(t)
        if actual!=x+[v]:raise ValueError("mixed row mismatch "+row["symbol"]+" "+str(t))
        period="annual" if t>=START else "warmup"
        counts[period+"_"+v]+=1
        if x[5]==0:counts[period+"_"+v+"_zero_volume"]+=1
        if v=="BINANCE":clocks.append(t)
        if t>=START:source_by_hour[t//H*H].add(v)
        if prev and prev[1]!=v:
            jump=(x[1]/prev[0][4]-1)*10000
            switches.append({"ts":t,"from":prev[1],"to":v,"crossBarReturnBps":jump})
        prev=(x,v)
    if dict(counts)!=row["counts"]:raise ValueError("peer counts mismatch")
    if len(switches)!=len(row["sourceSwitches"]):raise ValueError("switch count")
    for x,y in zip(switches,row["sourceSwitches"]):
        if (x["ts"],x["from"],x["to"])!=(y["ts"],y["from"],y["to"]) or not math.isclose(x["crossBarReturnBps"],y["observedCrossBarReturnBps"],abs_tol=1e-8):raise ValueError("switch mismatch")
    return counts,clocks,switches,source_by_hour
def main():
    p=argparse.ArgumentParser()
    for n in ("root","peer","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();market=a.root/"public-v4"
    rb=pinned("T05-aster-first-binance-gap-data.json");r=json.loads(rb)
    ib=pinned("T05-binance-separated-data-intake.json");i=json.loads(ib)
    if sha(ib)!=r["sourceIntakeSha256"]:raise ValueError("intake pin")
    mb=read(market/"data-manifest.json",r["marketManifestSha256"])
    idx={(g["venue"],g["symbol"],o["interval"]):o for g in json.loads(mb)["groups"] for o in g["outputs"]}
    prepared=a.peer/"gpt01-binance-q102-inputs";mixed=a.peer/"gpt01-aster-first-q102-inputs"
    feb=a.root/"binance-q102-feb-reference-v1"
    counts=collections.Counter();series=[];fallback_by_clock=collections.Counter();mismatch_hours=0;seams=[];verified_feb=0
    for x in i["rows"]:
        sym=x["symbol"];by={}
        for interval,step,lo in (("1h",H,LO),("5m",M,START)):
            rr=next(y for y in r["rows"] if y["symbol"]==sym and y["interval"]==interval)
            ma=idx["ASTER",sym,interval];mbi=idx["BINANCE",sym,interval]
            av=load(market/ma["path"],ma["sha256"])
            bv=load(market/mbi["path"],mbi["sha256"])
            if ma["sha256"]!=rr["asterInputSha256"]:raise ValueError("ASTER pin mismatch")
            if interval=="1h":
                pv=load(prepared/x["binancePreparedFile"],x["binancePreparedSha256"])
                if x["binancePreparedSha256"]!=rr["binanceInputSha256"] or x["binanceBaseH1Sha256"]!=mbi["sha256"]:raise ValueError("Binance pin mismatch")
                if x["febAddedBars"]:
                    fv=february(feb/(sym+"-1h-2025-02.zip"),x["febPublisherSha256"])
                else:fv={}
                n=0
                for t in range(LO,END,H):
                    expected=bv.get(t)
                    if expected is None:expected=fv[t];n+=1
                    if pv.get(t)!=expected:raise ValueError("prepared Binance row mismatch "+sym+" "+str(t))
                if n!=x["febAddedBars"] or len(pv)!=(END-LO)//H:raise ValueError("warmup count")
                verified_feb+=n;bv=pv
            elif rr["binanceInputSha256"]!=mbi["sha256"]:raise ValueError("M5 source pin")
            mv=load(mixed/rr["outputFile"],rr["outputSha256"])
            c,f,s,by[interval]=audit_series(rr,av,bv,mv,lo,step)
            for k,v in c.items():counts[(interval,k)]+=v
            if interval=="1h":
                for t in f:fallback_by_clock[t]+=1
            seams.extend(dict(x,symbol=sym,interval=interval) for x in s)
            series.append({"symbol":sym,"interval":interval,"rows":len(mv),"sha256":rr["outputSha256"],"counts":dict(c),"switchCount":len(s)})
            del av,bv,mv
            print("VERIFIED",sym,interval,dict(c),flush=True)
        mismatch_hours+=sum(by["1h"][t]!=by["5m"][t] for t in range(START,END,H))
    if len(series)!=40:raise ValueError("series count")
    annual={k:{v:counts[k,"annual_"+v] for v in ("ASTER","BINANCE","MISSING")} for k in ("1h","5m")}
    warm={v:counts["1h","warmup_"+v] for v in ("ASTER","BINANCE","MISSING")}
    if annual!=r["annualCounts"] or warm!=r["warmupH1Counts"]:raise ValueError("aggregate mismatch")
    # For each decision, quantify the provenance of the 5400 completed H1 bars.
    rolling=sum(fallback_by_clock[t] for t in range(LO,START,H));history=[]
    for t in range(START,END,H):
        history.append(rolling)
        rolling+=fallback_by_clock[t]-fallback_by_clock[t-5400*H]
    o={"schema":"gpt03-independent-peer01-mixed-source-audit/v1","peerCommit":PIN,"peerReceiptSha256":sha(rb),"sourceIntakeSha256":sha(ib),"periodUtc":[START,END],"seriesVerified":len(series),"rowsVerified":sum(x["rows"] for x in series),"februaryPublisherRowsVerified":verified_feb,"annualCounts":annual,"warmupH1Counts":warm,"mixedH1M5SourceMismatchSymbolHours":mismatch_hours,"sourceSwitches":seams,"sourceSwitchesOver100Bps":sum(abs(x["crossBarReturnBps"])>=100 for x in seams),"sourceSwitchesOver500Bps":sum(abs(x["crossBarReturnBps"])>=500 for x in seams),"trainingClocksWithAnyBinanceRow":sum(n>0 for n in history),"trainingClocksPureAster":sum(n==0 for n in history),"trainingWindowBinanceRowsMin":min(history),"trainingWindowBinanceRowsMax":max(history),"series":series,"orderAuthority":False,"actualVenueFillCertified":False,"limits":["All merged OHLCV rows validated from exact source archives, not signal or fill certification. Mixed H1/M5 source mismatch is a provenance flag, not a defect by itself. Price jumps across source switches contain venue basis and actual market movement; not pure returns attributable to either.","Preserve valid ASTER zero-volume rows. Binance fallback M5 is not ASTER order execution. No rescale, forward fill, optimization, or new strategy."] }
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(o,f,sort_keys=True,indent=2);f.write("\n")
    print("VERIFIED_TOTAL",json.dumps({k:v for k,v in o.items() if k not in ("series","sourceSwitches","limits")}),flush=True)
if __name__=="__main__":main()
