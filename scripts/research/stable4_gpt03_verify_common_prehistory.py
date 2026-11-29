"""Independently verify P91/Q102 extended synthetic inputs against frozen common arrays."""
import argparse,collections,gzip,json
from pathlib import Path
import numpy as np
from stable4_gpt03_gpt01_aligned_synthetic import START,END,T,M,H,D,REGIMES,sha
from stable4_gpt03_q102_readiness import ready_clocks
P91=("asterPengu","asterBtc","binancePengu","binanceBtc","binanceEth","asterM5")
FIELDS={"asterPengu":("PENGUUSDT","h",H),"asterBtc":("BTCUSDT","h",H),"binancePengu":("PENGUUSDT","bin",H),"binanceBtc":("BTCUSDT","bin",H),"binanceEth":("ETHUSDT","bin",H),"asterM5":("PENGUUSDT","m",M)}
def load(p):
    with gzip.open(p,"rt",encoding="utf8") as f:return json.load(f)
def clock(a,start,step):
    if not np.array_equal(a[:,0],np.arange(start,END,step)) or not np.array_equal(a[:,6],a[:,0]+step-1):raise ValueError("noncontinuous clock")
    if not np.isfinite(a).all() or np.any(a[:,1:5]<=0) or np.any(a[:,5]<0):raise ValueError("invalid rows")
def main():
    p=argparse.ArgumentParser()
    for n in ("common","addon","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();mp=a.common/"aligned-manifest.json";m=json.loads(mp.read_bytes());ap=a.addon/"prehistory-manifest.json";d=json.loads(ap.read_bytes())
    if d["commonManifestSha256"]!=sha(mp) or d["start"]!=START or d["end"]!=END or d["orderAuthority"] is not False:raise ValueError("manifest mismatch")
    index={(r["case"],r["symbol"]):r for r in m["results"]}
    count=0;results=[]
    for f in d["prefixRecords"]:
        if sha(a.addon/f["path"])!=f["sha256"]:raise ValueError("prefix digest")
        count+=1
    for c in d["cases"]:
        reg=c["regime"];cache={}
        def common(symbol):
            if symbol not in cache:
                e=index[(reg,symbol)];p=a.common/e["path"]
                if sha(p)!=e["sha256"]:raise ValueError("base digest")
                cache[symbol]=load(p)
            return cache[symbol]
        r=c["p91"];p=a.addon/r["path"]
        if sha(p)!=r["sha256"]:raise ValueError("P91 digest")
        count+=1;pd=load(p)
        if pd["funding"] or pd["scenario"]["commonManifestSha256"]!=sha(mp):raise ValueError("funding or manifest")
        for field,(symbol,k,step) in FIELDS.items():
            z=np.asarray(pd[field]);clock(z,START-56*D,step)
            common_idx=(T-(START-56*D))//step
            if not np.array_equal(z[common_idx:,1:6],np.asarray(common(symbol)[k])[:,:5]):raise ValueError("P91 common prices or volume changed")
            if z[common_idx-1,4]!=z[common_idx,1]:raise ValueError("P91 splice gap")
        qready=set(range(START,END,H));qcount=0
        for e in c["q102"]:
            p=a.addon/e["path"]
            if sha(p)!=e["sha256"]:raise ValueError("Q102 digest")
            count+=1
            with gzip.open(p,"rt",encoding="utf8") as f:rows=[json.loads(x) for x in f]
            z=np.asarray(rows);clock(z,START-225*D,H)
            common_idx=(T-(START-225*D))//H
            if not np.array_equal(z[common_idx:,1:6],np.asarray(common(e["symbol"])["h"])[:,:5]):raise ValueError("Q102 common prices or volume changed")
            if z[common_idx-1,4]!=z[common_idx,1] or not np.array_equal(z[:,7],z[:,4]*z[:,5]):raise ValueError("Q102 boundary or modeled quote")
            qready.intersection_update(ready_clocks(rows));qcount+=1
        if qcount!=20 or len(qready)!=8760:raise ValueError("Q102 incomplete synthetic coverage")
        results.append({"regime":reg,"p91ExactCommonSeries":6,"p91H1Rows":10104,"p91M5Rows":121248,"q102Symbols":qcount,"q102ReadyClocks":len(qready)})
        print(reg,"P91 6/6 common series exact; Q102 20/20, 8760 ready clocks",flush=True)
    if [r["regime"] for r in results]!=list(REGIMES):raise ValueError("missing regime")
    doc={"schema":"gpt03-common-prehistory-verification/v1","sourceClass":"SYNTHETIC_ONLY","orderAuthority":False,"commonManifestSha256":sha(mp),"addonManifestSha256":sha(ap),"verifiedFiles":count,"regimes":results,"limits":["Prehistory is a separately designed synthetic prefix. No evaluation-period OHLCV changed.","No native P91/Q102 signal, exits, shared wallet or economics certified. Quote volume modeled; shared venue OHLC as in original common tape."]}
    a.report.write_text(json.dumps(doc,sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
    print("verified files",count,flush=True)
if __name__=="__main__":main()
