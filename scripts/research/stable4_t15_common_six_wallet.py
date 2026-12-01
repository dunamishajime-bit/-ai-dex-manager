"""Aligned six-crypto-runner wallet, V52 identical-price control only. No venue authority."""
import inspect,json,gzip,pathlib,sys,collections,math
import stable4_t15_aligned_bull_wallet as old
import stable4_t15_shared_partial_wallet as base
from stable4_t16_annual_handoff_audit import sha,START,END,M,H,P3
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","SQUEEZE","REVERSAL")
def extra(root,regime,obj,load,cand):
    shared=root.parent
    pa=obj("gpt03",P3+f"p91-common-{regime}-audit.json")
    qa=obj("gpt03",P3+f"q102-common-{regime}-audit.json")
    for a in (pa,qa):
        assert a["commonManifestSha256"]==sha((root/"aligned-manifest.json").read_bytes())
        assert a["seed"]==202611272401 and a["start"]==START and a["end"]==END and not a["orderAuthority"]
        assert a["prehistoryManifestSha256"]==sha((shared/"synthetic-common-prehistory-v1/prehistory-manifest.json").read_bytes())
    pr=shared/"p91-common-replay-v1"/regime
    p=pr/"T04-candidates-and-exits.json.gz";raw=p.read_bytes()
    assert sha(raw)==next(f["sha256"] for f in pa["files"] if f["name"]==p.name)
    x=json.loads(gzip.decompress(raw));assert not x["orderAuthority"] and len(x["decisions"])==8760 and len(x["models"])==pa["candidateCount"]
    for m in x["models"]:
        o=m["review"];xs=m["exits"];t=m["entryTs"];status=m["status"];ep=m["entryPrice"]
        assert not m["funding"] and all(t<z["ts"]<END for z in xs)
        completed=status=="MODELED_EXIT_NOT_FILL"
        if completed:assert math.isclose(sum(z["fraction"] for z in xs),1.,abs_tol=1e-9)
        reason=None if ep is not None and (completed or status=="PERIOD_END_OPEN") else status
        cand.append(dict(id="PENGU:"+m["id"],runner="PENGU",symbol=o["symbol"],route=o["route"],side="LONG" if o["side"]==1 else "SHORT",entryTs=t,requestedGross=1.,entryPrice=ep,exitTs=xs[-1]["ts"] if completed else None,exitPrice=xs[-1]["price"] if completed else None,exitReason=xs[-1]["reason"] if completed else status,entryFilter=reason,fundingEvents=[],partialExits=xs,cooldownUntilTs=m["cooldownUntilTs"],hardStop=m["hardStop"]))
    qr=shared/"q102-common-replay-v1";dirs=list(qr.glob(f"{regime}.json.{regime}.*.monthly"));assert len(dirs)==1
    seen=[];qc=0
    for f in sorted((f for f in qa["files"] if f["role"]=="decision"),key=lambda f:f["name"]):
        raw=(dirs[0]/f["name"]).read_bytes();assert sha(raw)==f["sha256"]
        for z in json.loads(raw)["records"]:
            seen.append(z["decisionTs"])
            if not z.get("signal") or not z.get("exit"):continue
            o=z["signal"];e=z["exit"];assert o["side"] in (1,-1);qc+=1
            t=z["decisionTs"]+M;ep=e.get("entryPrice");xt=e.get("exitTs");status=e["status"]
            reason=None if ep is not None and (xt is not None or status=="STUDY_END_OPEN_POSITION") else status
            if ep is not None:assert e["modelEntryTs"]==t
            cand.append(dict(id=f"Q102:{o['symbol']}:{t}",runner="Q102",symbol=o["symbol"],route=o.get("variant") or o["family"],side="LONG" if o["side"]==1 else "SHORT",entryTs=t,requestedGross=o["requestedGross"],entryPrice=ep,exitTs=xt,exitPrice=e.get("exitPrice"),exitReason=e.get("reason",status),entryFilter=reason,fundingEvents=[]))
    assert seen==list(range(START,END,H)) and qc==qa["candidateCount"]
    v=obj("gpt02","docs/research/gpt02-secondary-20261129/v52-annual-synthetic-summary.json")
    assert v["sharedManifestSha256"]==pa["commonManifestSha256"]
    z=next(z for z in v["results"] if z["regime"]==regime and z["control"])
    assert z["entries"]==0 and z["closed"]==0
    return {"PENGU":pa["candidateCount"],"Q102":qc,"V52ControlDecisions":z["decisionCount"],"V52ControlEntries":0,"PENGUaudit":pa["files"],"Q102audit":qa["files"]}
def run(regime,out):
    src=inspect.getsource(old.main)
    src=src.replace("BULL",regime).replace("aligned-bull","aligned-"+regime.lower())
    def p(a,b):
        nonlocal src
        assert src.count(a)==1,(a,src.count(a));src=src.replace(a,b)
    p('    for c in cand:\n','    receipt=extra(root,"'+regime+'",obj,load,cand)\n    for c in cand:\n')
    p('    ns=dict(vars(prev));exec(compile(source,"aligned_annual_replay","exec"),ns)','''    # Additional six-runner lifecycle patches; explicit separate scenario.
    patch('last_r21={};last_short={};last_idle={}','last_r21={};last_short={};last_idle={};pengu_cool=0;pengu_quarantine={};pengu_hold=0;pengu_index=1.;pengu_peak=1.')
    patch('if p["exitTs"]==t:',"""if p["runner"]=="PENGU":
                    for z in p["partialExits"]:
                        if z["ts"]!=t:continue
                        q=min(p["qty"],p["originalQty"]*z["fraction"])
                        gain=p["sign"]*q*(z["price"]-p["entryPrice"]);xf=q*z["price"]*fee
                        cash+=gain-xf;net["PENGU"]+=gain-xf;fee_total+=xf
                        p["partialPnl"]+=gain;p["partialFees"]+=xf;p["qty"]-=q
                    if p["qty"]<=p["originalQty"]*1e-9:
                        profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]
                        trades.append({"id":id,"runner":"PENGU","symbol":p["symbol"],"entryTs":p["entryTs"],"exitTs":t,"entryPrice":p["entryPrice"],"exitPrice":p["exitPrice"],"qty":p["originalQty"],"entryFee":p["entryFee"],"exitFee":p["partialFees"],"funding":0.,"netPnl":profit,"exitReason":p["exitReason"]})
                        pengu_cool=p["cooldownUntilTs"]
                        if p["hardStop"]:pengu_quarantine[p["route"]]=t+60*H
                        assert 1+profit/p["basis"]>0
                        pengu_index*=1+profit/p["basis"];pengu_peak=max(pengu_peak,pengu_index)
                        if pengu_index/pengu_peak-1<=-.17:pengu_hold=max(pengu_hold,t+72*H)
                        del active[id]
                    continue
                if p["exitTs"]==t:""")
    patch('r in ("FET","HYPE")','r in ("FET","HYPE","PENGU","Q102")')
    patch('if reason is None and r=="FET" and t<fet_until:',"""if reason is None and r=="PENGU":
                    if t-M-H<pengu_cool:reason="PENGU_COOLDOWN"
                    elif t<pengu_quarantine.get(c["route"],0):reason="PENGU_ROUTE_QUARANTINED"
                    elif t<pengu_hold:reason="PENGU_REALIZED_DD_HOLD"
                if reason is None and r=="FET" and t<fet_until:""")
    patch('p["runner"] in ("V4","FET")','p["runner"] in ("V4","FET","PENGU","Q102")')
    patch('entryFee=f,funded=0.,fi=0)','entryFee=f,funded=0.,fi=0,originalQty=qty,partialPnl=0.,partialFees=0.,basis=eq)')
    patch('sum(p["entryFee"] for p in active.values())','sum(p["entryFee"]-p["partialPnl"]+p["partialFees"] for p in active.values())')
    ns=dict(vars(prev));ns["RUNNERS"]=("PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(source,"aligned_six_replay","exec"),ns)''')
    p('report["results"].append(r)','report["results"].append(r)')
    # Replace old report scope before serialization.
    p('    for bps in (10,30):','    report.update(schema="stable4-t15-common-six-wallet/v1",scope=["PENGU","V4","Q102","FET","HYPE","IDLE"],excluded=["V52_ACTIVE_BASIS_OVERLAY"],commonReceipt=receipt,limitations=["Six crypto sleeves, V52 identical-price control zero entries; V52 active basis overlay not integrated. Not full native seven-runner BT.","PENGU strict fixed 1x, partial quantity exits and native cooldown/quarantine/realized DD model. Q102 delayed M5 entries, one slot, sampled native screen parity. Unresolved model inputs explicitly blocked.","V4 rank hold, no virtual preemption; IDLE all-or-none; HYPE modeled 1.5x ceiling; FET 24h. Runner DD30 only, account DD monitored. Diagnostic daily 7.5% hold, no forced close. Fee-net compound, fixed initial unchanged. Synthetic funding zero."])\n    for bps in (10,30):')
    ns=dict(vars(old));ns["extra"]=extra
    exec(compile(src,"aligned_six_driver","exec"),ns);ns["main"](out)
if __name__=="__main__":run(sys.argv[1],pathlib.Path(sys.argv[2]))
