"""T15 common-market four-sleeve diagnostic. Missing peers explicitly disabled, no live authority."""
from __future__ import annotations
import collections,csv,gzip,hashlib,json,math,pathlib,sys
from decimal import Decimal
import numpy as np
from stable4_t13_offline_admission import Exposure,project
M=300000;H=3600000;RUNNERS=("V4","FET","HYPE","IDLE")
PRIORITY={k:i for i,k in enumerate(RUNNERS)}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def replay(x,bars,fee_bps,mode,out):
    start,last_entry,end=x["period"];market_start=start-8*24*H
    initial=10000.;cash=initial;fee=fee_bps/20000.;active={};by=collections.defaultdict(list)
    for c in x["candidates"]:
        assert start<=c["entryTs"]<last_entry and c["entryTs"]<c["exitTs"]<end
        by[c["entryTs"]].append(c)
    assert len({c["id"] for c in x["candidates"]})==len(x["candidates"])
    net={r:0. for r in RUNNERS};prevnet=net.copy();idx={r:1. for r in RUNNERS};peakr=idx.copy();ddr=net.copy()
    prev=peak=initial;dd=0.;last_r21={};last_idle={};fet_until=0;daily=None;day_start=initial;daily_hold=False
    counts=collections.Counter();trades=[];decisions=[];entry_max=0.;mark_max=0.;mark_breaches=0;entry_breaches=0;fee_total=fund_total=0.
    def mark(p,t):return p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])
    def snapshot(t):
        pnl=net.copy();ex=[]
        for id,p in active.items():
            price=mark(p,t);pnl[p["runner"]]+=p["sign"]*p["qty"]*(price-p["entryPrice"])
            ex.append(Exposure(id,p["runner"],Decimal(str(p["qty"]*price)),"OPEN"))
        eq=initial+sum(pnl.values());assert eq>0 and math.isfinite(eq)
        assert abs(eq-cash-sum(pnl[r]-net[r] for r in RUNNERS))<1e-7*max(1,eq)
        return eq,pnl,ex
    def advance(eq,pnl):
        nonlocal prev,prevnet,peak,dd
        for r in RUNNERS:
            factor=1+(pnl[r]-prevnet[r])/prev;assert factor>0
            idx[r]*=factor;peakr[r]=max(peakr[r],idx[r]);ddr[r]=max(ddr[r],1-idx[r]/peakr[r])
        peak=max(peak,eq);dd=max(dd,1-eq/peak);prev=eq;prevnet=pnl.copy()
    def projection(c,eq,ex,n):
        return project(eq,ex,Exposure(c["id"],c["runner"],Decimal(str(n)),"PENDING",Decimal(str(n*fee))),ddr[c["runner"]],dd)
    out.mkdir(parents=True,exist_ok=False)
    with gzip.open(out/"mtm.jsonl.gz","wt",encoding="utf8",compresslevel=3) as trace:
        for t in range(start,end+1,M):
            for id,p in list(active.items()):
                while p["fi"]<len(p["fundingEvents"]) and p["fundingEvents"][p["fi"]]["atMs"]<=t:
                    z=p["fundingEvents"][p["fi"]];assert z["atMs"]==t
                    v=z["cashflowPerUnit"]*p["qty"];cash+=v;net[p["runner"]]+=v;fund_total+=v;p["funded"]+=v;p["fi"]+=1
                if p["exitTs"]==t:
                    assert p["fi"]==len(p["fundingEvents"])
                    gross=p["sign"]*p["qty"]*(p["exitPrice"]-p["entryPrice"]);f=p["qty"]*p["exitPrice"]*fee
                    cash+=gross-f;net[p["runner"]]+=gross-f;fee_total+=f
                    trades.append({"id":id,"runner":p["runner"],"symbol":p["symbol"],"entryTs":p["entryTs"],"exitTs":t,"entryPrice":p["entryPrice"],"exitPrice":p["exitPrice"],"qty":p["qty"],"entryFee":p["entryFee"],"exitFee":f,"funding":p["funded"],"netPnl":gross-f-p["entryFee"]+p["funded"],"exitReason":p["exitReason"]})
                    if p["runner"]=="V4":last_r21[p["symbol"]]=t
                    if p["runner"]=="FET":fet_until=t+24*H
                    del active[id]
            eq,pnl,ex=snapshot(t);advance(eq,pnl)
            if t//(24*H)!=daily:daily=t//(24*H);day_start=eq;daily_hold=False
            daily_hold=daily_hold or eq<day_start*.925
            batch=sorted(by.get(t,[]),key=lambda c:(PRIORITY[c["runner"]],c["symbol"],c["route"],c["id"]))
            idle_batch_checked=False;idle_batch_block=False
            for c in batch:
                r=c["runner"];sym=c["symbol"];reason=c["entryFilter"];eq,pnl,ex=snapshot(t)
                if reason is None and (dd>.30+1e-12 or ddr[r]>.30+1e-12):reason="CUMULATIVE_DD30"
                if reason is None and daily_hold:reason="MODEL_DAILY_7P5_HOLD"
                if reason is None and any(p["symbol"]==sym for p in active.values()):reason="SAME_SYMBOL_ACTIVE"
                if reason is None and r!="IDLE" and any(p["runner"]==r for p in active.values()):reason="RUNNER_SLOT_BUSY"
                if reason is None and r=="V4" and t<last_r21.get(sym,-10**18)+12*H:reason="R21_COOLDOWN_12H"
                if reason is None and r=="FET" and t<fet_until:reason="FET_COOLDOWN_24H"
                if reason is None and r=="HYPE" and any(p["runner"] in ("V4","FET") for p in active.values()):reason="HYPE_BASELINE_OPEN"
                if reason is None and r=="IDLE":
                    if any(p["runner"]!="IDLE" for p in active.values()):reason="IDLE_PEER_OPEN"
                    elif t<last_idle.get(sym,-10**18)+12*H:reason="IDLE_COOLDOWN_12H"
                    else:
                        if not idle_batch_checked:
                            idle_batch_checked=True
                            idle=[y for y in batch if y["runner"]=="IDLE" and not y["entryFilter"] and t>=last_idle.get(y["symbol"],-10**18)+12*H and not any(p["symbol"]==y["symbol"] for p in active.values())]
                            # Conservative common mark, simultaneous all-or-none capacity.
                            basis=initial if mode=="FIXED_INITIAL" else eq
                            nsum=sum(y["requestedGross"]*basis for y in idle)
                            used=sum(float(e.marked_notional) for e in ex)
                            idle_batch_block=used+nsum>3*(eq-nsum*fee)+1e-9
                        if idle_batch_block:reason="IDLE_MULTI_SIGNAL_CAPACITY_AMBIGUOUS"
                target=c["requestedGross"]
                n=target*initial if mode=="FIXED_INITIAL" else target*eq/(1+target*fee)*(1-1e-12)
                if reason is None and r=="FET":
                    used=sum(float(e.marked_notional) for e in ex)
                    n=min(n,max(0.,(3*eq-used)/(1+3*fee)))*(1-1e-12)
                    if n<.05*eq:reason="FET_RESIDUAL_BELOW_MINIMUM"
                if reason is None:
                    if n<=0:reason="NONPOSITIVE_NOTIONAL"
                    else:
                        p=projection(c,eq,ex,n)
                        if not p.allowed:reason="|".join(p.reasons)
                if reason is None:
                    f=n*fee;qty=n/c["entryPrice"];cash-=f;net[r]-=f;fee_total+=f
                    active[c["id"]]=dict(c,qty=qty,sign=1 if c["side"]=="LONG" else -1,entryFee=f,funded=0.,fi=0)
                    if r=="IDLE":last_idle[sym]=t
                    after,ap,ae=snapshot(t);advance(after,ap)
                    gross=sum(float(v.marked_notional) for v in ae)/after
                    entry_max=max(entry_max,gross);entry_breaches+=gross>3+1e-9;assert gross<=3+1e-9
                    reason="MODEL_ADMITTED"
                counts[(r,reason)]+=1
                decisions.append({"id":c["id"],"runner":r,"atMs":t,"reason":reason,"requestedGross":target,"notional":n if reason=="MODEL_ADMITTED" else None})
            eq,pnl,ex=snapshot(t);advance(eq,pnl);gross=sum(float(v.marked_notional) for v in ex)/eq
            mark_max=max(mark_max,gross);mark_breaches+=gross>3+1e-9
            trace.write(json.dumps({"atMs":t,"equity":eq,"cash":cash,"gross":gross,"dd":dd,"runnerMtm":pnl,"runnerMaxDd":ddr,"active":list(active)},separators=(",",":"))+"\n")
    assert not active and sum(counts.values())==len(x["candidates"])
    assert sum(v for (r,k),v in counts.items() if k=="MODEL_ADMITTED")==len(trades)
    assert abs(cash-initial-sum(t["netPnl"] for t in trades))<1e-7*max(1,cash)
    for name,data in (("decisions",decisions),("trades",trades)):
        with gzip.open(out/(name+".jsonl.gz"),"wt",encoding="utf8",compresslevel=3) as f:
            for r in data:f.write(json.dumps(r,separators=(",",":"))+"\n")
    return {"regime":x["regime"],"bps":fee_bps,"mode":mode,"finalEquity":prev,"maxDd":dd,"runnerMaxDd":ddr,"closed":len(trades),"wins":sum(t["netPnl"]>0 for t in trades),"entryGrossMax":entry_max,"entryGrossBreaches":entry_breaches,"markGrossMax":mark_max,"markGrossBreachRows":mark_breaches,"fees":fee_total,"funding":fund_total,"mtmRows":(end-start)//M+1,"counts":{r:{k:v for (rr,k),v in counts.items() if rr==r} for r in RUNNERS},"ledgerSha256":{p.name:sha(p) for p in sorted(out.iterdir())}}
def main():
    root,tapes,out=map(pathlib.Path,sys.argv[1:4]);out.mkdir(exist_ok=False)
    report={"schema":"stable4-t15-shared-partial-wallet/v1","orderAuthority":False,"fullSevenRunnerBt":False,"scope":["V4_R21_ONLY","FET","HYPE","IDLE"],"excluded":["V4_OTHER_ROUTES","PENGU","Q102","V52"],"syntheticOnly":True,"results":[],"inputs":{},"limitations":["Counterfactual four-sleeve wallet; missing peer runners disabled, not inferred flat in actual full model.","Native candidate and exit helpers; source priority V4,FET,HYPE,IDLE; modeled HYPE 1.5x, tick .001; FET 24h hold; no cross-runner preemption; immediate model fills no external pending.","Daily 7.5% modeled equity hold, not official crypto settled-risk parity. Fees on actual modeled fill notional, synthetic funding only. Entry cap checked, drift recorded, no forced liquidation.","270-day entry window with eight-day warmup and two-day exit tail. No annual/live claims."]}
    for regime in ("BULL","BEAR","RANGE","REVERSAL"):
        p=tapes/(regime+".json");x=json.loads(p.read_bytes());assert not x["fullSevenRunnerBt"] and not x["orderAuthority"]
        report["inputs"][regime]={"tapeSha256":sha(p),"candidateCount":len(x["candidates"]),"period":x["period"],"observations":x["observations"],"inputHashes":x["inputHashes"]}
        bars={}
        for sym in {c["symbol"] for c in x["candidates"]}:
            key=f"{regime}/ASTER/{sym}/5m.npy";f=root/key;assert sha(f)==x["inputHashes"][key];bars[sym]=np.load(f,allow_pickle=False)
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                r=replay(x,bars,bps,mode,out/f"{regime}-{bps}-{mode}");report["results"].append(r)
                print(regime,bps,mode,r["finalEquity"],r["maxDd"],r["closed"],r["wins"],r["entryGrossBreaches"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main()
