"""Explicit three-sleeve/standalone historical price model. No orders or live authority.
Absent peers are a declared counterfactual, never a claim of complete account coverage.
"""
import sys,json,gzip,hashlib,math
from pathlib import Path
from collections import defaultdict,Counter
M=300000; H=3600000
START=1759276800000; END=1790812800000
RUNNERS=("IDLE","FET","HYPE")
ROOT=EVIDENCE=None
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def lines(p):return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
def prepare(root,evidence):
    candidates=[];pins={};bars={}
    for r in RUNNERS:
        p=evidence/r/"candidates.jsonl"; q=evidence/"funding-v1"/f"{r}-funding.jsonl"
        pins[str(p)]=sha(p);pins[str(q)]=sha(q)
        raw=lines(p); funded=lines(q)
        assert len(raw)==len(funded)
        for x,f in zip(raw,funded):
            assert x["entryTs"]==f["entryTs"] and x["symbol"]==f["symbol"]
            assert f["status"]=="PUBLIC_RATE_MODEL"
            if r=="IDLE":
                requested=x["requestedGross"]; reason=None if x["r26"]["retained"] else x["r26"]["reason"]
                if reason is None and x["latestGate"].get("retained") is not True: reason="R26_CURRENT_HISTORY_UNKNOWN"
            elif r=="FET":requested=x["requestedGross"];reason=None
            else:requested=1.5;reason=None # ceiling scenario, not certified quantity
            candidates.append(dict(f,id=f'{r}:{x["symbol"]}:{x["entryTs"]}',route=x["route"],requestedGross=requested,entryFilter=reason))
    for sym in sorted({x["symbol"] for x in candidates}):
        d={}
        for part,date in (("prefix","20250924-20260803"),("suffix","20260803-20261001")):
            p=root/("aster-public-v3-5m-"+part)/f"{sym}-5m-{date}.jsonl.gz";pins[str(p)]=sha(p)
            with gzip.open(p,"rt",encoding="utf-8") as f:
                for l in f:
                    x=json.loads(l);t=int(x[0]);v=tuple(float(x[i]) for i in (1,2,3,4))
                    assert t%M==0 and int(x[6])==t+M-1 and all(math.isfinite(z) and z>0 for z in v) and v[2]<=min(v[0],v[3])<=max(v[0],v[3])<=v[1]
                    if t in d:assert d[t]==v
                    d[t]=v
        bars[sym]=d
    return candidates,bars,pins
def replay(candidates,bars,scope,bps,sizing,out,*,terminal_mark=False,runner_dd_only=False):
    chosen=[x for x in candidates if x["runner"] in scope]
    by=defaultdict(list); clocks=set(range(START,END+1,M))
    for x in chosen:
        by[x["entryTs"]].append(x)
        if x["exitTs"] is not None and (not terminal_mark or x["exitTs"]<END):clocks.add(x["exitTs"])
        clocks.update(z["atMs"] for z in x["fundingEvents"])
    active={};last_idle={};fet_until=0; cash=10000.;fee=0.;fund=0.;prev=10000.;peak=prev;maxdd=0.
    net={r:0. for r in scope};previous_net=net.copy();index={r:1. for r in scope};rpeak=index.copy();rdd={r:0. for r in scope}
    records=[];trades=[];counts=Counter();gross_max=0.;day=None;daily_base=10000.;daily_block=False
    rate=bps/20000
    def mark(p,t):
        b=bars[p["symbol"]].get((t//M-1)*M)
        if not b:raise ValueError("M5_MARK_GAP:"+p["symbol"]+":"+str(t))
        return b[3]
    def snapshot(t):
        mtm=net.copy();notional=0.
        for p in active.values():
            price=p["entryPrice"] if p["entryTs"]==t else mark(p,t)
            mtm[p["runner"]]+=p["sign"]*(price-p["entryPrice"])*p["qty"]
            notional+=price*p["qty"]
        equity=10000+sum(mtm.values())
        assert equity>0 and abs(equity-(cash+sum(mtm[r]-net[r] for r in scope)))<1e-6*max(1,equity)
        return equity,mtm,notional
    def advance(eq,mtm):
        nonlocal prev,previous_net,peak,maxdd
        for r in scope:
            factor=1+(mtm[r]-previous_net[r])/prev
            if factor<=0:raise ValueError("NONPOSITIVE_RUNNER_INDEX")
            index[r]*=factor;rpeak[r]=max(rpeak[r],index[r]);rdd[r]=max(rdd[r],1-index[r]/rpeak[r])
        peak=max(peak,eq);maxdd=max(maxdd,1-eq/peak);prev=eq;previous_net=mtm.copy()
    with (out/"mtm.jsonl").open("x",encoding="utf-8") as trace:
        for t in sorted(clocks):
            # At exact model exit time the gap-aware proxy is already known. Funding clocks are raw.
            for ident,p in list(active.items()):
                for z in p["fundingEvents"]:
                    if z["atMs"]==t:
                        a=z["cashflowPerUnit"]*p["qty"];cash+=a;net[p["runner"]]+=a;fund+=a;p["funded"]+=a
                if p["exitTs"]==t and (not terminal_mark or t<END):
                    gross=p["sign"]*(p["exitPrice"]-p["entryPrice"])*p["qty"];f=p["exitPrice"]*p["qty"]*rate
                    cash+=gross-f;net[p["runner"]]+=gross-f;fee+=f
                    trades.append(dict(id=ident,runner=p["runner"],symbol=p["symbol"],entryTs=p["entryTs"],exitTs=t,entryPrice=p["entryPrice"],exitPrice=p["exitPrice"],qty=p["qty"],allocatedGross=p["allocatedGross"],entryFee=p["entryFee"],exitFee=f,funding=p["funded"],netPnl=gross-f-p["entryFee"]+p["funded"]))
                    if p["runner"]=="FET":fet_until=t+24*H
                    del active[ident]
            eq,mtm,used=snapshot(t);advance(eq,mtm)
            if day!=t//(24*H):day=t//(24*H);daily_base=eq;daily_block=False
            if eq<daily_base*.925:daily_block=True
            batch=by.get(t,[])
            # Declared diagnostic precedence FET -> HYPE -> IDLE. No actual peer scheduler inferred.
            batch=sorted(batch,key=lambda x:({"FET":0,"HYPE":1,"IDLE":2}[x["runner"]],x["symbol"]))
            preeq=eq;basis=10000. if sizing=="simple" else eq
            accepted_fet=False;idle_batch_checked=False;idle_batch_block=False
            for x in batch:
                r=x["runner"];sym=x["symbol"];reason=x["entryFilter"];target=x["requestedGross"]
                eq,mtm,used=snapshot(t);available=max(0.,min(3*eq-used,4.25*eq-used))
                if reason is None and ((not runner_dd_only and maxdd>.30+1e-12) or rdd[r]>.30+1e-12):reason="CUMULATIVE_DD30"
                if reason is None and daily_block:reason="MODEL_DAILY_7P5_HOLD"
                if reason is None and any(p["symbol"]==sym for p in active.values()):reason="SAME_SYMBOL_ACTIVE"
                if reason is None and r=="FET" and t<fet_until:reason="FET_POST_EXIT_COOLDOWN_24H"
                if reason is None and r=="FET":
                    target=min(target,available/basis,available/(eq if eq else 1))
                    if target*basis<.05*eq:reason="FET_RESIDUAL_BELOW_MINIMUM"
                if reason is None and r=="IDLE":
                    if any(p["runner"]=="FET" for p in active.values()) or accepted_fet:reason="BASELINE_OPEN_OR_ACCEPTED"
                    elif any(p["runner"]=="HYPE" for p in active.values()):reason="NON_BASELINE_SIDECAR_EXPOSURE"
                    elif t-last_idle.get(sym,-10**18)<12*H:reason="IDLE_PER_SYMBOL_COOLDOWN_ACTIVE"
                    else:
                        if not idle_batch_checked:
                            idle_batch_checked=True
                            req=sum(y["requestedGross"]*basis for y in batch if y["runner"]=="IDLE" and not y["entryFilter"] and t-last_idle.get(y["symbol"],-10**18)>=12*H and not any(p["symbol"]==y["symbol"] for p in active.values()))
                            idle_batch_block=req>available+1e-9
                        if idle_batch_block:reason="IDLE_MULTI_SIGNAL_CAPACITY_AMBIGUOUS"
                notional=target*basis
                # Fee-aware cap at entry. No simulated partial fill or borrowing.
                if reason is None and (notional<=0 or used+notional>3*(eq-notional*rate)+1e-9 or used+notional>4.25*(eq-notional*rate)+1e-9):reason="MODEL_GROSS_CAP"
                if reason is None and r=="HYPE" and notional>1.5*(eq-notional*rate)+1e-9:
                    notional=min(notional,1.5*eq/(1+1.5*rate))
                if reason is None:
                    qty=notional/x["entryPrice"];f=notional*rate;cash-=f;net[r]-=f;fee+=f
                    active[x["id"]]=dict(x,qty=qty,sign=1 if x["side"]=="LONG" else -1,allocatedGross=notional/eq,entryFee=f,funded=0.)
                    if r=="IDLE":last_idle[sym]=t
                    if r=="FET":accepted_fet=True
                    reason="MODEL_ADMITTED"
                counts[(r,reason)]+=1
                records.append(dict(id=x["id"],atMs=t,runner=r,symbol=sym,reason=reason,modelEquity=eq,availableNotional=available,requestedGross=x["requestedGross"],pendingAssumption="INSTANT_MODEL_FILL_NO_EXTERNAL_PENDING"))
            eq,mtm,used=snapshot(t);advance(eq,mtm);gross_max=max(gross_max,used/eq)
            trace.write(json.dumps(dict(atMs=t,equity=eq,cryptoGross=used/eq,stockGross=0,totalGross=used/eq,maxDd=maxdd,runnerMtm=mtm,runnerContributionMaxDd=rdd,positions=len(active)),separators=(",",":"))+"\n")
    if not terminal_mark:assert not active
    terminal_positions=[dict(id=p["id"],runner=p["runner"],entryTs=p["entryTs"],qty=p["qty"],entryPrice=p["entryPrice"],mark=mark(p,END),exitTs=None) for p in active.values()]
    if terminal_mark:(out/"terminal-positions.json").write_text(json.dumps(terminal_positions,indent=2),encoding="utf-8")
    for name,data in (("decisions",records),("trades",trades)):
        (out/(name+".jsonl")).write_text("".join(json.dumps(x,separators=(",",":"))+"\n" for x in data),encoding="utf-8")
    return dict(terminalOpen=len(terminal_positions),scope=scope,feeBps=bps,sizing=sizing,terminal=prev,maxDd=maxdd,runnerMaxDd=rdd,maxObservedGross=gross_max,fees=fee,funding=fund,trades=len(trades),wins=sum(t["netPnl"]>0 for t in trades),counts={r:{reason:n for (rr,reason),n in counts.items() if rr==r} for r in scope},outputs={p.name:sha(p) for p in out.iterdir() if p.is_file()})
def main():
    root,evidence,out=map(Path,sys.argv[1:4]);out.mkdir(parents=True,exist_ok=False)
    candidates,bars,pins=prepare(root,evidence)
    report=dict(schema="gpt02-secondary-wallet-diagnostic/v1",orderAuthority=False,officialFillsProven=False,fullNativeSevenRunnerBt=False,initialJpy=10000,scopeAssumptions=["Explicit counterfactual: excluded runners inactive, not evidence that they were flat.","HYPE requests 1.5x ceiling model; not certified sizing.","No external pending, immediate model fill, FET-HYPE-IDLE ordering, no live preemption, no verified margin or minimum USD order notional.","M5 close mark proxy; funding strict interior with raw timestamps. DD30 sticky account and per-sleeve contribution; 7.5% modeled daily equity hold, not official settled daily risk parity.","R26 latest-history unknown retained events blocked. Simple sizing fixed initial balance, subject to modeled gross caps. Fees split equally between legs. Gross cap checked at entry, drift recorded not liquidated."],results=[],inputSha256=pins)
    for scope in [(r,) for r in RUNNERS]+[RUNNERS]:
        for bps in (10,30):
            for sizing in ("simple","compound"):
                folder=out/("-".join(scope)+f"-{bps}-{sizing}");folder.mkdir()
                result=replay(candidates,bars,scope,bps,sizing,folder);report["results"].append(result)
                print(json.dumps({k:v for k,v in result.items() if k!="outputs"}),flush=True)
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
if __name__=="__main__":main()
