"""Isolated counterfactual for the V52 early-close calendar defect.
No adoption, production modification or live order capability.
"""
import importlib.util,json,hashlib,sys,datetime as dt
from pathlib import Path
p=Path(__file__).with_name("gpt02-v52-annual-synthetic.py")
spec=importlib.util.spec_from_file_location("v52_offline",p)
v=importlib.util.module_from_spec(spec);sys.modules[spec.name]=v;spec.loader.exec_module(v)
shared,baseline,out=map(Path,sys.argv[1:4]);out.mkdir(exist_ok=False)
raw=(shared/"aligned-manifest.json").read_bytes();m=json.loads(raw)
original=json.loads((baseline/"summary.json").read_text())
assert original["sharedManifestSha256"]==v.sha(raw)
ns,risk,yahoo=v.load_methods()
before={(r["regime"],r["feeBps"],r["sizing"]):r for r in original["results"] if not r["control"]}
assert len(before)==24
def rows(p):return [json.loads(x) for x in p.read_text(encoding="utf8").splitlines()]
def carries(ts):
    return [t for t in ts if v.local(t["entryTs"]).date()!=v.local(t["exitTs"]).date()]
result={"schema":"gpt02-v52-early-close-counterfactual/v1","orderAuthority":False,"productionModified":False,"adopted":False,"sourceSha":v.BASE,"sourcePins":v.pins,"sharedManifestSha256":v.sha(raw),"baselineSummarySha256":v.sha((baseline/"summary.json").read_bytes()),"policy":"2025-11-28 and 2025-12-24 only; 13:00 ET reference close, research-only 12:30 ET exit cutoff and no new entry at/after cutoff. Existing native exit logic evaluated first. No actual fill guarantee.","limitations":original["limitations"],"results":[]}
for reg in m["regimes"]:
    a,r,ip=v.load_case(shared,m,reg)
    overlay=v.make_overlay(a,reg)
    for bps in (10,30):
        for sizing in ("simple","compound"):
            name=f"{reg}-BASIS_STRESS-{bps}-{sizing}"
            old=before[(reg,bps,sizing)]
            folder=out/name
            new=v.replay(ns,risk,yahoo,a,r,overlay,reg,bps,sizing,folder,False,early_close_guard=True)
            d=rows(folder/"decisions.jsonl");tr=rows(folder/"trades.jsonl");mtm=rows(folder/"mtm.jsonl");term=rows(folder/"terminal.jsonl")
            oldtr=rows(baseline/name/"trades.jsonl");oldcarry=carries(oldtr);newcarry=carries(tr)
            assert len(d)==old["decisionCount"]==new["decisionCount"]==1002
            assert new["entries"]==len(tr)+len(term)
            assert abs(new["terminal"]-10000-sum(t["netPnl"] for t in tr)-sum(t["sign"]*t["qty"]*(t["mark"]-t["entryPrice"])-t["entryFee"] for t in term))<1e-6
            assert abs(mtm[-1]["equity"]-new["terminal"])<1e-6
            for filename,digest in new["files"].items():assert v.sha((folder/filename).read_bytes())==digest
            for t in tr:
                en,ex=v.local(t["entryTs"]),v.local(t["exitTs"])
                if en.date().isoformat() in {"2025-11-28","2025-12-24"}:
                    assert en.time()<dt.time(12,30) and ex.date()==en.date() and ex.time()<=dt.time(12,30),t
            for t in term:assert v.local(t["entryTs"]).date().isoformat() not in {"2025-11-28","2025-12-24"}
            row={"regime":reg,"feeBps":bps,"sizing":sizing,"beforeTerminal":old["terminal"],"beforeMaxDd":old["maxDd"],"beforeCrossSessionTrades":len(oldcarry),"afterCrossSessionTrades":len(newcarry),"earlyCloseExits":new["exitReasons"].get("EARLY_CLOSE_1230_RESEARCH",0),"blockedLateEntries":new["decisionReasons"].get("EARLY_CLOSE_ENTRY_CUTOFF_RESEARCH",0),"after":new}
            result["results"].append(row)
            print(json.dumps({k:x for k,x in row.items() if k!="after"}|{"afterTerminal":new["terminal"],"afterMaxDd":new["maxDd"]}),flush=True)
(out/"summary.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf8")
assert len(result["results"])==24
print("24/24 annual counterfactual cases, 120 file digests and early-close exit invariants verified",flush=True)
