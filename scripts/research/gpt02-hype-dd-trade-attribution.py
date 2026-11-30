"""HYPE-specific attribution of sealed GPT04 overdue diagnostic.
No trading, sizing changes, or actual fill assertion.
"""
import gzip,hashlib,json,math,subprocess,sys
from pathlib import Path
P="afe677cf8656dcfe338b1769117762f69c3c4458"
M=300000
def blob(n):return subprocess.check_output(["git","show",P+":docs/research/"+n])
def sha(b):return hashlib.sha256(b).hexdigest()
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-7)
def rows(p):return [json.loads(l) for l in gzip.decompress(p.read_bytes()).splitlines()]
raw=blob("STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json")
r=json.loads(raw)
ar=blob("STABLE4_T13_OVERDUE_GROSS_FEE_ATTRIBUTION_20261130.json")
audit=json.loads(ar);assert sha(raw)==audit["sourceReportSha256"]
assert not r["overdueAdopted"] and not r["orderAuthority"]
root=Path.home()/"disdex-t14-annual-q102-overdue-joint-20261130"
cases=[]
for z in r["results"]:
    key=f'{z["variant"]}-{z["bps"]}-{z["mode"]}'
    d=root/key
    for n,h in z["ledgerSha256"].items():assert sha((d/n).read_bytes())==h
    trades=[t for t in rows(d/"trades.jsonl.gz") if t["runner"]=="HYPE"]
    dec=[t for t in rows(d/"decisions.jsonl.gz") if t["runner"]=="HYPE"]
    admitted={t["id"]:t for t in dec if t["reason"]=="MODEL_ADMITTED"}
    assert len(dec)==27 and len(trades)==len(admitted)
    tradeids={t["id"] for t in trades};assert tradeids==set(admitted)
    assert len(trades)==audit["arms"][key]["byRunner"]["HYPE"]["closed"]
    mt=rows(d/"mtm.jsonl.gz");assert len(mt)==105121
    pos={}
    idx=peak=1.;peakrow=mt[0];maximum=0.;worst=None;cross=None;prev=mt[0]
    for i,x in enumerate(mt):
        t=x["atMs"];assert t==mt[0]["atMs"]+i*M
        delta=x["runnerMtm"]["HYPE"]-prev["runnerMtm"]["HYPE"]
        factor=1+delta/prev["equity"];assert factor>0
        idx*=factor
        if idx>peak:peak=idx;peakrow=x
        dd=max(0.,1-idx/peak)
        def event():return {"ts":t,"currentSampledDd":dd,"reportedMaximumDd":x["runnerMaxDd"]["HYPE"],"index":idx,"indexPeak":peak,"peakTs":peakrow["atMs"],"accountEquity":x["equity"],"previousAccountEquity":prev["equity"],"hypeMtm":x["runnerMtm"]["HYPE"],"hypeMtmDeltaFromPeak":x["runnerMtm"]["HYPE"]-peakrow["runnerMtm"]["HYPE"],"hypeMtmStepDelta":delta,"activeIds":[a for a in x["active"] if a in tradeids]}
        if dd>maximum:maximum=dd;worst=event()
        if cross is None and x["runnerMaxDd"]["HYPE"]>.30+1e-12:cross=event()
        for a in x["active"]:
            if a not in tradeids:continue
            q=pos.setdefault(a,{"firstTs":t,"lastTs":t,"minimumHypeMtm":x["runnerMtm"]["HYPE"],"maxSampledCurrentDd":dd})
            q["lastTs"]=t;q["minimumHypeMtm"]=min(q["minimumHypeMtm"],x["runnerMtm"]["HYPE"]);q["maxSampledCurrentDd"]=max(q["maxSampledCurrentDd"],dd)
        prev=x
    assert near(mt[-1]["runnerMaxDd"]["HYPE"],z["runnerMaxDd"]["HYPE"])
    assert abs(maximum-z["runnerMaxDd"]["HYPE"])<.001
    if cross:
        assert cross["ts"]==audit["arms"][key]["byRunner"]["HYPE"]["firstDdCrossing"]["ts"]
        assert not any(x["atMs"]>cross["ts"] for x in admitted.values())
    details=[]
    for t in trades:
        assert near(t["qty"]*t["entryPrice"],admitted[t["id"]]["notional"])
        assert near(t["netPnl"],t["qty"]*(t["exitPrice"]-t["entryPrice"])-t["entryFee"]-t["exitFee"]+t["funding"])
        assert admitted[t["id"]]["requestedGross"]==1.5
        i=(t["entryTs"]-mt[0]["atMs"])//M
        prevrow=mt[max(0,i-1)]
        details.append({**t,"requestedGross":1.5,"modeledNotional":t["qty"]*t["entryPrice"],"grossReturn":t["exitPrice"]/t["entryPrice"]-1,"netReturnOnNotional":t["netPnl"]/(t["qty"]*t["entryPrice"]),"notionalOverPreviousClockEquity":t["qty"]*t["entryPrice"]/prevrow["equity"],"holdingWindow":pos.get(t["id"])})
    assert near(sum(t["netPnl"] for t in trades),mt[-1]["runnerMtm"]["HYPE"])
    if cross and cross["activeIds"]:
        assert len(cross["activeIds"])==1
        t=next(t for t in trades if t["id"]==cross["activeIds"][0])
        assert t["entryTs"]<=cross["ts"]<t["exitTs"]
        before=mt[(t["entryTs"]-mt[0]["atMs"])//M-1]
        cross["activeTrade"]=t
        cross["positionMtmFromPreEntryClock"]=cross["hypeMtm"]-before["runnerMtm"]["HYPE"]
        cross["positionMtmReturnOnNotional"]=cross["positionMtmFromPreEntryClock"]/(t["qty"]*t["entryPrice"])
    cases.append({"case":key,"closed":len(trades),"wins":sum(t["netPnl"]>0 for t in trades),"netPnl":sum(t["netPnl"] for t in trades),"reportedMaximumDd":z["runnerMaxDd"]["HYPE"],"sampledMaximumDd":maximum,"firstCrossing":cross,"worstSampled":worst,"ddBlocked":sum(t["reason"]=="RUNNER_CUMULATIVE_DD30" for t in dec),"trades":details,"ledgerSha256":z["ledgerSha256"]})
    print(json.dumps({k:v for k,v in cases[-1].items() if k not in ("trades","ledgerSha256")}),flush=True)
out={"schema":"gpt02-hype-dd-trade-attribution/v1","peerCommit":P,"orderAuthority":False,"adopted":False,"fullNativeSevenRunnerBt":False,"peerReportSha256":sha(raw),"peerAttributionSha256":sha(ar),"cases":cases,"limits":["HYPE contribution index uses previous common-account equity, not standalone HYPE capital. End-of-clock reconstruction can differ from modeled event-step DD.","1.5 is the model requested Gross ceiling, not verified production sizing rule. Notional / previous clock equity is diagnostic and not entry-time gross proof.","Pre-entry-clock to crossing MTM includes fees, funding and mark movement; not actual mark-price stop trigger evidence. Actual order quantity and signed MTM remain unavailable."]}
with Path(sys.argv[1]).open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2,allow_nan=False);f.write("\n")
