"""Seeded offline synthetic market extension. Never read real trade outcomes."""
import argparse,hashlib,json,subprocess
from pathlib import Path
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
import numpy as np
M=300000;H=3600000;D=24*H;N=280*288
T=int(datetime(2025,1,1,tzinfo=timezone.utc).timestamp()*1000)
REGIMES=[("BULL",.005,.035),("BEAR",-.006,.06),("RANGE",0,.04),("REVERSAL",.006,.06)]
LEGACY=["BTCUSDT","PENGUUSDT","SOLUSDT","ETHUSDT"]
STOCK={"AMZNUSDT","METAUSDT","MSFTUSDT","NVDAUSDT","TSLAUSDT"}
HOLIDAYS={"2025-01-01","2025-01-09","2025-01-20","2025-02-17","2025-04-18","2025-05-26","2025-06-19","2025-07-04","2025-09-01"}
EARLY={"2025-07-03"}
FIELDS=["openTime","open","high","low","close","baseVolume","closeTime","quoteVolume","tradeCount","takerBuyBaseVolume","takerBuyQuoteVolume","tradable"]
ROOT=Path(__file__).resolve().parents[2]
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def seed(i,s):
    return int.from_bytes(hashlib.sha256(f"20261129:{i}:{s}".encode()).digest()[:8],"little")
def rng(i,s):return np.random.Generator(np.random.PCG64(seed(i,s)))
def sessions(t):
    ny=ZoneInfo("America/New_York")
    x=np.zeros(len(t),dtype=bool)
    for i in range(0,len(t),288):
        utc=datetime.fromtimestamp(int(t[i])/1000,timezone.utc)
        for day in (utc.astimezone(ny).date(),(utc+timedelta(days=1)).astimezone(ny).date()):
            ds=day.isoformat()
            if day.weekday()>=5 or ds in HOLIDAYS:continue
            a=datetime(day.year,day.month,day.day,9,30,tzinfo=ny)
            b=datetime(day.year,day.month,day.day,13 if ds in EARLY else 16,tzinfo=ny)
            x[i:i+288]|=(t[i:i+288]>=a.timestamp()*1000)&(t[i:i+288]<b.timestamp()*1000)
    return x
def auxiliary(a,r,tradable):
    v=a[:,5];q=v*(a[:,1]+a[:,4])/2;fraction=r.uniform(.15,.85,len(a))
    return np.column_stack((a,q,np.where(v>0,np.maximum(1,np.floor(v/5)),0),v*fraction,q*fraction,tradable.astype(float)))
def path(t,ret,vol,r,active=None,base=100.):
    if active is None:active=np.ones(len(t),bool)
    # Overnight log-return accumulates and becomes a gap at the next session open.
    if active.all():
        c=base*np.exp(np.cumsum(ret));o=np.r_[base,c[:-1]]
    else:
        cumulative=np.cumsum(ret);c=np.full(len(t),base);o=np.full(len(t),base);last=base
        for k in np.flatnonzero(active):
            previous=last
            if k==0 or not active[k-1]:
                op=base*np.exp(cumulative[k]-ret[k])
            else:op=previous
            last=base*np.exp(cumulative[k]);o[k]=op;c[k]=last
        idx=np.maximum.accumulate(np.where(active,np.arange(len(t)),-1))
        c[~active]=np.where(idx[~active]>=0,c[np.maximum(idx[~active],0)],base)
        o[~active]=c[~active]
    w=np.abs(r.normal(size=len(t)))*vol/np.sqrt(288)*.4
    high=np.where(active,np.maximum(o,c)*np.exp(w),c)
    low=np.where(active,np.minimum(o,c)*np.exp(-w),c)
    v=np.where(active,np.exp(7+.65*r.normal(size=len(t))),0.)
    return np.column_stack((t,o,high,low,c,v,t+M-1))
def aggregate(a,step,anchor=0):
    n=step//M
    start=int(a[0,0]);end=int(a[-1,6])+1
    lo=((start-anchor+step-1)//step)*step+anchor
    hi=((end-anchor)//step)*step+anchor
    if hi<=lo:return np.empty((0,len(FIELDS)))
    b=a[(lo-start)//M:(hi-start)//M].reshape(-1,n,len(FIELDS))
    if not np.all(b[:,:,0]==b[:,0,0,None]+np.arange(n)*M):raise ValueError("noncontinuous lower bars")
    return np.column_stack((b[:,0,0],b[:,0,1],b[:,:,2].max(1),b[:,:,3].min(1),b[:,-1,4],b[:,:,5].sum(1),b[:,-1,6],b[:,:,7].sum(1),b[:,:,8].sum(1),b[:,:,9].sum(1),b[:,:,10].sum(1),b[:,:,11].max(1)))
def validate(a,step):
    if not np.isfinite(a).all() or not len(a) or not np.all(np.diff(a[:,0])==step) or not np.all(a[:,6]==a[:,0]+step-1):raise ValueError("clock or finite")
    if np.any(a[:,1:5]<=0) or np.any(a[:,2]<np.maximum(a[:,1],a[:,4])) or np.any(a[:,3]>np.minimum(a[:,1],a[:,4])) or np.any(a[:,5]<0) or np.any(a[:,9]>a[:,5]+1e-8) or np.any(a[:,10]>a[:,7]+1e-8):raise ValueError("price or volume")
def save(root,rel,a,step):
    validate(a,step);p=root/rel;p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("xb") as f:np.save(f,np.asarray(a,dtype="<f8"),allow_pickle=False)
    return {"path":rel,"sha256":sha(p),"rows":len(a),"first":int(a[0,0]),"last":int(a[-1,0]),"tradableRows":int(a[:,11].sum())}
def run(output,manifest,source):
    # Retain earlier exact seed/regime/base OHLCV for original four names.
    symbols=json.loads(source.read_bytes())["venueSymbolsObserved"]
    assert set(LEGACY)<=set(symbols) and STOCK<=set(symbols)
    output.mkdir(parents=True,exist_ok=False)
    legacy=output/"legacy-original-m5"
    subprocess.run(["node",str(ROOT/"scripts/research/stable4_gpt03_legacy_market.mjs"),str(legacy)],check=True)
    t=np.arange(T,T+N*M,M,dtype=np.int64);active=sessions(t)
    results=[];coverage=[]
    for i,(reg,drift,vol) in enumerate(REGIMES):
        base=np.fromfile(legacy/reg/"BINANCE-BTCUSDT.f64",dtype="<f8").reshape(-1,7)
        common=np.log(base[:,4]/base[:,1]);dr=np.full(N,drift/288)
        if reg=="REVERSAL":dr[N//2:]=-.009/288
        factor=(common-dr)/(.8*vol/np.sqrt(288))
        # Market-wide stresses only on extended symbols; exact legacy path not modified.
        shock=np.zeros(N);shock[250*288+48]=-.085;shock[260*288+60]=.09
        for sym in symbols:
            stock=sym in STOCK;r=rng(i,sym)
            if sym in LEGACY:
                venue_rows={v:np.fromfile(legacy/reg/(v+"-"+sym+".f64"),dtype="<f8").reshape(-1,7) for v in ("ASTER","BINANCE")}
            else:
                scale=r.uniform(.65,1.8)*(0.6 if stock else 1.)
                ret=dr+vol*scale/np.sqrt(288)*(.65*factor+np.sqrt(1-.65**2)*r.normal(size=N))+shock
                ref=path(t,ret,vol*scale,r,active if stock else None)
                venue_rows={"NYSE_REFERENCE" if stock else "BINANCE":ref,"ASTER":path(t,ret+.0006*r.normal(size=N),vol*scale,r,active if stock else None)}
            for venue,raw in sorted(venue_rows.items()):
                a=auxiliary(raw,rng(i,venue+sym),active if stock else np.ones(N,bool))
                rows=[]
                for tag,step,anchor in [("5m",M,0),("15m",3*M,0),("1h",H,0),("4h",4*H,0),("6h",6*H,0),("12h",12*H,0),("1d",D,0),("1w",7*D,4*D)]:
                    b=a if step==M else aggregate(a,step,anchor)
                    rows.append(save(output,f"{reg}/{venue}/{sym}/{tag}.npy",b,step))
                # Funding is a separate synthetic signed rate per 8h for crypto only.
                funding=None
                if not stock:
                    f=np.column_stack((t[::96],rng(i,"funding:"+venue+sym).normal(0,0.0001,len(t[::96]))))
                    rel=f"{reg}/{venue}/{sym}/funding.npy";p=output/rel
                    with p.open("xb") as h:np.save(h,np.asarray(f,dtype="<f8"),allow_pickle=False)
                    funding={"path":rel,"sha256":sha(p),"rows":len(f),"fields":["fundingTime","fundingRate"]}
                if sym in LEGACY and not np.array_equal(a[:,:7],raw):raise ValueError("legacy changed")
                results.append({"regime":reg,"venue":venue,"symbol":sym,"legacyOHLCV":sym in LEGACY,"series":rows,"funding":funding})
            coverage.append({"regime":reg,"symbol":sym,"venues":sorted(venue_rows)})
        print(reg,len(symbols),"symbols complete",flush=True)
    doc={"schema":"stable4-gpt03-synthetic-market/v1","sourceClass":"SYNTHETIC_ONLY","orderAuthority":False,"fullRunnerBT":False,"adoptionUniverseCertified":False,"seed":"2026112901..04 legacy Mulberry32; extended SHA256-derived PCG64","numpyVersion":np.__version__,"period":[T,T+N*M],"legacySource":{"path":"scripts/research/stable4-q102-artificial-continuous.ts","sha256":sha(ROOT/"scripts/research/stable4-q102-artificial-continuous.ts")},"fields":FIELDS,"encoding":"little-endian float64 npy, no pickle; millisecond UTC integers represented exactly","symbols":symbols,"regimes":[x[0] for x in REGIMES],"stockHolidays":sorted(HOLIDAYS),"stockEarlyClose":sorted(EARLY),"stockTradableM5":int(active.sum()),"rules":"closedTime < decisionTime; stock offsession zero volume and tradable=0; higher periods use complete M5 buckets and tradable means any child tradable; weekly Monday UTC","funding":"synthetic rate only; no actual income or fees","stress":"fixed extended-symbol shocks, not optimized to trading outcomes","results":results,"coverage":coverage,"limitations":["38 observed archive symbols, not an independently certified complete adoption list","legacy four OHLCV exact generator algorithm; additional auxiliary fields synthetic","NYSE calendar hand-pinned for Jan-Oct 2025 only; no exchange certification","No executable L2, fill certification or Runner replay; no assurance simultaneous actual signal/STOP firing","Legacy reference raw binary and NPY separated from public archive"]}
    body=(json.dumps(doc,sort_keys=True,separators=(",",":"))+"\n").encode()
    (output/"synthetic-manifest.json").write_bytes(body);manifest.write_bytes(body)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("output","manifest","source"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args();run(a.output,a.manifest,a.source)
