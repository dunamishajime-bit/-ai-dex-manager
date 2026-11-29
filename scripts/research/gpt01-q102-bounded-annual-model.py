"""Rebuild Q102 annual readiness and the bounded selected-signal one-slot price model.
Uses only original pinned archived source decisions and public ASTER archives.
No market imputation, venue execution, production writes, or authority.
"""
import argparse,collections,gzip,hashlib,json,math,subprocess
from pathlib import Path
from datetime import datetime,timezone
H=3600000; M=300000; START=1759276800000; END=1790812800000; N=225*24
PIN="41a7674285f6db85714d7030beac9c7c458655ff"
ROOT=Path(__file__).resolve().parents[2]
def sha(b):return hashlib.sha256(b).hexdigest()
def canonical(path):
    b=subprocess.check_output(["git","show",PIN+":"+path],cwd=ROOT)
    assert (ROOT/path).read_bytes().replace(b"\r\n",b"\n")==b.replace(b"\r\n",b"\n"),path
    return b
def valid(r,w):
    try:
        t,o,h,l,c,v,ct,q=map(float,r[:8])
        return t==int(t) and int(t)%w==0 and ct==t+w-1 and all(math.isfinite(x) for x in (o,h,l,c,v,q)) and l>0 and l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0
    except (ValueError,IndexError,TypeError):return False
def gz(p,v):
    with p.open("wb") as f:
        with gzip.GzipFile(fileobj=f,filename="",mtime=0) as g:g.write((json.dumps(v,separators=(",",":"),allow_nan=False)+"\n").encode())
def main():
    ap=argparse.ArgumentParser();ap.add_argument("archive",type=Path);ap.add_argument("out",type=Path);a=ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    screen="docs/research/STABLE4_Q102_FULL_UNIVERSE_ALL_READY_CLOCK_SCREEN_20261128.json"
    exits="docs/research/STABLE4_Q102_SELECTED_NATIVE_DELAYED_M5_EXIT_V2_20261128.json"
    old=canonical(screen)
    assert sha(old)=="8bcaa800393b4cd920c3524f0ba242bc482c54fa05564ed4c8b53276a49864f0"
    sr=(a.out/"T05-d126-reconciled-screen.json").read_bytes()
    xr=(a.out/"T05-d126-selected-exits.json").read_bytes()
    s=json.loads(sr);x=json.loads(xr)
    assert s["previousScreenSha256"]==sha(old)
    assert x["inputLedgerSha256"]==sha(sr)
    sourcePins={}
    for name,digest in s["sourcePins"].items():
        b=canonical(name);assert sha(b)==digest,name;sourcePins[name]=digest
    for name,digest in x["sourcePins"].items():
        b=(ROOT/name).read_bytes()
        assert digest in (sha(b),sha(b.replace(b"\r\n",b"\n"))),name
        if name not in sourcePins:sourcePins[name]=digest
    symbols=s["symbols"];assert len(symbols)==20
    assert len(s["highVol"])==9
    base=START-N*H; slots=(END-base)//H
    missingBySym={};tapes={};inputPins={}
    for sym in symbols:
        bars=[False]*slots; opens=[False]*slots; seen=set()
        for f in [f for f in s["files"] if f["symbol"]==sym]:
            path=a.archive/f["folder"]/f["file"]; raw=path.read_bytes();assert sha(raw)==f["sha256"];inputPins[str(path)]=sha(raw)
            for l in gzip.decompress(raw).splitlines():
                r=json.loads(l);t=int(r[0]);i=(t-base)//H
                if t%H or not 0<=i<slots:continue
                if i in seen:bars[i]=False;opens[i]=False;continue
                seen.add(i)
                try:o=float(r[1]);opens[i]=math.isfinite(o) and o>0
                except (ValueError,TypeError):pass
                bars[i]=valid(r,H)
        pref=[0]
        for ok in bars:pref.append(pref[-1]+int(not ok))
        missingBySym[sym]=0;tapes[sym]=(pref,opens)
    observed={r["decisionTs"]:r for r in s["observations"]}
    screens={r["decisionTs"]:r for r in s["rawScreens"]}
    modeled={r["entryTs"]:r for r in x["rows"]}
    decisions=[];counts=collections.Counter()
    for t in range(START,END,H):
        i=(t-base)//H;missing=[]
        for sym,(pref,opens) in tapes.items():
            if pref[i]-pref[i-N] or not opens[i]:missing.append(sym);missingBySym[sym]+=1
        if missing: row={"t":t,"status":"BLOCKED_REQUIRED_225D_SOURCE","missingSymbols":missing}
        else:
            assert t in screens
            r=screens[t]
            if t in observed:
                v=observed[t];sig=v["signal"]
                assert sig["dataCutoffTs"]==t-H
                row={"t":t,"status":"NATIVE_CANDIDATE" if sig["side"] else "NATIVE_NO_ENTRY","signal":sig,"verification":v["verification"]}
            else:
                assert not r["requiresFullSelector"] and not r["highVolRawGridSymbols"] and not r["s34CandidateIds"]
                row={"t":t,"status":"NATIVE_NECESSARY_CONDITION_NO_MATCH","fullSelectorEvaluated":False}
        decisions.append(row);counts[row["status"]]+=1
    assert missingBySym==s["missingCounts"],(missingBySym,s["missingCounts"])
    assert counts["BLOCKED_REQUIRED_225D_SOURCE"]==7818
    assert counts["NATIVE_CANDIDATE"]==len(modeled)==38
    for r in decisions:
        if r["status"]=="NATIVE_CANDIDATE":
            assert r["signal"]==modeled[r["t"]]["signal"]
    gz(a.out/"T05-annual-clock-candidates.json.gz",{"decisions":decisions,"candidateModels":list(modeled.values()),"orderAuthority":False,"venueFillCertified":False})
    # Reuse the original native exit model outcomes, not official fills.
    market={}; funding={};missingFunding=[]
    for sym in sorted({r["signal"]["symbol"] for r in modeled.values()}):
        d={};bad=set()
        for f in [f for f in x["files"] if f["symbol"]==sym and "5m" in f["folder"]]:
            path=a.archive/f["folder"]/f["file"];raw=path.read_bytes();assert sha(raw)==f["sha256"];inputPins[str(path)]=sha(raw)
            for l in gzip.decompress(raw).splitlines():
                r=json.loads(l);t=int(r[0])
                if t<START-M or t>=END:continue
                if not valid(r,M) or t in d:bad.add(t);d.pop(t,None);continue
                if t not in bad:d[t]=(float(r[1]),float(r[4]))
        market[sym]=d
        p=a.archive/"aster-public-funding"/(sym+"-20251001-20261001.json")
        if not p.exists():missingFunding.append(sym);funding[sym]=None;continue
        raw=p.read_bytes();inputPins[str(p)]=sha(raw);f=json.loads(raw)
        rows=sorted((int(r["fundingTime"]),float(r["fundingRate"])) for r in f)
        if not rows or len(set(t for t,_ in rows))!=len(rows) or any(not math.isfinite(v) for _,v in rows):missingFunding.append(sym);funding[sym]=None
        else:funding[sym]=rows
    byclock={t+M:r for t,r in modeled.items()}
    results=[]
    for bps in (10,30):
      for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
        cash=equity=peak=10000.;dd=0.;latched=False;unknown=False;pos=None
        ledger=[];admission=[];marks=[];fundEvents=[];fee=bps/20000
        def observe(e):
            nonlocal peak,dd,latched
            peak=max(peak,e);dd=max(dd,1-e/peak);latched=latched or dd>.3+1e-12
        for t in range(START,END+M,M):
            if pos:
                r=pos["r"];sym=r["signal"]["symbol"];sg=r["signal"]["side"]
                for ft,rate in pos["fund"]:
                    if pos["last"]<ft<=t:
                        b=market[sym].get(ft//M*M-M)
                        if b is None:unknown=True;continue
                        amount=-sg*pos["qty"]*rate*b[1];cash+=amount;pos["fundAmount"]+=amount
                        fundEvents.append({"entryTs":r["entryTs"],"ts":ft,"rate":rate,"mark":b[1],"amount":amount})
                pos["last"]=t
                if r.get("exitTs")==t and r.get("exitPrice") is not None:
                    xp=r["exitPrice"];pnl=sg*pos["qty"]*(xp-r["entryPrice"]);xf=pos["qty"]*xp*fee
                    cash+=pnl-xf;net=pnl-pos["entryFee"]-xf+pos["fundAmount"]
                    ledger.append({"decisionTs":r["entryTs"],"entryTs":r["modelEntryTs"],"exitTs":t,"symbol":sym,"family":r["signal"]["family"],"side":sg,"entryPrice":r["entryPrice"],"exitPrice":xp,"reason":r.get("reason"),"quantity":pos["qty"],"grossRequest":r["signal"]["requestedGross"],"entryFee":pos["entryFee"],"exitFee":xf,"funding":pos["fundAmount"],"netPnl":net,"capitalLockMs":t-r["modelEntryTs"],"modelOnly":True})
                    pos=None
                elif t>r.get("observedThrough",END) or t-M not in market[sym]:unknown=True
            if not unknown:
                equity=cash
                if pos:
                    r=pos["r"];sym=r["signal"]["symbol"];equity+=r["signal"]["side"]*pos["qty"]*(market[sym][t-M][1]-r["entryPrice"])
                observe(equity)
            r=byclock.get(t)
            if r:
                sig=r["signal"];sym=sig["symbol"];reason="MODEL_ENTER"
                if pos:reason="ONE_SLOT_OCCUPIED"
                elif unknown:reason="UNRESOLVED_MARK_LATCH"
                elif latched:reason="DD30_LATCHED"
                elif r.get("entryPrice") is None:reason=r["status"]
                elif funding[sym] is None:reason="FUNDING_ARCHIVE_UNAVAILABLE"
                elif equity<=0:reason="NO_CAPITAL"
                else:
                    # Do not silently replace native requested gross with a different number.
                    notional=sig["requestedGross"]*(10000 if mode=="FIXED_INITIAL" else equity)
                    if notional/(equity-notional*fee)>3:reason="CRYPTO_GROSS_CAP"
                    else:
                        qty=notional/r["entryPrice"];ef=notional*fee
                        stop=r.get("exitTs",r.get("observedThrough",END))
                        events=[(ft,v) for ft,v in funding[sym] if t<ft<stop]
                        pos={"r":r,"qty":qty,"entryFee":ef,"fund":events,"fundAmount":0.,"last":t}
                        cash-=ef;equity-=ef;observe(equity)
                admission.append({"decisionTs":r["entryTs"],"modelEntryClock":t,"symbol":sym,"reason":reason,"requestedGross":sig["requestedGross"],"hardStop":sig["hardStop"]})
            marks.append({"ts":t,"equity":None if unknown else equity,"cash":cash,"position":None if pos is None else pos["r"]["entryTs"],"dd":None if unknown else 1-equity/peak,"latched":latched})
        out={"bps":bps,"sizing":mode,"entered":sum(r["reason"]=="MODEL_ENTER" for r in admission),"closed":len(ledger),"wins":sum(r["netPnl"]>0 for r in ledger),"terminalMarkedEquity":None if unknown else equity,"maxObservedDdPct":100*dd,"unresolved":unknown,"ddLatched":latched,"terminalOpen":None if pos is None else pos["r"]["entryTs"],"admissionCounts":dict(collections.Counter(r["reason"] for r in admission))}
        results.append(out);gz(a.out/f"T05-{bps}-{mode}.json.gz",{"summary":out,"ledger":ledger,"marks":marks,"admission":admission,"fundEvents":fundEvents})
    report={"schema":"gpt01-q102-bounded-annual-model/v1","sourceCommit":PIN,"sourcePins":sourcePins,"inputPins":inputPins,"screenSha256":sha(sr),"exitLedgerSha256":sha(xr),"symbols":symbols,"historyHours":N,"totalClocks":len(decisions),"statusCounts":dict(counts),"missingCounts":missingBySym,"candidateCount":len(modeled),"candidateExitStatuses":dict(collections.Counter(r["status"] for r in modeled.values())),"nativeHardStopValues":sorted(set(r["signal"]["hardStop"] for r in modeled.values())),"nativeRequestedGrossValues":sorted(set(r["signal"]["requestedGross"] for r in modeled.values())),"fundingUnavailableSymbols":missingFunding,"results":results,"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"limitations":["7,818 hours unavailable under adopted 225-day complete-universe contract; no synthetic substitution. The wallet is a bounded model, not a valid full-year return.","942 ready clocks; 96 full native decisions previously pinned; remaining 846 native necessary-condition screen no-match, not full-selector success.","Reuses native selected delayed-M5 exits; no signed venue fill or production M5 timing certification. Funding uses previous closed M5 proxy and excludes exact entry/exit boundaries.","Historical source has per-route hard stops and gross, not uniform STOP8 or 1.0x. No change made.","No shared foreign-wallet ownership or venue lot minimum. Unknown hold marks latch rather than impute."]}
    (a.out/"T05-summary.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps({k:report[k] for k in ("statusCounts","candidateExitStatuses","nativeHardStopValues","nativeRequestedGrossValues","fundingUnavailableSymbols","results")},indent=2))
if __name__=="__main__":main()
