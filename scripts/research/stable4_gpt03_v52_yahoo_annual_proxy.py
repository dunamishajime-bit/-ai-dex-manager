"""V52 annual Yahoo-reference / ASTER-M5 proxy replay, research only.
User-selected Yahoo reference; reuse GPT02 frozen native-method model.
No historical L2, live orders, reference freshness or fill certification.
"""
import argparse,collections,datetime as dt,gzip,hashlib,json,math,subprocess,sys,types
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
PEER="9469b3c5a7998e302d5eed27d892a66ec57adf67"
PEER_PATH="scripts/research/gpt02-v52-annual-synthetic.py"
PEER_SHA="280c42f3f5c01f9e64a47b17978fe3061150ddd8f08ffc64e41a5b204b1de774"
START,END=1759276800000,1790812800000
M,H=300000,3600000
NY=ZoneInfo("America/New_York")
SYMS=("AMZN","META","MSFT","NVDA","TSLA")
HOLIDAYS={"2025-11-27","2025-12-25","2026-01-01","2026-01-19","2026-02-16","2026-04-03","2026-05-25","2026-06-19","2026-07-03","2026-09-07"}
EARLY={"2025-11-28","2025-12-24"}
RECOVER={"2026-01-30","2026-02-02"}
def sha(b):return hashlib.sha256(b).hexdigest()
def ny(t):return dt.datetime.fromtimestamp(t/1000,NY)
def stamp(d,h,m=0):return int(dt.datetime(d.year,d.month,d.day,h,m,tzinfo=NY).timestamp()*1000)
def sessions():
    d=dt.date(2025,10,1);end=dt.date(2026,10,1);result={}
    while d<end:
        k=d.isoformat()
        if d.weekday()<5 and k not in HOLIDAYS:result[k]=(stamp(d,9,30),stamp(d,13 if k in EARLY else 16))
        d+=dt.timedelta(days=1)
    return result
def check_row(r):
    if len(r)!=6 or type(r[0]) is not int or not all(isinstance(v,(float,int)) and math.isfinite(v) for v in r[1:]) or min(r[1:5])<=0 or r[5]<0 or r[2]<max(r[1],r[4]) or r[3]>min(r[1],r[4]):raise ValueError("invalid reference OHLCV")
def load_reference(root,docs):
    fm=(docs/"funding-reference-manifest.json").read_bytes();m=json.loads(fm)
    caproot=root/"v52-yahoo-gap-recovery-v1";cap=(caproot/"capture-receipt.json").read_bytes();captures=json.loads(cap)
    calendar=sessions();want={t for a,b in calendar.values() for t in range(a,b,H)}
    for day in EARLY:
        a,b=calendar[day];want.remove(b-M*6);want.add(b)
    eroot=root/"v52-yahoo-early-close-recheck-v1";eraw=(eroot/"capture-receipt.json").read_bytes();ecap=json.loads(eraw)
    out={};audit=[]
    for sym in SYMS:
        x=next(x for x in m["stockReferences"] if x["symbol"]==sym+"USDT")
        raw=(root/"public-funding-reference"/x["path"]).read_bytes()
        if sha(raw)!=x["sha256"]:raise ValueError("reference sha")
        original={r[0]:r for r in map(json.loads,gzip.decompress(raw).splitlines())}
        if len(original)!=x["rows"]:raise ValueError("duplicate original")
        for r in original.values():check_row(r)
        q=next(q for q in captures if q["symbol"]==sym);rb=(caproot/(sym+".json")).read_bytes()
        if q["status"]!="RECEIVED" or sha(rb)!=q["sha256"]:raise ValueError("gap source sha")
        z=json.loads(rb)["chart"]["result"][0];v=z["indicators"]["quote"][0]
        fetched=[[t*1000]+[v[k][i] for k in ("open","high","low","close","volume")] for i,t in enumerate(z["timestamp"]) if all(v[k][i] is not None for k in ("open","high","low","close","volume"))]
        if fetched!=q["rows"]:raise ValueError("receipt differs from source")
        chosen={r[0]:r for r in fetched if r[0] in want and ny(r[0]).date().isoformat() in RECOVER}
        if len(chosen)!=14:raise ValueError("gap fetch completeness")
        for r in chosen.values():check_row(r)
        added=len(set(chosen)-set(original));revised=sum(t in original and original[t]!=r for t,r in chosen.items())
        merged={**original,**chosen}
        close_points=[]
        for day in sorted(EARLY):
            er=next(x for x in ecap if x['symbol']==sym and x['date']==day)
            eb=(eroot/f'{sym}-{day}.json').read_bytes()
            if er['status']!='RECEIVED' or sha(eb)!=er['sha256']:raise ValueError('early-close source hash')
            eo=json.loads(eb)['chart']['result'][0];eq=eo['indicators']['quote'][0]
            actual=[[t*1000]+[eq[k][i] for k in ('open','high','low','close','volume')] for i,t in enumerate(eo['timestamp']) if all(eq[k][i] is not None for k in ('open','high','low','close','volume'))]
            if actual!=er['rows']:raise ValueError('early-close receipt differs')
            a,b=calendar[day];rr=next(x for x in actual if x[0]==b)
            if rr[5]!=0:raise ValueError('expected provider zero-volume closing record')
            check_row(rr);merged[b]=rr;close_points.append({'date':day,'time':b,'rawSha256':sha(eb),'kind':'PROVIDER_CLOSE_RECORD_NOT_H1'})
        if set(merged)!=want:raise ValueError("reference calendar differs "+sym+str((len(want-set(merged)),len(set(merged)-want))))
        out[sym]=[merged[t] for t in sorted(merged)]
        audit.append({"symbol":sym,"originalRows":len(original),"rows":len(merged),"newBars":added,"replacedDifferentOverlaps":revised,"discardedOutOfWindowRows":len(fetched)-len(chosen),"originalSha256":sha(raw),"recoveryRawSha256":sha(rb),"missingExpectedReferenceRecords":0,"shortenedSessionMissingFinalH1Interval":2,"providerClosingRecords":close_points})
    return out,audit,sha(fm),sha(cap)
def reference_events(rows,calendar):
    # Yahoo H1 opening print is modeled observable after one M5; full close
    # only at end of its interval (last session bar truncated by known calendar).
    # No high/low/volume used to construct an intrabar quote.
    events=[]
    for r in rows:
        t=r[0];d=ny(t).date().isoformat();a,b=calendar[d]
        if t==b:
            events.append((b,r[4],"PROVIDER_EARLY_CLOSE_RECORD"));continue
        if t==a:events.append((t+M,r[1],"SESSION_OPEN_DELAYED_5M"))
        events.append((min(t+H,b),r[4],"CONFIRMED_H1_CLOSE"))
    return sorted(events)
def load_inputs(root,docs,y):
    mm=(docs/"data-manifest-final.json").read_bytes();m=json.loads(mm);calendar=sessions();times=np.arange(START,END,M,dtype=np.int64)
    active=np.zeros(len(times),dtype=bool)
    for a,b in calendar.values():active|=(times>=a)&(times<b)
    a={};ref={};volume={};pins={};ages={}
    for s in SYMS:
        group=next(g for g in m["groups"] if g["venue"]=="ASTER" and g["symbol"]==s+"USDT" and g["sourceInterval"]=="5m")
        x=group["outputs"][0];raw=(root/"public-v4"/x["path"]).read_bytes()
        if sha(raw)!=x["sha256"]:raise ValueError("aster sha")
        rows=[json.loads(l) for l in gzip.decompress(raw).splitlines()]
        if len(rows)!=len(times) or any(r[0]!=int(t) or r[6]!=int(t)+M-1 for r,t in zip(rows,times)):raise ValueError("aster clock")
        arr=np.zeros((len(times),10));arr[:,0]=times;arr[:,6]=times+M-1;arr[:,8]=active
        closes=np.asarray([r[4] for r in rows]);vol=np.asarray([r[5] for r in rows])
        # Previous completed candle only. Row zero is never a session decision.
        arr[1:,1]=closes[:-1];arr[0,1]=rows[0][1];arr[:,2:5]=arr[:,1,None]
        if np.any(arr[:,1]<=0):raise ValueError("invalid ASTER mark")
        a[s]=arr;volume[s]=vol;event=reference_events(y[s],calendar)
        et=np.asarray([x[0] for x in event]);ev=np.asarray([x[1] for x in event])
        i=np.searchsorted(et,times,side="right")-1
        # Before first observed session open, model reference unavailability;
        # no native decision clock precedes 10:00.
        rr=arr.copy();rr[:,1]=np.where(i>=0,ev[np.maximum(i,0)],arr[:,1]);rr[:,2:5]=rr[:,1,None];ref[s]=rr
        ages[s]=np.where(i>=0,times-et[np.maximum(i,0)],-1)
        pins[x["path"]]=x["sha256"]
    return a,ref,volume,ages,pins,sha(mm),int(active.sum())
def materialize_peer(gatebars,prior_volume=None):
    raw=subprocess.check_output(["git","show",PEER+":"+PEER_PATH],cwd=ROOT)
    if sha(raw)!=PEER_SHA:raise ValueError("peer SHA")
    src=raw.decode()
    changes={
      "START,END,ORIGIN=1759276800000,1790812800000,1758412800000":"START,END,ORIGIN=1759276800000,1790812800000,1759276800000",
      "gatebars=synthetic_yahoo(r)":"gatebars=ACTUAL_YAHOO_GATE_BARS",
      'Book("SYNTHETIC_ONLY"':'Book("MODELED_ASTER_PREVIOUS_M5_CLOSE"',
      '"SYNTHETIC_STOCK_REFERENCE"':'"YAHOO_H1_CAUSAL_PROXY"',
    }
    if prior_volume is not None:
        key='elif any(p["symbol"]==candidate["symbol"] for p in positions.values()):reason="SAME_SYMBOL_ACTIVE"'
        changes[key]='elif not PRIOR_VOLUME_OK(candidate["symbol"],t):reason="DIAGNOSTIC_PRIOR_M5_ZERO_VOLUME"\n            '+key
    for old,new in changes.items():
        if src.count(old)!=1:raise ValueError("peer adapter drift "+old)
        src=src.replace(old,new)
    name="gpt03_v52_yahoo_adapted_peer"
    mod=types.ModuleType(name);mod.__file__=str(Path(__file__).resolve());mod.ACTUAL_YAHOO_GATE_BARS=gatebars;mod.PRIOR_VOLUME_OK=prior_volume;sys.modules[name]=mod
    exec(compile(src,"<pinned-yahoo-proxy-adapter>","exec"),mod.__dict__)
    return mod,sha(src.encode())
def audit_case(out,result,a,vol,ages):
    f=lambda n:[json.loads(l) for l in (out/(n+".jsonl")).read_text(encoding="utf8").splitlines()]
    trades=f("trades");marks=f("mtm");dec=f("decisions");terminal=f("terminal")
    if len(trades)!=result["closed"] or len(dec)!=result["decisionCount"] or len(terminal)!=result["terminalOpen"]:raise ValueError("ledger count")
    if sum(t["netPnl"]>0 for t in trades)!=result["wins"]:raise ValueError("wins")
    def approx(x,y):return math.isclose(x,y,rel_tol=1e-9,abs_tol=1e-6)
    fee=result["feeBps"]/20000
    for t in trades:
        if not approx(t["entryFee"],t["qty"]*t["entryPrice"]*fee) or not approx(t["exitFee"],t["qty"]*t["exitPrice"]*fee):raise ValueError("fee")
        if not approx(t["netPnl"],t["sign"]*t["qty"]*(t["exitPrice"]-t["entryPrice"])-t["entryFee"]-t["exitFee"]):raise ValueError("PnL")
    eq=10000+sum(t["netPnl"] for t in trades)+sum(t["sign"]*t["qty"]*(t["mark"]-t["entryPrice"])-t["entryFee"] for t in terminal)
    if not approx(eq,result["terminal"]):raise ValueError("terminal reconciliation")
    if not approx(marks[-1]["equity"],result["terminal"]):raise ValueError("last mark")
    for n,h in result["files"].items():
        if sha((out/n).read_bytes())!=h:raise ValueError("result hash")
    entered=[r for r in dec if r["reason"]=="MODELED_MAKER_ENTRY"]
    by=collections.Counter();stale=collections.Counter();age_values=[]
    for r in entered:
        sym=r["candidate"]["symbol"];i=(r["at"]-START)//M
        by["entryPriorM5ZeroVolume"]+=int(i>0 and vol[sym][i-1]==0)
        by["entryCurrentM5ZeroVolumeRetrospective"]+=int(vol[sym][i]==0)
        age=int(ages[sym][i]);age_values.append(age)
        stale["referenceOlderThan5m"]+=int(age>5*M/5)
    for r in trades:
        i=(r["exitTs"]-START)//M
        by["exitCurrentM5ZeroVolumeRetrospective"]+=int(vol[r["symbol"]][i]==0)
    return {"cashReconciled":True,"entryCount":len(entered),"zeroVolumeDiagnostics":dict(by),"referenceAgeMsMaxAtEntry":max(age_values) if age_values else None,"referenceOlderThan5mEntries":stale["referenceOlderThan5m"],"actualFillCertified":False}
def main():
    p=argparse.ArgumentParser()
    for n in ("root","docs","output","report"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--prior-volume-diagnostic",action="store_true")
    z=p.parse_args();y,ya,ysha,capsha=load_reference(z.root,z.docs);a,r,vol,ages,mp,msha,active=load_inputs(z.root,z.docs,y)
    # Native AMZN Yahoo gate receives actual original bar-start / close. The
    # frozen evaluator still applies its own conservative start+1h rule.
    prior=lambda sym,t: (t-START)//M>0 and vol[sym][(t-START)//M-1]>0
    peer,adapted=materialize_peer([{"start_ms":x[0],"close":x[4]} for x in y["AMZN"]],prior if z.prior_volume_diagnostic else None)
    ns,risk,yahoo=peer.load_methods()
    out=z.output;out.mkdir(exist_ok=False)
    overlay={s:(np.zeros(len(a[s])),np.full(len(a[s]),4.),np.full(len(a[s]),200000.)) for s in SYMS}
    results=[]
    for bps in (10,30):
        for sizing in ("simple","compound"):
            dest=out/f"{bps}-{sizing}"
            x=peer.replay(ns,risk,yahoo,a,r,overlay,"PUBLIC_YAHOO_H1_ASTER_M5_PROXY",bps,sizing,dest,True)
            x["audit"]=audit_case(dest,x,a,vol,ages)
            if z.prior_volume_diagnostic and x["audit"]["zeroVolumeDiagnostics"].get("entryPriorM5ZeroVolume",0):raise ValueError("diagnostic gate violated")
            results.append(x)
            print(json.dumps({k:v for k,v in x.items() if k!="files"},sort_keys=True),flush=True)
    d={"schema":"gpt03-v52-annual-public-yahoo-reference-proxy/v1","priorVolumeDiagnostic":z.prior_volume_diagnostic,"base":BASE,"peerCommit":PEER,"peerSha256":PEER_SHA,"adaptedSourceSha256":adapted,"sourcePins":peer.pins,"periodUtc":[START,END],"referenceAudit":ya,"referenceManifestSha256":ysha,"gapCaptureSha256":capsha,"asterManifestSha256":msha,"asterInputPins":mp,"sessionM5Clocks":active,"results":results,"orderAuthority":False,"fullNativeV52AnnualReplay":False,"historicalL2Certified":False,"actualVenueFillCertified":False,"limits":["User-selected Yahoo stock-price reference for separate annual diagnostic, not production change. Actual ASTER prior completed M5 close and actual Yahoo H1 close plus delayed session opening print; no interpolated price or future H1 fields.","4bps fixed modeled bid/ask, 200000 modeled depth, instant complete maker/top-price exit per pinned peer, no queue, partial, actual quote timestamp, market impact or funding. Freshness is modeled; H1 carry is not live reference.","Native V11/V50 extracted methods and daily latch preserved; modeled 5m cadence, stock4x total4.25x, 2x slot, runner DD30, V52 daily 3.5%, standalone normalized 10000; no shared wallet, native lifecycle or venue fill certification.","Two gap dates re-fetched and replaced as full session snapshots, original archived bytes preserved. Yahoo returned extra out-of-period timestamp discarded. On two early-close dates the provider supplies a 13:00 zero-volume closing record instead of a 12:30-start final H1 interval; no fabricated H1, use only its close as observable at 13:00. Frozen AMZN H1 gate applies its own start+1h closure rule to provider records. Early-close guard not changed from adopted peer default."]}
    if z.prior_volume_diagnostic:d["limits"].append("Separate conservative entry diagnostic: reject selected candidate when preceding completed ASTER M5 had zero volume, without alternative selection. Not adopted strategy, not fill proof; exits still modeled.")
    (out/"summary.json").write_text(json.dumps(d,sort_keys=True,indent=2,allow_nan=False)+"\n",encoding="utf8",newline="\n")
    with z.report.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,sort_keys=True,indent=2,allow_nan=False);f.write("\n")
if __name__=="__main__":main()
