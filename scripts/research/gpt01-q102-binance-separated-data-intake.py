"""Read-only public-data intake for a separate Binance historical comparison.
Preserve the original ASTER research tape and never splice venue prices.
No order authority or actual execution claims."""
import csv,gzip,hashlib,io,json,math,subprocess,zipfile
from pathlib import Path
import sys
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
PEER="6ac9a9fd31ece6c3aa79ccac62adc8a921699d15"
START=1759276800000;END=1790812800000;H=3600000;M=300000;N=5400
P=Path("docs/research/stable4-dd30-gpt01")
def sha(b):return hashlib.sha256(b).hexdigest()
def git(rev,p):return subprocess.check_output(["git","show",rev+":"+p])
def valid(r,width):
    t,o,h,l,c,v,ct,q=r[:8]
    return t%width==0 and ct==t+width-1 and all(math.isfinite(x) for x in (o,h,l,c,v,q)) and 0<l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0
def load(p,digest,width,lo,hi):
    raw=p.read_bytes();assert sha(raw)==digest,p
    result={}
    for line in gzip.decompress(raw).splitlines():
        r=json.loads(line);t=r[0]
        if not lo<=t<hi:continue
        assert t not in result, (p,t)
        if valid(r,width):result[t]=r
    return result
def main(root,out):
    market=root/"public-v4";refdir=root/"binance-q102-feb-reference-v1"
    peerraw=git(PEER,"docs/research/gpt03-data-infrastructure/binance-q102-feb-reference.json")
    ref=json.loads(peerraw);assert ref["allUniverseReadyClocks"]==8760 and not ref["nativeAster"]
    raw=(market/"data-manifest.json").read_bytes();assert sha(raw)==ref["marketManifestSha256"]
    manifest=json.loads(raw)
    idx={(g["venue"],g["symbol"],o["interval"]):o for g in manifest["groups"] for o in g["outputs"]}
    ledger=json.loads((P/"q102/T05-d126-reconciled-screen.json").read_bytes())
    assert [x["symbol"] for x in ref["symbols"]]==ledger["symbols"]
    out.mkdir(parents=True,exist_ok=True)
    results=[];lo=START-N*H
    for x in ref["symbols"]:
        s=x["symbol"];o=idx[("BINANCE",s,"1h")];assert o["sha256"]==x["sourceH1Sha256"]
        rows=load(market/o["path"],o["sha256"],H,lo,END)
        additions=0;archive=x["archive"]
        if archive:
            p=refdir/archive["name"];b=p.read_bytes();assert sha(b)==archive["publisherSha256"] and len(b)==archive["bytes"]
            with zipfile.ZipFile(io.BytesIO(b)) as z:
                assert z.namelist()==[p.stem+".csv"]
                for a in csv.reader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))):
                    if a[0]=="open_time":continue
                    r=[int(a[0]),*map(float,a[1:6]),int(a[6]),float(a[7]),int(a[8]),float(a[9]),float(a[10])]
                    t=r[0]
                    if not lo<=t<END:continue
                    assert valid(r,H)
                    if t in rows:assert rows[t][:8]==r[:8]
                    else:rows[t]=r;additions+=1
        assert additions==x["additionalWarmupRows"]
        assert set(rows)==set(range(lo,END,H)),s
        # Input retains actual Binance quote volume and all closed H1 values.
        data=gzip.compress(("".join(json.dumps(rows[t],separators=(",",":"),allow_nan=False)+"\n" for t in sorted(rows))).encode(),mtime=0)
        p=out/(s+"-1h.jsonl.gz");p.write_bytes(data)
        a=idx.get(("ASTER",s,"5m"));aRows=load(market/a["path"],a["sha256"],M,START,END) if a else {}
        # Counts are source coverage, NOT signals or actual fills.
        first=sum(t in aRows and aRows[t][5]>0 and t+M in aRows for t in range(START,END,H))
        m5Missing=365*24*12-len(aRows)
        results.append({"symbol":s,"binanceBaseH1Sha256":o["sha256"],"febPublisherSha256":archive["publisherSha256"] if archive else None,"febAddedBars":additions,"binancePreparedFile":p.name,"binancePreparedSha256":sha(data),"binanceH1Rows":len(rows),"binanceReadyClocks":8760,"asterM5Sha256":a["sha256"] if a else None,"asterValidM5Bars":len(aRows),"asterMissingOrInvalidM5Bars":m5Missing,"asterPositiveFirstAndFollowingOpenClocks":first})
        print(s,"BINANCE_READY",8760,"ASTER_M5_ENTRY_DATA",first,flush=True)
    report={"schema":"gpt01-binance-q102-separated-data-intake/v1","baseCommit":BASE,"peerCommit":PEER,"peerReferenceSha256":sha(peerraw),"marketManifestSha256":sha(raw),"periodUtc":[START,END],"warmupStartUtc":lo,"historyHours":N,"symbolCount":len(results),"binanceReadyClocks":8760,"binanceBlockedClocks":0,"symbolHourRows":sum(x["binanceH1Rows"] for x in results),"febAddedBars":sum(x["febAddedBars"] for x in results),"rows":results,"sourcePolicy":{"comparisonH1":"BINANCE_ONLY_CONTIGUOUS","asterExecutionPrices":"ASTER_ONLY_IF_AVAILABLE","missingAsterExecution":"BLOCK_MODEL_ENTRY_OR_MARK_UNKNOWN","mixedVenueH1":False,"binancePriceProxySeparateOnly":True},"nativeAsterBt":False,"signalEvaluationComplete":False,"venueFillCertified":False,"orderAuthority":False,"limitations":["This is public data intake, not a backtest result. Source coverage is not entry validity. ASTER M5 data may be missing even with complete Binance H1.","Use closed H1 history through decision minus one hour. Native ASTER baseline stays unchanged. Binance-only continuous H1 comparison avoids discontinuities in volume and price from splicing venues.","No claim of ASTER trading before listing or actual execution; if ASTER marks are missing do not silently substitute Binance."] }
    (P/"q102/T05-binance-separated-data-intake.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("BINANCE_DATA_INTAKE_COMPLETE",report["symbolCount"],report["symbolHourRows"],report["febAddedBars"])
if __name__=="__main__":main(Path(sys.argv[1]),Path(sys.argv[2]))
