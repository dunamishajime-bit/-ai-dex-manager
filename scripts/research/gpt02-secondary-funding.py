"""Orderless historical candidate funding and mark ledger; no account admission."""
import json, gzip, hashlib, sys, math
from pathlib import Path
from bisect import bisect_left,bisect_right
from collections import Counter
root, evidence, out=map(Path,sys.argv[1:4])
out.mkdir(parents=True,exist_ok=False)
M=300000
H=3600000
pins={}
def read(p):
    b=p.read_bytes();pins[str(p)]=hashlib.sha256(b).hexdigest();return b
def rows(p):
    b=read(p)
    if p.suffix==".gz": b=gzip.decompress(b)
    return [json.loads(l) for l in b.decode("utf-8").splitlines() if l.strip()]
manifest=json.loads(read(root/"aster-funding-historical-manifest.json"))
cache={}
def source(sym):
    if sym not in cache:
        f=json.loads(read(root/"aster-public-funding"/f"{sym}-20251001-20261001.json"))
        f=sorted((int(x["fundingTime"]),float(x["fundingRate"])) for x in f if x["symbol"]==sym)
        times=[x[0] for x in f]
        if len(set(times))!=len(times) or not all(math.isfinite(x[1]) for x in f): raise ValueError("INVALID_FUNDING")
        m=manifest["symbols"][sym]
        assert len(f)==m["n"] and times[0]==m["firstFundingTimeMs"] and times[-1]==m["lastFundingTimeMs"]
        h1=rows(root/"aster-public-v3-h1"/f"{sym}-1h-20250924-20261001.jsonl.gz")
        h={int(x[0]):x for x in h1}
        assert len(h)==len(h1)
        cache[sym]=(f,times,h)
    return cache[sym]
def funding(sym,t,e,ep,side):
    f,times,h=source(sym)
    if t<times[0] or e>times[-1]+H*8: raise ValueError("FUNDING_COVERAGE_BOUNDARY")
    events=[]
    for at,rate in f[bisect_right(times,t):bisect_left(times,e)]:
        # Last completely closed H1; never use an in-progress hour's eventual close.
        bt=(at//H-1)*H
        b=h.get(bt)
        if not b or int(b[6])>=at or float(b[4])<=0: raise ValueError("CAUSAL_FUNDING_MARK_MISSING")
        mark=float(b[4]);signed=(1 if side=="SHORT" else -1)*rate*mark
        events.append({"atMs":at,"rate":rate,"markProxy":mark,"markOpenTs":bt,"cashflowPerUnit":signed,"returnOnEntryNotional":signed/ep})
    return events
summary={"schema":"gpt02-secondary-funding/v1","orderAuthority":False,"officialFundingProven":False,"walletBtComplete":False,"coverage":"PUBLIC_RATE_ARCHIVE_COUNT_AND_ENDPOINTS_MATCH_MANIFEST_NOT_VENUE_PAYMENT_PARITY","boundary":"strict entry < funding < exit; raw funding clock retained","mark":"last completed H1 close; no fallback to fabricated price","runners":{}}
for runner in ("IDLE","FET","HYPE"):
    inputs=rows(evidence/"FET"/"candidates.jsonl") if runner=="FET" else rows(evidence/"M5-exits-v2"/f"{runner}-m5-exits.jsonl")
    counts=Counter();results=[]
    for x in inputs:
        sym=x["symbol"];t=x["entryTs"];side="SHORT" if runner=="IDLE" else "LONG"
        if runner=="FET":
            ep=x.get("modelEntryOpen");y=x["modelExit"];e=y.get("ts");xp=y.get("price")
        else:
            y=x["model"];ep=y.get("entryPrice");e=y.get("exitTs");xp=y.get("exitPrice")
        r={"runner":runner,"id":x.get("id",t),"symbol":sym,"entryTs":t,"exitTs":e,"retained":x.get("retained",True),"side":side,"entryPrice":ep,"exitPrice":xp,"officialFill":None,"accountAdmission":"DEFERRED"}
        try:
            if not ep or not e or not xp:raise ValueError("EXIT_UNAVAILABLE")
            events=funding(sym,t,e,ep,side)
            cash=sum(z["cashflowPerUnit"] for z in events)
            gross=(xp-ep)*(1 if side=="LONG" else -1)
            r.update(fundingEvents=events,fundingCashPerUnit=cash,holdingMs=e-t,grossPnlPerUnit=gross,feeModels={str(bps):{"entryFeePerUnit":ep*bps/20000,"exitFeePerUnit":xp*bps/20000,"netReturnOnEntryNotional":(gross+cash-(ep+xp)*bps/20000)/ep} for bps in (10,30)},status="PUBLIC_RATE_MODEL")
            counts["coveredCandidates"]+=1;counts["fundingEvents"]+=len(events)
        except (ValueError,KeyError,AssertionError) as ex:
            r.update(status="BLOCKED_MISSING_OR_INVALID",reason=str(ex));counts["blockedCandidates"]+=1
        results.append(r)
    target=out/f"{runner}-funding.jsonl"
    payload="".join(json.dumps(x,separators=(",",":"),allow_nan=False)+"\n" for x in results).encode()
    target.write_bytes(payload)
    summary["runners"][runner]={"candidateCount":len(inputs),"counts":dict(counts),"sha256":hashlib.sha256(payload).hexdigest()}
summary["inputSha256"]=pins
(out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
print(json.dumps(summary))
