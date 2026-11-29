"""Independent ledger digest, cash and chronology audit of V52 synthetic model."""
import hashlib,json,sys,math
from pathlib import Path
from collections import Counter
root,out=map(Path,sys.argv[1:3])
s=json.loads((root/"summary.json").read_text())
assert len(s["results"])==30
assert len({(r["regime"],r["control"],r["feeBps"],r["sizing"]) for r in s["results"]})==30
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):return [json.loads(l) for l in p.read_text(encoding="utf8").splitlines() if l.strip()]
audit=[];n=0
for r in s["results"]:
    d=root/(r["regime"]+("-CONTROL" if r["control"] else "-BASIS_STRESS")+f"-{r['feeBps']}-{r['sizing']}")
    for p,h in r["files"].items():
        assert sha(d/p)==h,(d,p)
        n+=1
    decisions=rows(d/"decisions.jsonl");trades=rows(d/"trades.jsonl");marks=rows(d/"mtm.jsonl");term=rows(d/"terminal.jsonl");daily=rows(d/"daily-loss.jsonl")
    assert len(decisions)==r["decisionCount"]==1002 and len(marks)==19506
    assert len(term)==r["terminalOpen"] and len(trades)==r["closed"] and len(daily)==r["dailyTrips"]
    assert all(marks[i]["at"]<marks[i+1]["at"] for i in range(len(marks)-1))
    assert all(1759276800000<=m["at"]<1790812800000 for m in marks)
    assert all(0<=m["positions"]<=2 for m in marks)
    entries=[x for x in decisions if x["reason"]=="MODELED_MAKER_ENTRY"]
    assert len(entries)==r["entries"]==len(trades)+len(term)
    assert len({(t["slot"],t["entryTs"]) for t in trades+term})==len(entries)
    assert {(t["slot"],t["entryTs"]) for t in trades+term}=={(x["slot"],x["at"]) for x in entries}
    assert all(t["entryTs"]<=t["exitTs"]<1790812800000 for t in trades)
    assert all(abs(t["netPnl"]-(t["sign"]*t["qty"]*(t["exitPrice"]-t["entryPrice"])-t["entryFee"]-t["exitFee"]))<1e-7 for t in trades)
    terminal=10000+sum(t["netPnl"] for t in trades)+sum(t["sign"]*t["qty"]*(t["mark"]-t["entryPrice"])-t["entryFee"] for t in term)
    assert abs(terminal-r["terminal"])<1e-6 and abs(marks[-1]["equity"]-terminal)<1e-6
    assert abs(sum(t["entryFee"]+t["exitFee"] for t in trades)+sum(t["entryFee"] for t in term)-r["fees"])<1e-6
    assert sum(t["netPnl"]>0 for t in trades)==r["wins"]
    peak=10000.;dd=0.;worst=None;prev=None
    for m in marks:
        peak=max(peak,m["equity"])
        cur=1-m["equity"]/peak
        if cur>dd:
            dd=cur;worst={"at":m["at"],"equity":m["equity"],"peak":peak,"previousAt":prev["at"] if prev else None,"previousEquity":prev["equity"] if prev else None,"gapMinutes":(m["at"]-prev["at"])/60000 if prev else None}
        prev=m
    # Source model records pre- and post-admission/exit marks within each clock;
    # public M5 ledger shows post state only, therefore independent max <= recorded.
    assert dd<=r["maxDd"]+1e-10
    assert abs(max(m["stockGross"] for m in marks)-r["maximumObservedGross"])<1e-10
    if r["control"]:assert not entries and not trades and terminal==10000
    holds={x["latch"]["utcDay"] for x in daily}
    assert all(x["latch"]["tripped"] and not x["latch"]["failClosed"] for x in daily)
    # No new entries on/after a recorded daily-loss latch within that UTC day.
    assert not any(d["at"]<=e["at"]<(d["at"]//86400000+1)*86400000 for d in daily for e in entries)
    audit.append({"regime":r["regime"],"control":r["control"],"feeBps":r["feeBps"],"sizing":r["sizing"],"entryCount":len(entries),"tradeCount":len(trades),"postMarkDd":dd,"recordedDd":r["maxDd"],"worstPostMark":worst,"grossDriftAboveStock4":sum(m["stockGross"]>4+1e-9 for m in marks),"grossDriftAboveTotal4P25":sum(m["stockGross"]>4.25+1e-9 for m in marks),"dailyTrips":len(daily),"closedRoutes":dict(Counter(t["slot"] for t in trades)),"exitReasons":dict(Counter(t["exitReason"] for t in trades))})
    print(r["regime"],r["control"],r["feeBps"],r["sizing"],"PASS",flush=True)
out.write_text(json.dumps({"schema":"gpt02-v52-annual-synthetic-audit/v1","orderAuthority":False,"inputSummarySha256":sha(root/"summary.json"),"filesVerified":n,"caseCount":len(audit),"decisionRows":sum(x["decisionCount"] for x in s["results"]),"mtmRows":19506*len(audit),"controlCases":sum(x["control"] for x in audit),"results":audit},indent=2),encoding="utf8")
print("verified",n,"files")
