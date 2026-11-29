"""Annual common artificial tape aligned to GPT01. Offline, no trading IO."""
import argparse,ast,gzip,hashlib,json,math,sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
import numpy as np
PIN="f39d036c612921a8e4e3b3358ea49c75cca0e53f8bb45f9fbb5789cfe3a94dbe"
AST_PIN="e80fd07299c2fabcb959ab7b01397bdf31fb8235abfdfaa01aaf77b8a0453e60"
GPT01_SHA="453fa3a475e5b6914b6170185cbc782639d3c97f"
GPT02_SHA="350107b2578d3f7f250e1b246998dda630711b54"
SECONDARY="TAO TIA DOT JUP RENDER FET HYPE".split()
REGIMES=("BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL")
SEED=202611272401
LEGACY="BTC ETH BNB SOL LINK AVAX DOGE INJ XRP ADA LTC ATOM AAVE NEAR".split()
M=300000;H=3600000;D=24*H;START=1759276800000;END=1790812800000
T=START-10*D;N=(END-T)//M
STOCK={"AMZN","META","MSFT","NVDA","TSLA"}
HOLIDAYS={"2025-11-27","2025-12-25","2026-01-01","2026-01-19","2026-02-16","2026-04-03","2026-05-25","2026-06-19","2026-07-03","2026-09-07"}
EARLY={"2025-11-28","2025-12-24"}
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def load_market(source,symbols):
    raw=source.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError("frozen generator mismatch")
    n=[n for n in ast.parse(raw.decode("utf-8-sig")).body if isinstance(n,ast.FunctionDef) and n.name=="market"]
    if len(n)!=1 or hashlib.sha256(ast.dump(n[0],include_attributes=False).encode()).hexdigest()!=AST_PIN:raise ValueError("market AST mismatch")
    env={"np":np,"math":math,"N":N,"SYMS":symbols}
    exec(compile(ast.Module(body=n,type_ignores=[]),"<sha-pinned market>","exec"),env)
    return env["market"]
def session_mask(t):
    z=ZoneInfo("America/New_York")
    out=np.zeros(len(t),dtype=bool)
    for i in range(0,len(t),288):
        u=datetime.fromtimestamp(int(t[i])/1000,timezone.utc)
        for d in (u.astimezone(z).date(),(u+timedelta(days=1)).astimezone(z).date()):
            ds=d.isoformat()
            if d.weekday()>=5 or ds in HOLIDAYS:continue
            a=datetime(d.year,d.month,d.day,9,30,tzinfo=z).timestamp()*1000
            b=datetime(d.year,d.month,d.day,13 if ds in EARLY else 16,tzinfo=z).timestamp()*1000
            out[i:i+288]|=(t[i:i+288]>=a)&(t[i:i+288]<b)
    return out
def stock_mask(m,active):
    m=m.copy()
    last=m[0,0]
    for i in range(len(m)):
        if active[i]:last=m[i,3]
        else:m[i,:4]=last;m[i,4]=0
    return m
def h1(m):
    a=m.reshape(-1,12,5)
    return np.c_[a[:,0,0],a[:,:,1].max(1),a[:,:,2].min(1),a[:,-1,3],a[:,:,4].sum(1)]
def validate(m,h,b):
    if m.shape!=(N,5) or h.shape!=(N//12,6) or b.shape!=h.shape:raise ValueError("shape")
    for a in (m,h,b):
        if not np.isfinite(a).all() or np.any(a[:,:4]<=0) or np.any(a[:,1]<np.maximum(a[:,0],a[:,3])) or np.any(a[:,2]>np.minimum(a[:,0],a[:,3])) or np.any(a[:,4]<0):raise ValueError("invalid OHLCV")
    for a in (h,b):
        if np.any(a[:,5]<0) or np.any(a[:,5]>a[:,4]+1e-9):raise ValueError("invalid taker volume")
    if not np.array_equal(h[:,:4],b[:,:4]) or not np.allclose(h1(m),h[:,:5],rtol=1e-12,atol=1e-8):raise ValueError("H1/M5 mismatch")
def exact_peer(peer,m,h,b):
    if peer["startH"]!=T or peer["startM"]!=T:raise ValueError("GPT01 clock mismatch")
    for k,a in (("m",m),("h",h),("bin",b)):
        if not np.array_equal(np.asarray(peer[k]),a):raise ValueError("GPT01 numeric mismatch "+k)
def write_array(root,rel,a):
    p=root/rel;p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("xb") as f:np.save(f,np.asarray(a,dtype="<f8"),allow_pickle=False)
    return {"path":rel,"sha256":sha(p),"rows":len(a),"cols":a.shape[1] if a.ndim==2 else 1}
def derive(a,width,anchor=0):
    # columns openTime OHLCV closeTime takerBuyBaseVolume tradable flowAvailableAt
    n=width//M
    first=((T-anchor+width-1)//width)*width+anchor
    last=((END-anchor)//width)*width+anchor
    r=a[(first-T)//M:(last-T)//M].reshape(-1,n,a.shape[1])
    return np.c_[r[:,0,0],r[:,0,1],r[:,:,2].max(1),r[:,:,3].min(1),r[:,-1,4],r[:,:,5].sum(1),r[:,-1,6],r[:,:,7].sum(1),r[:,:,8].max(1),r[:,:,9].max(1)]
def main():
    p=argparse.ArgumentParser()
    for n in ("source","peer","symbols","output","manifest"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    universe={s.removesuffix("USDT") for s in json.loads(a.symbols.read_bytes())["venueSymbolsObserved"]}
    assert set(LEGACY)<=universe and STOCK<=universe
    assert set(SECONDARY)<=universe
    syms=LEGACY+SECONDARY+sorted(universe-set(LEGACY)-set(SECONDARY))
    gen=load_market(a.source,syms)
    a.output.mkdir(parents=True,exist_ok=False)
    t=np.arange(T,END,M,dtype=np.int64);active=session_mask(t)
    results=[];case_hashes=[]
    for reg in REGIMES:
        peer_dir=a.peer/(reg+"-"+str(SEED))
        peer_scenario=json.loads((peer_dir/"scenario.json").read_bytes())
        assert (peer_scenario["start"],peer_scenario["end"],peer_scenario["warmupDays"],peer_scenario["seed"],peer_scenario["generatorSha256"])==(START,END,10,SEED,PIN)
        hs,ms,af,bf=gen(reg,SEED)
        entries=[]
        for sym in syms:
            m=ms[sym];h=np.c_[hs[sym],af[sym][:,1]];b=np.c_[hs[sym][:,:4],bf[sym]]
            isstock=sym in STOCK
            peer_hash=None
            if sym in LEGACY:
                pp=peer_dir/(sym+".json.gz")
                with gzip.open(pp,"rt",encoding="utf8") as f:exact_peer(json.load(f),m,h,b)
                peer_hash=sha(pp)
            mask=active if isstock else np.ones(N,bool)
            if isstock:
                m=stock_mask(m,mask)
                h0=h1(m)
                ar=np.divide(h[:,5],h[:,4],out=np.zeros(len(h)),where=h[:,4]>0)
                br=np.divide(b[:,5],b[:,4],out=np.zeros(len(b)),where=b[:,4]>0)
                bv=np.divide(b[:,4],h[:,4],out=np.zeros(len(b)),where=h[:,4]>0)*h0[:,4]
                h=np.c_[h0,h0[:,4]*ar];b=np.c_[h0[:,:4],bv,bv*br]
            validate(m,h,b)
            # Retain native GPT01 format exactly for original symbols; no fabricated quote fields.
            rel=f"{reg}-{SEED}/{sym}.json.gz";p=a.output/rel;p.parent.mkdir(parents=True,exist_ok=True)
            with p.open("xb") as f:
                with gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0,compresslevel=3) as z:
                    z.write(json.dumps({"startH":T,"startM":T,"h":h.tolist(),"m":m.tolist(),"bin":b.tolist()},separators=(",",":"),allow_nan=False).encode())
            e={"symbol":sym+"USDT","case":reg,"path":rel,"sha256":sha(p),"peerSha256":peer_hash,"peerExactNumeric":sym in LEGACY,"h1Rows":len(h),"m5Rows":len(m),"evaluationHours":(END-START)//H,"fundingPolicy":"NONE_BY_DESIGN","stockMaskApplied":isstock}
            # Synthetic M5 venue flow is allocated from the original hourly taker fraction.
            # For the original 14, only ASTER M5 OHLCV and both H1 flow rows are native.
            ar=np.divide(h[:,5],h[:,4],out=np.zeros(len(h)),where=h[:,4]>0)
            br=np.divide(b[:,5],b[:,4],out=np.zeros(len(b)),where=b[:,4]>0)
            ratio=np.divide(b[:,4],h[:,4],out=np.zeros(len(b)),where=h[:,4]>0)
            flow_ready=(t//H+1)*H
            base=np.c_[t,m,t+M-1,m[:,4]*np.repeat(ar,12),mask,flow_ready]
            binm=m.copy();binm[:,4]*=np.repeat(ratio,12)
            other=np.c_[t,binm,t+M-1,binm[:,4]*np.repeat(br,12),mask,flow_ready]
            series=[]
            for venue,row in (("ASTER",base),("STOCK_REFERENCE" if isstock else "BINANCE",other)):
                for tf,step,anchor in (("5m",M,0),("15m",3*M,0),("1h",H,0),("4h",4*H,0),("6h",6*H,0),("12h",12*H,0),("1d",D,0),("1w",7*D,4*D)):
                    out=row if step==M else derive(row,step,anchor)
                    series.append({"venue":venue,"interval":tf,**write_array(a.output,f"{reg}-{SEED}/arrays/{venue}/{sym}USDT/{tf}.npy",out)})
            e["series"]=series;entries.append(e)
        results.extend(entries)
        case_hashes.append({"regime":reg,"peerScenarioSha256":sha(peer_dir/"scenario.json"),"peerNumericExact":sum(e["peerExactNumeric"] for e in entries),"symbols":len(entries)})
        print(reg,"peer exact",sum(e["peerExactNumeric"] for e in entries),"symbols",len(entries),flush=True)
    d={"schema":"gpt03-gpt01-gpt02-aligned-annual-synthetic/v2","sourceClass":"SYNTHETIC_ONLY","orderAuthority":False,"gpt01Commit":GPT01_SHA,"gpt02ContractCommit":GPT02_SHA,"secondarySymbolOrder":SECONDARY,"generatorSha256":PIN,"generatorAstSha256":AST_PIN,"seed":SEED,"numpyVersion":np.__version__,"start":START,"end":END,"dataStart":T,"warmupDays":10,"regimes":REGIMES,"symbols":[s+"USDT" for s in syms],"fundingPolicy":"SYNTHETIC_NO_FUNDING_BY_DESIGN","caseEvidence":case_hashes,"results":results,"arrayFields":["openTime","open","high","low","close","baseVolume","closeTime","takerBuyBaseVolume","tradable","flowAvailableAt"],"legacyJsonFields":{"h":["open","high","low","close","baseVolume","takerBuyBaseVolume"],"m":["open","high","low","close","baseVolume"],"bin":["open","high","low","close","baseVolume","takerBuyBaseVolume"]},"limits":["Original GPT01 14 symbols preserved numerically, appended 24 symbols generated from same market function without changing prefix RNG","Binance price path shared by GPT01 design; M5 Binance volume and both venues M5 taker buy are synthetic hourly allocations, not native original inputs. Do not consume allocated volume or taker fields before flowAvailableAt, even if the M5 candle is closed. M5 OHLC only for intrahour exit checks.","Stock reference session mask applied only to appended five stock symbols; no independent quote or depth","No artificial funding in aligned primary cases","10-day warmup matches GPT01 but cannot satisfy Q102 225-day native warmup; no fabricated prehistory or full-Q102 readiness claim","No runner replay performed by data generator; GPT02 must verify and rerun on same tape before combining","REVERSAL fixed switch at generated day 36, same GPT01 design"]}
    body=(json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode()
    (a.output/"aligned-manifest.json").write_bytes(body);a.manifest.write_bytes(body)
if __name__=="__main__":main()
