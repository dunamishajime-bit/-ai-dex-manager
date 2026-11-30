"""ASTER-first public OHLCV data preparation, authorized historical fallback.
No order logic, no execution, no synthetic trades. Each bar retains venue provenance.
Never overwrite either original exchange data set.
"""
import collections,gzip,hashlib,json,math,statistics,sys
from pathlib import Path
P=Path("docs/research/stable4-dd30-gpt01")
START=1759276800000;END=1790812800000;H=3600000;M=300000;LO=START-5400*H
def sha(b):return hashlib.sha256(b).hexdigest()
def load(p,digest,step,lo,hi):
    b=p.read_bytes();assert sha(b)==digest,p
    rows={};invalid=0
    for line in gzip.decompress(b).splitlines():
        r=json.loads(line);t=r[0]
        if not lo<=t<hi:continue
        assert t not in rows,(p,t)
        o,h,l,c,v,ct,q=r[1:8]
        if t%step or ct!=t+step-1 or any(x is None or not math.isfinite(x) for x in (o,h,l,c,v,q)) or not (0<l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0):
            rows[t]=None;invalid+=1
        else:rows[t]=r
    return rows,invalid
def main(root,binroot,out):
    intakeRaw=(P/"q102/T05-binance-separated-data-intake.json").read_bytes()
    intake=json.loads(intakeRaw);assert intake["binanceReadyClocks"]==8760
    market=root/"public-v4";manifestRaw=(market/"data-manifest.json").read_bytes()
    assert sha(manifestRaw)==intake["marketManifestSha256"]
    idx={(g["venue"],g["symbol"],o["interval"]):o for g in json.loads(manifestRaw)["groups"] for o in g["outputs"]}
    out.mkdir(parents=True,exist_ok=True)
    results=[];annualFallbackClocks=set();warmupFallbackClocks=set()
    for x in intake["rows"]:
        sym=x["symbol"]
        for interval,step,lo in [("1h",H,LO),("5m",M,START)]:
            am=idx["ASTER",sym,interval];bm=idx["BINANCE",sym,interval]
            ap=market/am["path"]
            bp=binroot/x["binancePreparedFile"] if step==H else market/bm["path"]
            bh=x["binancePreparedSha256"] if step==H else bm["sha256"]
            a,invalidA=load(ap,am["sha256"],step,lo,END);b,invalidB=load(bp,bh,step,lo,END)
            counts=collections.Counter();ranges=[];switches=[];previous=None;missing=[];overlap=[]
            p=out/(sym+"-"+interval+".jsonl.gz")
            # No derived prices; the source venue is appended to the original 11-field row.
            with p.open("wb") as f:
                with gzip.GzipFile(fileobj=f,mode="wb",mtime=0,filename="") as z:
                    for t in range(lo,END,step):
                        ar=a.get(t);br=b.get(t);row,venue=(ar,"ASTER") if ar is not None else (br,"BINANCE")
                        period="annual" if t>=START else "warmup"
                        if ar is not None and br is not None:overlap.append(abs(ar[4]/br[4]-1)*10000)
                        if row is None:
                            missing.append(t);counts[period+"_MISSING"]+=1;previous=None;continue
                        assert len(row)==11 and row[0]==t and row[6]<t+step
                        counts[period+"_"+venue]+=1
                        if row[5]==0:counts[period+"_"+venue+"_zero_volume"]+=1
                        if venue=="BINANCE":
                            if step==H:
                                (annualFallbackClocks if t>=START else warmupFallbackClocks).add(t)
                            if ranges and ranges[-1][1]==t:ranges[-1][1]=t+step
                            else:ranges.append([t,t+step])
                        if previous and previous[1]!=venue:
                            prior,priorVenue=previous
                            switches.append({"ts":t,"from":priorVenue,"to":venue,"observedCrossBarReturnBps":(row[1]/prior[4]-1)*10000,"sameTimestampCloseBasisBps":(ar[4]/br[4]-1)*10000 if ar and br else None})
                        z.write((json.dumps(row+[venue],separators=(",",":"),allow_nan=False)+"\n").encode())
                        previous=(row,venue)
            expected=(END-lo)//step
            assert sum(v for k,v in counts.items() if not k.endswith("zero_volume"))==expected
            assert not missing,(sym,interval,missing[:3])
            result={"symbol":sym,"interval":interval,"periodUtc":[lo,END],"expectedBars":expected,"counts":dict(counts),"invalidAsterBars":invalidA,"invalidBinanceBars":invalidB,"asterInputSha256":am["sha256"],"binanceInputSha256":bh,"outputFile":p.name,"outputSha256":sha(p.read_bytes()),"binanceFallbackRangesUtc":ranges,"sourceSwitches":switches,"overlapBars":len(overlap),"overlapAbsoluteCloseBasisMedianBps":statistics.median(overlap) if overlap else None,"overlapAbsoluteCloseBasisMaxBps":max(overlap) if overlap else None}
            results.append(result);print(sym,interval,dict(counts),flush=True)
    annual={i:{v:sum(r["counts"].get("annual_"+v,0) for r in results if r["interval"]==i) for v in ("ASTER","BINANCE","MISSING")} for i in ("1h","5m")}
    warmup={v:sum(r["counts"].get("warmup_"+v,0) for r in results if r["interval"]=="1h") for v in ("ASTER","BINANCE","MISSING")}
    assert sum(annual["1h"].values())==20*8760 and sum(annual["5m"].values())==20*105120 and sum(warmup.values())==20*5400
    report={"schema":"gpt01-aster-first-binance-gap-data/v1","periodUtc":[START,END],"warmupStartUtc":LO,"policy":"ASTER_VALID_FIRST_BINANCE_ONLY_MISSING_OR_INVALID","sourceIntakeSha256":sha(intakeRaw),"marketManifestSha256":sha(manifestRaw),"symbolCount":20,"seriesCount":40,"annualCounts":annual,"warmupH1Counts":warmup,"annualClocksWithAnyH1Fallback":len(annualFallbackClocks),"warmupClocksWithAnyH1Fallback":len(warmupFallbackClocks),"allUniverseHistoryReadyClocks":8760,"missingClocks":0,"rows":results,"outputSchema":["openTime","open","high","low","close","baseVolume","closeTime","quoteVolume","tradeCount","takerBuyBaseVolume","takerBuyQuoteVolume","sourceVenue"],"nativeAsterBt":False,"modelBtExecuted":False,"orderAuthority":False,"venueFillCertified":False,"limits":["Valid zero-volume ASTER bars retained; no Binance replacement for illiquidity. Binance fills missing or invalid price observations only.","Exchange transitions may create price and volume discontinuities; basis diagnostics are not a correction or a claim of execution. Mixed-source backtest must be labeled as such.","Binance M5 is a reference price for unavailable ASTER observations, not ASTER fills. No cross-venue funding substitution, no changes to adopted logic."]}
    (P/"q102/T05-aster-first-binance-gap-data.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("ASTER_FIRST_DATA_COMPLETE",annual,warmup,flush=True)
if __name__=="__main__":main(*map(Path,sys.argv[1:]))
