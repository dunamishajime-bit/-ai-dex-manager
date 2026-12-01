"""Annual aligned BULL wallet diagnostic; explicit missing peers, no live authority."""
import collections,gzip,json,math,pathlib,sys,inspect
import numpy as np
import stable4_t15_shared_partial_wallet as prev
from stable4_t16_annual_handoff_audit import git,sha,START,END,M,H,BRANCHES,P1,P3
def main(out):
    out.mkdir(exist_ok=False)
    refs={k:git("rev-parse","origin/"+b).decode().strip() for k,b in BRANCHES.items()}
    pins={}
    def blob(k,p):
        b=git("show",refs[k]+":"+p);pins[k+"/"+p]=sha(b);return b
    def obj(k,p):return json.loads(blob(k,p))
    def gz(k,p):return json.loads(gzip.decompress(blob(k,p)))
    path="docs/research/gpt02-secondary-20261129/"
    manifest=obj("gpt03",P3+"synthetic-gpt01-gpt02-aligned-manifest.json")
    root=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129"/"gpt03"/"synthetic-gpt01-gpt02-aligned-v2"
    assert sha((root/"aligned-manifest.json").read_bytes())==pins["gpt03/"+P3+"synthetic-gpt01-gpt02-aligned-manifest.json"]
    assert (manifest["start"],manifest["end"],manifest["seed"])==(START,END,202611272401)
    scenario=obj("gpt01",P1+"v4-synthetic/BULL-202611272401/scenario.json")
    assert scenario["scenario"]["generatorSha256"]==manifest["generatorSha256"]
    assert scenario["scenario"]["seed"]==manifest["seed"]
    # Peer numeric parity receipt for original 14 V4 symbols; secondary tape checksums linked to same BTC digest.
    a=obj("gpt03",P3+"three-way-synthetic-market-audit.json")
    b=next(z for z in a["regimes"] if z["regime"]=="BULL")
    assert b["gpt01ExactSymbols"]==14 and b["gpt02ExactSymbols"]==8
    sec=obj("gpt02",path+"aligned-synthetic-handoff/manifest.json")
    file=next(z for z in sec["files"] if z["file"]=="BULL-candidates.jsonl.gz")
    markmanifest=obj("gpt02",path+"gpt01-aligned-market-manifest.json")
    assert next(z for z in markmanifest["files"] if z["regime"]=="BULL")["sha256"]==b["gpt02FileSha256"]
    assert next(z for z in markmanifest["files"] if z["regime"]=="BULL")["btcM5ArraySha256"]==file["btcM5ArraySha256"]
    raw=blob("gpt02",path+"aligned-synthetic-handoff/"+file["file"]);assert sha(raw)==file["gzipSha256"]
    decoded=gzip.decompress(raw);assert sha(decoded)==file["decodedSha256"]
    cand=[json.loads(z) for z in decoded.splitlines()];assert len(cand)==file["rows"]
    v=gz("gpt01",P1+"v4-synthetic/BULL-202611272401/exit/T03-independent-model-exits.json.gz")
    assert not v["orderAuthority"]
    bars={};marketpins={};base=manifest["dataStart"]
    bysym={r["path"].split("/")[-1].removesuffix(".json.gz")+"USDT":r for r in manifest["results"] if r["case"]=="BULL"}
    def load(s):
        if s not in bars:
            r=bysym[s];p=next(z for z in r["series"] if z["venue"]=="ASTER" and z["interval"]=="5m")
            f=root/p["path"];assert sha(f.read_bytes())==p["sha256"]
            d=np.load(f,allow_pickle=False);assert d.shape==(108000,10) and int(d[0,0])==base
            assert np.all(d[:,0]==np.arange(base,END,M))
            bars[s]=d;marketpins[p["path"]]=p["sha256"]
        return bars[s]
    fix=0;late=0
    for m in v["models"]:
        c=m["candidate"];s=c["symbol"];t=m["entryTs"];d=load(s)
        f=None if m["entryPrice"] is not None else m["reason"]
        if f:late+=1
        ep=m["entryPrice"]
        if ep is not None:assert math.isclose(ep,float(d[(t-base)//M,1]),rel_tol=1e-12),(s,t,ep,d[(t-base)//M,1])
        xp=m["exitPrice"];xt=m["exitTs"]
        if c["route"].startswith("R21_") and m["reason"]=="TIME" and xt is not None:
            proper=float(d[(xt-base)//M,1]);fix+=proper!=xp;xp=proper
        cand.append(dict(id=m["key"],runner="V4",symbol=s,side=c["effectiveSide"],route=c["route"],family=c["family"],rank=c["rank"],entryTs=t,requestedGross=c["requestedGross"],entryFilter=f,entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason=m["reason"],fundingEvents=m["funding"]))
    for c in cand:
        s=c["symbol"];d=load(s);t=c["entryTs"]
        assert START<=t<END and not c["fundingEvents"]
        c.setdefault("rank",999);c.setdefault("family",c["runner"])
        if c["entryPrice"] is not None:assert math.isclose(c["entryPrice"],float(d[(t-base)//M,1]),rel_tol=1e-12),(c["id"],c["entryPrice"],d[(t-base)//M,1])
        if c["exitTs"] is not None and c["exitTs"]>=END:
            c["exitTs"]=None;c["exitPrice"]=None;c["exitReason"]="PERIOD_END_OPEN"
    # Reuse reviewed four-sleeve engine with explicit, isolated changes; never mutate original.
    source=inspect.getsource(prev.replay)
    def patch(old,new):
        nonlocal source
        assert source.count(old)==1,(old,source.count(old));source=source.replace(old,new)
    patch("market_start=start-8*24*H","market_start=start-10*24*H")
    patch('assert start<=c["entryTs"]<last_entry and c["entryTs"]<c["exitTs"]<end','assert start<=c["entryTs"]<last_entry and (c["exitTs"] is None or c["entryTs"]<c["exitTs"]<end)')
    patch("last_r21={};last_idle={}","last_r21={};last_short={};last_idle={}")
    patch('if p["runner"]=="V4":last_r21[p["symbol"]]=t','if p["runner"]=="V4" and p["route"].startswith("R21_"):last_r21[p["symbol"]]=t\n                    if p["runner"]=="V4" and p["exitReason"]=="V4_SHORT_INITIAL_ADVERSE_CANDIDATE":last_short[p["symbol"]]=t')
    patch('PRIORITY[c["runner"]],c["symbol"]','PRIORITY[c["runner"]],c["rank"],c["symbol"]')
    patch('idle_batch_checked=False;idle_batch_block=False','idle_batch_checked=False;idle_batch_block=False;v4_rank_hold=False')
    patch('if reason is None and (dd>.30+1e-12 or ddr[r]>.30+1e-12):reason="CUMULATIVE_DD30"','if r=="V4" and v4_rank_hold:reason="HIGHER_RANK_ADMISSION_HOLD"\n                if reason is None and ddr[r]>.30+1e-12:reason="RUNNER_CUMULATIVE_DD30"')
    # Account DD monitored, not a separate latch in this user-requested runner-DD model.
    patch('ddr[c["runner"]],dd)','ddr[c["runner"]],0)')
    patch('if reason is None and any(p["symbol"]==sym for p in active.values()):reason="SAME_SYMBOL_ACTIVE"','if reason is None and any(p["symbol"]==sym and (r!="V4" or p["runner"]!="V4" or p["side"]!=c["side"]) for p in active.values()):reason="SYMBOL_OWNERSHIP_OR_PREEMPT_REQUIRED"')
    patch('if reason is None and r!="IDLE" and any(p["runner"]==r for p in active.values()):reason="RUNNER_SLOT_BUSY"','if reason is None and r in ("FET","HYPE") and any(p["runner"]==r for p in active.values()):reason="RUNNER_SLOT_BUSY"\n                if reason is None and r=="V4" and c["route"].startswith("R21_") and any(p["route"].startswith("R21_") for p in active.values()):reason="R21_SINGLE_SLOT"\n                if reason is None and r=="V4" and c["family"].startswith("RECOVERY_") and sum(p["route"]==c["route"] for p in active.values())>=16:reason="RECOVERY_ROUTE_SLOT"')
    patch('if reason is None and r=="V4" and t<last_r21.get(sym,-10**18)+12*H:reason="R21_COOLDOWN_12H"','if reason is None and r=="V4" and c["route"].startswith("R21_") and t<last_r21.get(sym,-10**18)+12*H:reason="R21_COOLDOWN_12H"\n                if reason is None and r=="V4" and c["side"]=="SHORT" and t<last_short.get(sym,-10**18)+12*H:reason="V4_SHORT_COOLDOWN"')
    patch('counts[(r,reason)]+=1','if r=="V4" and reason!="MODEL_ADMITTED":v4_rank_hold=True\n                counts[(r,reason)]+=1')
    patch('assert not active and sum(counts.values())==len(x["candidates"])','assert sum(counts.values())==len(x["candidates"])')
    patch('==len(trades)\n    assert abs(cash-initial-sum(t["netPnl"] for t in trades))','==len(trades)+len(active)\n    assert abs(cash-initial-sum(t["netPnl"] for t in trades)+sum(p["entryFee"] for p in active.values()))')
    patch('"closed":len(trades),"wins"','"closed":len(trades),"terminalOpen":len(active),"terminalCash":cash,"terminalOpenIds":sorted(active),"wins"')
    ns=dict(vars(prev));exec(compile(source,"aligned_annual_replay","exec"),ns)
    tape=dict(regime="BULL",period=[START,END,END],candidates=cand)
    (out/"candidate-tape.json.gz").write_bytes(gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0))
    report=dict(schema="stable4-t15-aligned-bull-partial-wallet/v1",orderAuthority=False,fullSevenRunnerBt=False,sourceCommits=refs,seed=manifest["seed"],period=[START,END],warmupDays=10,scope=["V4","FET","HYPE","IDLE"],excluded=["PENGU","Q102","V52"],candidateCounts=dict(collections.Counter(c["runner"] for c in cand)),inputPins=pins,marketPins=marketpins,r21TimePriceCorrections=fix,lateV4=late,candidateTapeSha256=sha((out/"candidate-tape.json.gz").read_bytes()),results=[],limitations=["Four-sleeve counterfactual, not all-account BT. Missing peers intentionally disabled, not inferred flat.","PENGU and Q102 current standalone artificial tapes use different generators; V52 native L2 unavailable.","V4 ranked hold, same-side same-owner legs, R21 one slot, cooldown; no modeled preemption. HYPE ceiling 1.5x assumption, FET 24h. Immediate model fills; no external pending.","Runner cumulative DD30 only; account DD monitored. Diagnostic 7.5% daily equity entry hold; no forced closing. No synthetic funding. Terminal open marked, not force-closed. Entry fee-net sizing for compound; fixed initial unchanged."])
    for bps in (10,30):
        for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
            r=ns["replay"](tape,bars,bps,mode,out/f"BULL-{bps}-{mode}")
            report["results"].append(r)
            print(bps,mode,r["finalEquity"],r["maxDd"],r["closed"],r["terminalOpen"],r["entryGrossBreaches"],flush=True)
    (out/"summary.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("ALIGNED_BULL_COMPLETE",report["candidateCounts"],fix,late,flush=True)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
