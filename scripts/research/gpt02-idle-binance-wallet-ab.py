"""Separate IDLE TAO gap fallback counterfactual; no baseline modification.
Use the identical annual v2 wallet, original ASTER exits and funding.
"""
import importlib.util,sys,json,copy,math,hashlib
from pathlib import Path
here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("wallet",here/"gpt02-secondary-wallet.py")
w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)
root,evidence,out=map(Path,sys.argv[1:4])
repo=here.parents[1]/"docs/research/gpt02-secondary-20261129"
altp=repo/"IDLE-binance-tao-sensitivity.json"
alt=json.loads(altp.read_bytes())
assert not alt["adopted"] and not alt["orderAuthority"]
basep=evidence/"annual-wallet-v2/summary.json";base=json.loads(basep.read_bytes())
assert base["walletSourceSha256"]==w.sha(here/"gpt02-secondary-wallet.py")
cs,bars,pins=w.prepare(root,evidence)
assert len(cs)==887 and pins==base["inputSha256"]
for c in cs:c["fundingEvents"]=[e for e in c["fundingEvents"] if c["entryTs"]<e["atMs"]<min(c["exitTs"],w.END)]
lookup={(r["symbol"],r["entryTs"]):r for r in alt["rows"]}
changed=copy.deepcopy(cs);ids=set()
for c in changed:
    if c["runner"]!="IDLE":continue
    r=lookup[(c["symbol"],c["entryTs"])]
    if c["entryFilter"]=="R26_CURRENT_HISTORY_UNKNOWN" and r["archivedRetained"] and r["missingOnly"].get("retained") is True:
        c["entryFilter"]=None;ids.add(c["id"])
assert len(ids)==28
assert sum(a!=b for a,b in zip(cs,changed))==28
out.mkdir(exist_ok=False)
def stats(folder,result):
    for name,h in result["outputs"].items():assert w.sha(folder/name)==h
    decisions=w.lines(folder/"decisions.jsonl");trades=w.lines(folder/"trades.jsonl")
    assert len(trades)==result["trades"] and sum(x["netPnl"]>0 for x in trades)==result["wins"]
    assert sum(x["reason"]=="MODEL_ADMITTED" for x in decisions)==len(trades)+result["terminalOpen"]
    assert not result["terminalOpen"]
    assert math.isclose(10000+sum(x["netPnl"] for x in trades),result["terminal"],rel_tol=1e-9)
    prev=None;weighted=0;active=0;peak=10000;dd=0;rows=0
    with (folder/"mtm.jsonl").open() as f:
        for line in f:
            x=json.loads(line);rows+=1
            if prev:
                dt=x["atMs"]-prev["atMs"];assert dt>0
                weighted+=prev["cryptoGross"]*dt;active+=(prev["positions"]>0)*dt
            else:assert x["atMs"]==w.START
            peak=max(peak,x["equity"]);dd=max(dd,1-x["equity"]/peak)
            prev=x
    assert prev["atMs"]==w.END and math.isclose(prev["equity"],result["terminal"],rel_tol=1e-10)
    assert dd<=result["maxDd"]+1e-10
    return {"timeWeightedGross":weighted/(w.END-w.START),"activeFraction":active/(w.END-w.START),"mtmRows":rows,"recoveredAdmitted":sum(x["id"] in ids and x["reason"]=="MODEL_ADMITTED" for x in decisions),"recoveredClosedNetPnl":sum(x["netPnl"] for x in trades if x["id"] in ids),"admittedIds":sorted(x["id"] for x in decisions if x["reason"]=="MODEL_ADMITTED")}
report={"schema":"gpt02-idle-binance-wallet-ab/v1","orderAuthority":False,"adopted":False,"fullNativeSevenRunnerBt":False,"baselineSummarySha256":w.sha(basep),"fallbackSha256":w.sha(altp),"walletSourceSha256":base["walletSourceSha256"],"periodUtc":base["periodUtc"],"recoveredCandidates":sorted(ids),"cases":[],"limitations":["Only fixed archived candidate tapes, no new source discovery. Binance TAO fills missing feature windows; original ASTER candidate/exit prices and funding unchanged.","Standalone IDLE and three-sleeve IDLE/FET/HYPE modeled wallets, not seven-runner; other peers excluded by explicit counterfactual, HYPE cap 1.5 sizing scenario, no preemption, actual fills or external pending.","Preserve annual v2 runner DD30 and modeled daily hold; report gross time-weighted using post-event mark held until next mark. No source adoption."]}
for scope in [("IDLE",),w.RUNNERS]:
    for bps in (10,30):
        for sizing in ("simple","compound"):
            name="-".join(scope)+f"-{bps}-{sizing}"
            a=next(x for x in base["results"] if tuple(x["scope"])==scope and x["feeBps"]==bps and x["sizing"]==sizing)
            sa=stats(evidence/"annual-wallet-v2"/name,a)
            d=out/name;d.mkdir()
            b=w.replay(changed,bars,scope,bps,sizing,d,terminal_mark=True,runner_dd_only=True)
            sb=stats(d,b)
            assert sum(sum(v.values()) for v in b["counts"].values())==sum(x["runner"] in scope for x in changed)
            before=set(sa.pop("admittedIds"));after=set(sb.pop("admittedIds"))
            case={"scope":scope,"feeBps":bps,"sizing":sizing,"before":a,"after":b,"beforeStats":sa,"afterStats":sb,"newAdmittedIds":sorted(after-before),"removedAdmittedIds":sorted(before-after)}
            report["cases"].append(case)
            print(json.dumps({"scope":scope,"bps":bps,"sizing":sizing,"before":a["terminal"],"after":b["terminal"],"beforeDD":a["maxDd"],"afterDD":b["maxDd"],"beforeTrades":a["trades"],"afterTrades":b["trades"],"beforeWins":a["wins"],"afterWins":b["wins"],"beforeStats":sa,"afterStats":sb}),flush=True)
(out/"summary.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf8")
