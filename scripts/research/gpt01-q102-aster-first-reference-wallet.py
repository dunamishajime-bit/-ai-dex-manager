"""Offline one-slot reference accounting on user-approved mixed public bars.
No order dispatch, no production change, no invented fills or funding rates."""
import collections,gzip,hashlib,json,math,sys
from array import array
from pathlib import Path
P=Path("docs/research/stable4-dd30-gpt01")
START=1759276800000;END=1790812800000;M=300000;H=3600000;N=(END-START)//M
def sha(b):return hashlib.sha256(b).hexdigest()
def load(p):return json.loads(p.read_bytes())
def gz(p,v):
    with p.open("xb") as f:
        with gzip.GzipFile(fileobj=f,filename="",mtime=0) as g:
            g.write((json.dumps(v,separators=(",",":"),allow_nan=False)+"\n").encode())
def main(inputs,exits,out):
    manifestRaw=(P/"q102/T05-aster-first-binance-gap-data.json").read_bytes()
    man=json.loads(manifestRaw)
    sr=(exits/"T05-independent-exit-summary.json").read_bytes();s=json.loads(sr)
    er=(exits/"T05-independent-exits.json.gz").read_bytes();assert sha(er)==s["tapeSha256"]
    assert s["inputManifestSha256"]==sha(manifestRaw)
    d=json.loads(gzip.decompress(er));assert not d["orderAuthority"]
    rows=d["rows"];assert len(rows)==459==s["counts"]["candidates"]
    by={x["decisionTs"]+M:x for x in rows};assert len(by)==len(rows)
    marksBy={};venues={};inputPins={}
    for sym in sorted({x["signal"]["symbol"] for x in rows}):
        meta=next(x for x in man["rows"] if x["symbol"]==sym and x["interval"]=="5m")
        b=(inputs/meta["outputFile"]).read_bytes();assert sha(b)==meta["outputSha256"]
        inputPins[sym]=sha(b)
        o=array("d");c=array("d");v=bytearray()
        for i,l in enumerate(gzip.decompress(b).splitlines()):
            r=json.loads(l);assert r[0]==START+i*M and r[6]==r[0]+M-1
            o.append(r[1]);c.append(r[4]);v.append(0 if r[11]=="ASTER" else 1)
        assert len(c)==N;marksBy[sym]=(o,c);venues[sym]=v
    def bar(sym,t,field):
        i=(t-START)//M
        assert 0<=i<N and t==START+i*M
        return marksBy[sym][field][i]
    def venue(sym,t):return ("ASTER","BINANCE")[venues[sym][(t-START)//M]]
    for t,r in by.items():
        x=r["exit"];sig=r["signal"];sym=sig["symbol"]
        assert sig["dataCutoffTs"]==r["decisionTs"]-H and sig["referenceTs"]==r["decisionTs"]
        if "entryPrice" in x:
            assert x["modelEntryTs"]==t and x["entryPrice"]==bar(sym,t,0) and r["entryVenue"]==venue(sym,t)
        for f in r["fundingEvents"]:
            assert f["markProxy"]==bar(sym,f["markTs"],1) and f["venue"]==venue(sym,f["markTs"])
            assert f["sourceTs"]>t and f["sourceTs"]<(x.get("exitTs") or x.get("observedThrough"))
            assert math.isclose(f["cashflowPerUnit"],-sig["side"]*f["rate"]*f["markProxy"],rel_tol=1e-12,abs_tol=1e-12)
    out.mkdir(parents=True,exist_ok=True)
    results=[]
    for bps in (10,30):
      for sizing in ("FIXED_INITIAL","CURRENT_EQUITY"):
        cash=equity=peak=10000.;dd=0.;latched=False;unknown=False;pos=None;lastKnownTs=START;lastKnownEquity=equity;unknownReason=None;firstDDCrossing=None;maxGross=0.
        ledger=[];admission=[];marks=[];fundEvents=[];fee=bps/20000.
        def obs(e,t):
            nonlocal peak,dd,latched,lastKnownTs,lastKnownEquity,firstDDCrossing
            peak=max(peak,e);dd=max(dd,1-e/peak)
            if not latched and dd>.3+1e-12:firstDDCrossing=t;latched=True
            lastKnownTs=t;lastKnownEquity=e
        for t in range(START,END+M,M):
            if pos:
                r=pos["r"];x=r["exit"];sig=r["signal"];sym=sig["symbol"];q=pos["qty"]
                for f in pos["fund"].get(t,[]):
                    amount=q*f["cashflowPerUnit"];cash+=amount;pos["fundAmount"]+=amount;fundEvents.append({"decisionTs":r["decisionTs"],**f,"amount":amount})
                if x.get("exitTs")==t:
                    pnl=sig["side"]*q*(x["exitPrice"]-x["entryPrice"]);xf=q*x["exitPrice"]*fee;cash+=pnl-xf
                    ledger.append({"decisionTs":r["decisionTs"],"entryTs":x["modelEntryTs"],"exitTs":t,"symbol":sym,"family":sig["family"],"side":sig["side"],"entryPrice":x["entryPrice"],"exitPrice":x["exitPrice"],"reason":x["reason"],"quantity":q,"requestedGross":sig["requestedGross"],"entryVenue":r["entryVenue"],"exitVenue":r["exitVenue"],"holdingSourceSwitches":r["holdingSourceSwitches"],"entryFee":pos["entryFee"],"exitFee":xf,"funding":pos["fundAmount"],"netPnl":pnl-pos["entryFee"]-xf+pos["fundAmount"],"capitalLockMs":t-x["modelEntryTs"],"modelOnly":True})
                    pos=None
                elif t>x.get("observedThrough",END):
                    unknown=True
                    if unknownReason is None:unknownReason={"decisionTs":r["decisionTs"],"symbol":sym,"status":x["status"],"firstUnknownTs":t,"observedThrough":x["observedThrough"]}
            if not unknown:
                equity=cash+(pos["r"]["signal"]["side"]*pos["qty"]*(bar(pos["r"]["signal"]["symbol"],t-M,1)-pos["r"]["exit"]["entryPrice"]) if pos else 0.)
                obs(equity,t)
            r=by.get(t)
            if r:
                x=r["exit"];sig=r["signal"];reason="MODEL_ENTER"
                if pos:reason="ONE_SLOT_OCCUPIED" if not unknown else "UNRESOLVED_POSITION_LATCH"
                elif unknown:reason="UNRESOLVED_MARK_LATCH"
                elif latched:reason="DD30_LATCHED"
                elif "entryPrice" not in x:reason=x["status"]
                elif equity<=0:reason="NO_CAPITAL"
                else:
                    notional=sig["requestedGross"]*(10000 if sizing=="FIXED_INITIAL" else equity);ef=notional*fee
                    if equity-ef<=0 or notional/(equity-ef)>3+1e-12:reason="CRYPTO_GROSS_CAP"
                    else:
                        fund=collections.defaultdict(list)
                        for f in r["fundingEvents"]:fund[f["atMs"]].append(f)
                        pos={"r":r,"qty":notional/x["entryPrice"],"entryFee":ef,"fund":fund,"fundAmount":0.};cash-=ef;equity-=ef;obs(equity,t)
                admission.append({"decisionTs":r["decisionTs"],"ts":t,"symbol":sig["symbol"],"reason":reason,"requestedGross":sig["requestedGross"],"entryVenue":r["entryVenue"]})
            gross=None if unknown else (pos["qty"]*(pos["r"]["exit"]["entryPrice"] if t==pos["r"]["exit"]["modelEntryTs"] else bar(pos["r"]["signal"]["symbol"],t-M,1))/equity if pos and equity>0 else (0. if not pos else None))
            if gross is not None:maxGross=max(maxGross,gross)
            marks.append({"ts":t,"equity":None if unknown else equity,"cash":cash,"dd":None if unknown else 1-equity/peak,"gross":gross,"position":None if not pos else pos["r"]["decisionTs"],"ddLatched":latched})
        assert len(admission)==459 and len(marks)==105121
        assert len(ledger)+int(pos is not None)==sum(a["reason"]=="MODEL_ENTER" for a in admission)
        closed=collections.Counter(x["entryVenue"] for x in ledger)
        summary={"bps":bps,"sizing":sizing,"entered":sum(a["reason"]=="MODEL_ENTER" for a in admission),"closed":len(ledger),"wins":sum(r["netPnl"]>0 for r in ledger),"closedByEntryVenue":dict(closed),"terminalMarkedEquity":None if unknown else equity,"lastKnownEquity":lastKnownEquity,"lastKnownTs":lastKnownTs,"maxObservedDdPct":100*dd,"maxObservedGross":maxGross,"ddLatched":latched,"firstDDCrossing":firstDDCrossing,"unresolved":unknown,"unresolvedReason":unknownReason,"terminalOpen":None if not pos else pos["r"]["decisionTs"],"admissionCounts":dict(collections.Counter(a["reason"] for a in admission)),"closedNetPnl":sum(r["netPnl"] for r in ledger),"fundingCashflow":sum(f["amount"] for f in fundEvents)}
        results.append(summary);name=f"T05-{bps}-{sizing}.json.gz";gz(out/name,{"summary":summary,"ledger":ledger,"admission":admission,"marks":marks,"fundEvents":fundEvents})
        print("MIXED_WALLET",json.dumps(summary,allow_nan=False),flush=True)
    report={"schema":"gpt01-q102-aster-first-reference-wallet/v1","periodUtc":[START,END],"inputManifestSha256":sha(manifestRaw),"exitSummarySha256":sha(sr),"exitTapeSha256":sha(er),"markInputPins":inputPins,"candidateCount":459,"results":results,"ledgerPins":{p.name:sha(p.read_bytes()) for p in sorted(out.glob("T05-*.json.gz"))},"orderAuthority":False,"fullNativeBt":False,"venueFillCertified":False,"limitations":["Standalone one-slot reference accounting, original native requested gross, entry cap 3x, DD30 new-entry latch and no forced liquidation. No shared wallet or actual venue fills.","Funding uses matched-source public events already recorded by the independent exit model. Boundary rates excluded; not signed account funding. Mark-to-market is previous completed M5 close.","If the frozen modeled exit is unresolved, future equity is unknown and subsequent entries are blocked. No fake full-year return; lastKnownEquity is NOT a terminal-year equity when unresolved.","Binance fallback is hypothetical reference exposure only; no ASTER fill is inferred. No optimization or strategy modification."]}
    (out/"T05-wallet-summary.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8",newline="\n")
if __name__=="__main__":main(*map(Path,sys.argv[1:]))
