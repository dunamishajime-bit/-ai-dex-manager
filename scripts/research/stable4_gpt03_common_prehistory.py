"""Independent synthetic prehistory extension of immutable common annual tape.
Evaluation paths never regenerated or changed. No live/venue/account IO.
"""
import argparse,ast,gzip,hashlib,json,math
from pathlib import Path
import numpy as np
if __package__:
    from .stable4_gpt03_gpt01_aligned_synthetic import PIN,AST_PIN,REGIMES,SEED,START,END,T,M,H,D,sha
else:
    from stable4_gpt03_gpt01_aligned_synthetic import PIN,AST_PIN,REGIMES,SEED,START,END,T,M,H,D,sha
PRE_SEED=202611272404
PRE_DAYS=215
PRE_START=START-225*D
PRE_N=PRE_DAYS*288
def prefix_market(src,symbols):
    raw=src.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError("frozen generator mismatch")
    nodes=[n for n in ast.parse(raw.decode("utf-8-sig")).body if isinstance(n,ast.FunctionDef) and n.name=="market"]
    if len(nodes)!=1 or hashlib.sha256(ast.dump(nodes[0],include_attributes=False).encode()).hexdigest()!=AST_PIN:raise ValueError("market AST mismatch")
    env={"np":np,"math":math,"N":PRE_N,"SYMS":symbols}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),"<sha-pinned prehistory market>","exec"),env)
    return env["market"]("RANGE",PRE_SEED)
def bridge(h,m,b,anchor):
    h=h.copy();m=m.copy();b=b.copy()
    if not np.isfinite(anchor) or anchor<=0 or m[-1,3]<=0:raise ValueError("invalid anchor")
    scale=anchor/m[-1,3]
    for a in (h,m,b):a[:,:4]*=scale
    # Floating-point endpoint set to exact known starting price only.
    m[-1,3]=anchor;h[-1,3]=anchor;b[-1,3]=anchor
    for a in (m,h,b):
        a[-1,1]=max(a[-1,1],a[-1,3]);a[-1,2]=min(a[-1,2],a[-1,3])
    return h,m,b
def timed(a,start,step,quote=False):
    t=np.arange(start,start+len(a)*step,step,dtype=np.int64)
    r=np.c_[t,a[:,:5],t+step-1]
    if quote:r=np.c_[r,a[:,3]*a[:,4]]
    return r
def stitch(p,c,start,step,nwarm):
    # p/c: no clock column; exact original evaluation array is preserved.
    n=nwarm-(START-T)//step
    if n<0 or n>len(p):raise ValueError("insufficient requested prefix")
    data=np.concatenate((p[-n:] if n else p[:0],c))
    if n and data[n-1,3]!=data[n,0]:raise ValueError("discontinuous boundary")
    if not np.array_equal(data[n:],c):raise ValueError("common path changed")
    return timed(data,start,step)
def write_gz(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("xb") as f:
        with gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0,compresslevel=3) as z:
            z.write(json.dumps(data,separators=(",",":"),allow_nan=False).encode())
    return sha(p)
def main():
    p=argparse.ArgumentParser()
    for n in ("source","common","q102-reference","output","manifest"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    raw=a.common/"aligned-manifest.json";m=json.loads(raw.read_bytes());common_sha=sha(raw)
    if m["schema"]!="gpt03-gpt01-gpt02-aligned-annual-synthetic/v2" or m["start"]!=START or m["end"]!=END or m["dataStart"]!=T or m["seed"]!=SEED:raise ValueError("wrong common manifest")
    syms=[s.removesuffix("USDT") for s in m["symbols"]]
    qsyms=json.loads(a.q102_reference.read_bytes())["symbols"]
    needed=set(s.removesuffix("USDT") for s in qsyms)|{"BTC","ETH","PENGU"}
    if not needed<=set(syms):raise ValueError("missing required symbol")
    a.output.mkdir(parents=True,exist_ok=False)
    hs,ms,af,bf=prefix_market(a.source,syms)
    pref={}
    prefix_records=[]
    for s in sorted(needed):
        h=np.c_[hs[s],af[s][:,1]];b=np.c_[hs[s][:,:4],bf[s]]
        # The source generator starts all scenarios at deterministic 100+5*j.
        anchor=float(100+5*syms.index(s))
        pref[s]=bridge(h,ms[s],b,anchor)
        for name,arr in zip(("ASTER-H1","ASTER-M5","BINANCE-H1"),pref[s]):
            p=a.output/"prehistory"/(s+"-"+name+".npy")
            p.parent.mkdir(exist_ok=True)
            with p.open("xb") as f:np.save(f,np.asarray(arr,dtype="<f8"),allow_pickle=False)
            prefix_records.append({"symbol":s+"USDT","type":name,"path":p.relative_to(a.output).as_posix(),"sha256":sha(p),"rows":len(arr)})
    by={(r["case"],r["symbol"]):r for r in m["results"]}
    cases=[]
    for reg in REGIMES:
        orig={}
        for s in needed:
            e=by[(reg,s+"USDT")];p=a.common/e["path"]
            if sha(p)!=e["sha256"]:raise ValueError("source common data mismatch")
            with gzip.open(p,"rt") as f:d=json.load(f)
            if d["startH"]!=T or d["startM"]!=T:raise ValueError("clock mismatch")
            h,mm,b=(np.asarray(d[k]) for k in ("h","m","bin"))
            anchor=float(100+5*syms.index(s))
            if h[0,0]!=anchor or mm[0,0]!=anchor or b[0,0]!=anchor:raise ValueError("anchor mismatch")
            orig[s]=(h,mm,b,e["sha256"])
        p91={}
        for name,s,k,step in (("asterPengu","PENGU",0,H),("asterBtc","BTC",0,H),("binancePengu","PENGU",2,H),("binanceBtc","BTC",2,H),("binanceEth","ETH",2,H),("asterM5","PENGU",1,M)):
            arr=stitch(pref[s][k],orig[s][k],START-56*D,step,56*D//step)
            if len(arr)!=(END-(START-56*D))//step:raise ValueError("P91 shape")
            p91[name]=arr.tolist()
        p91["funding"]=[];p91["marketMode"]="SYNTHETIC"
        p91["inputPins"]={"commonManifestSha256":common_sha,"generatorSha256":PIN,"prehistorySeed":PRE_SEED,**{s:orig[s][3] for s in ("BTC","ETH","PENGU")}}
        p91["scenario"]={"regime":reg,"seed":SEED,"warmupDays":56,"studyDays":365,"funding":"ABSENT_BY_SYNTHETIC_DESIGN","prehistorySeed":PRE_SEED,"commonManifestSha256":common_sha,"commonPricePolicy":"SHARED_OHLC_DISTINCT_H1_VOLUME"}
        path=a.output/"p91"/(reg+".json.gz")
        pd=write_gz(path,p91)
        qrec=[]
        for symbol in qsyms:
            s=symbol.removesuffix("USDT")
            h=stitch(pref[s][0],orig[s][0],PRE_START,H,225*24)
            h=np.c_[h,h[:,4]*h[:,5]]
            if len(h)!=14160 or int(h[0,0])!=PRE_START or int(h[-1,6])!=END-1:raise ValueError("Q102 clock")
            pathq=a.output/"q102"/reg/(symbol+".jsonl.gz")
            pathq.parent.mkdir(parents=True,exist_ok=True)
            with pathq.open("xb") as f:
                with gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0,compresslevel=3) as z:
                    for row in h:z.write((json.dumps(row.tolist(),separators=(",",":"),allow_nan=False)+"\n").encode())
            qrec.append({"symbol":symbol,"path":pathq.relative_to(a.output).as_posix(),"sha256":sha(pathq),"rows":len(h),"commonSha256":orig[s][3]})
        cases.append({"regime":reg,"p91":{"path":path.relative_to(a.output).as_posix(),"sha256":pd,"h1Rows":10104,"m5Rows":121248},"q102":qrec})
        print(reg,"P91 56-day warmup, Q102 20 x 225-day warmup",flush=True)
    d={"schema":"gpt03-common-synthetic-prehistory-addon/v1","sourceClass":"SYNTHETIC_ONLY","orderAuthority":False,"commonManifestSha256":common_sha,"generatorSha256":PIN,"seed":SEED,"prefixSeed":PRE_SEED,"prefixRegime":"RANGE","prefixStart":PRE_START,"prefixEnd":T,"start":START,"end":END,"fundingPolicy":"SYNTHETIC_NO_FUNDING_BY_DESIGN","prefixRecords":prefix_records,"cases":cases,"q102Fields":["openTime","open","high","low","close","baseVolume","closeTime","modeledQuoteVolumeCloseTimesBase"],"limits":["New fixed independent synthetic prehistory design, not original GPT01/P91/Q102 results. Price rescaled to predetermined initial anchor before evaluation; no evaluated returns used. Prehistory is not real exchange data.","Common annual numeric arrays unchanged; use P91 and Q102 replay before integrating results, not prior standalone summaries.","Shared ASTER/Binance OHLC in original common market is not independent price corroboration. No synthetic funding.","Q102 quoteVolume modeled from close times base volume, not real taker/quote data. Coverage does not imply exact native selector replay.","No order authority, no historic fill or MTM certification."]}
    body=(json.dumps(d,sort_keys=True,indent=2)+"\n").encode()
    (a.output/"prehistory-manifest.json").write_bytes(body);a.manifest.write_bytes(body)
if __name__=="__main__":main()
