"""Annual joint Yahoo reference proxy, explicit offline-only diagnostic."""
import json,gzip,pathlib,sys,types,math,inspect
import numpy as np
import stable4_t15_seven_basis_stress as seven
import stable4_t15_shared_partial_wallet as base
from stable4_t16_annual_handoff_audit import git,sha,START,END,H,M
ROOT=pathlib.Path(__file__).resolve().parents[2];D=ROOT/"docs/research"
REF="ae10cbd3";P="docs/research/gpt03-data-infrastructure/"
def inputs():
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03"
    # Load verified committed manifests into private temporary directory, not source checkout.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        docs=pathlib.Path(td)
        for f in ("funding-reference-manifest.json","data-manifest-final.json"):
            (docs/f).write_bytes(git("show",REF+":"+P+f))
        raw=git("show",REF+":scripts/research/stable4_gpt03_v52_yahoo_annual_proxy.py")
        mod=types.ModuleType("gpt04_pinned_yahoo_proxy");mod.__file__=str(ROOT/"scripts/research/stable4_gpt03_v52_yahoo_annual_proxy.py");sys.modules[mod.__name__]=mod
        exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
        y,ya,ysha,capsha=mod.load_reference(shared,docs)
        a,r,vol,ages,mp,msha,active=mod.load_inputs(shared,docs,y)
        p,adapted=mod.materialize_peer([{"start_ms":x[0],"close":x[4]} for x in y["AMZN"]])
    receipt=json.loads(git("show",REF+":"+P+"v52-yahoo-annual-proxy-audit.json"))
    assert active==receipt["sessionM5Clocks"]==19506 and mp==receipt["asterInputPins"] and ysha==receipt["referenceManifestSha256"] and msha==receipt["asterManifestSha256"] and capsha==receipt["gapCaptureSha256"]
    p.synthetic_yahoo=lambda _: [{"start_ms":x[0],"close":x[4]} for x in y["AMZN"]]
    overlay={s:(np.zeros(len(a[s])),np.full(len(a[s]),4.),np.full(len(a[s]),200000.)) for s in p.SYMS}
    return shared,p,a,r,vol,ages,overlay,dict(sourceSha256=sha(raw),adaptedPeerSha256=adapted,referenceManifestSha256=ysha,asterManifestSha256=msha,gapCaptureSha256=capsha,asterInputPins=mp,referenceAudit=ya)
def stock_type():
    s=inspect.getsource(seven.Stock)
    def patch(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    patch("class Stock:","class Stock:")
    patch('elif not c:reason="NATIVE_REJECTED"','elif not c:reason="NATIVE_REJECTED"\n        elif self.priorVolume and not self.priorVolume(c["symbol"],t):reason="DIAGNOSTIC_PRIOR_M5_ZERO_VOLUME"')
    patch('"SYNTHETIC_ONLY"','"MODELED_ASTER_PREVIOUS_M5_CLOSE"')
    patch('"SYNTHETIC_STOCK_REFERENCE"','"YAHOO_H1_CAUSAL_PROXY"')
    ns=dict(vars(seven));exec(compile(s,"<annual_yahoo_stock>","exec"),ns);return ns["Stock"]
def source():
    s=seven.source()
    def patch(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    patch("market_start=start-10*24*H","market_start=start-M")
    patch('def mark(p,t):return stock.mark(p) if p["runner"]=="V52" else p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])','''def mark(p,t):
        price=stock.mark(p) if p["runner"]=="V52" else p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])
        assert math.isfinite(price) and price>0,("MISSING_HELD_MARK",p["id"],t)
        return price''')
    patch('profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]','profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]+p["funded"]')
    patch('"exitFee":p["partialFees"],"funding":0.','"exitFee":p["partialFees"],"funding":p["funded"]')
    patch('sum(p["entryFee"]-p.get("partialPnl",0)+p.get("partialFees",0) for p in active.values())','sum(p["entryFee"]-p.get("partialPnl",0)+p.get("partialFees",0)-p["funded"] for p in active.values())')
    return s
def main(out):
    out.mkdir(exist_ok=False)
    shared,p,a,r,vol,ages,overlay,pins=inputs()
    f=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz";raw=f.read_bytes()
    old=json.loads((D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json").read_bytes());assert sha(raw)==old["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(raw));bars={}
    for sym in sorted({c["symbol"] for c in tape["candidates"] if c["entryFilter"] is None}):
        rel=f"public-v4/ASTER/{sym}/5m.jsonl.gz";b=(shared/rel).read_bytes();assert sha(b)==old["marketPins"][rel]
        arr=np.full(((END-START)//M+1,6),np.nan)
        for z in map(json.loads,gzip.decompress(b).splitlines()):
            t=int(z[0])
            if START-M<=t<END:arr[(t-(START-M))//M]=z[:6]
        bars[sym]=arr
    ns=dict(vars(base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(source(),"<annual_yahoo_joint>","exec"),ns)
    Stock=stock_type()
    report=dict(schema="stable4-t14-annual-yahoo-joint/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,actualVenueFillCertified=False,period=[START,END],cryptoTapeSha256=sha(raw),cryptoSummarySha256=sha((D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json").read_bytes()),stockPins=pins,results=[],limitations=["Seven-sleeve annual partial diagnostic: Q102 source gaps, IDLE unresolved, HYPE sizing assumed; V52 Yahoo H1 causal reference and ASTER prior M5, modeled spread4bps/depth200000, not historical L2.","Dynamic stock decision at joint equity, existing seven-sleeve stress allocator, no preemption or pending. Stock funding not modeled, crypto public funding included. Daily 3.5% V52 latch; diagnostic crypto daily7.5 hold; runner-only DD30. Prior-volume variant separate, not adopted."])
    for variant in ("PROXY","PRIOR_VOLUME"):
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                methods,risk,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,risk,yahoo)
                stock.priorVolume=(lambda sym,t: (t-START)//M>0 and vol[sym][(t-START)//M-1]>0) if variant=="PRIOR_VOLUME" else None
                z=ns["replay"](tape,bars,bps,mode,out/f"{variant}-{bps}-{mode}",stock);z["variant"]=variant
                report["results"].append(z);print(variant,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],z["stockDailyTrips"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
