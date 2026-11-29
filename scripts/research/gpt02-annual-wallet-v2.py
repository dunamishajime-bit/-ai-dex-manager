"""Re-run the archived historical secondary candidates under runner-only DD.
Explicit diagnostic, NOT native seven-runner BT or execution permission.
"""
import importlib.util,json,sys
from pathlib import Path
from collections import Counter
here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("wallet",here/"gpt02-secondary-wallet.py")
w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)
root,evidence,out=map(Path,sys.argv[1:4])
out.mkdir(exist_ok=False)
cs,bars,pins=w.prepare(root,evidence)
assert len(cs)==887
assert len({c["id"] for c in cs})==len(cs)
assert all(w.START<=c["entryTs"]<w.END for c in cs)
after=[c["id"] for c in cs if c["exitTs"]>=w.END]
for c in cs:
    c["fundingEvents"]=[e for e in c["fundingEvents"] if c["entryTs"]<e["atMs"]<min(c["exitTs"],w.END)]
report={"schema":"gpt02-annual-wallet-diagnostic/v2","sourceSha":"41a7674285f6db85714d7030beac9c7c458655ff","orderAuthority":False,"officialFillsProven":False,"fullNativeSevenRunnerBt":False,"periodUtc":["2025-10-01T00:00:00Z","2026-10-01T00:00:00Z"],"initialJpy":10000,"candidateCount":len(cs),"candidateExitAtOrAfterEnd":after,"inputSha256":pins,"walletSourceSha256":w.sha(here/"gpt02-secondary-wallet.py"),"limitations":["Only archived candidates; no complete peer state, no external pending or actual preemption; HYPE 1.5x upper-bound scenario; FET native 24h hold.","Per-runner maximum contribution DD30 latch; portfolio DD measured but not an admission stop. Synthetic 7.5% daily common equity hold retained as separate diagnostic assumption, not signed daily loss parity.","M5 close MTM and historical public funding H1 mark proxy. Terminal position not forced closed; funding outside period excluded. IDLE 51 retained candidates missing current TAO gate remain blocked.","Not official fees, fills or funding; no V52 or other core runners included."],"results":[]}
for scope in [(r,) for r in w.RUNNERS]+[w.RUNNERS]:
    for bps in (10,30):
        for sizing in ("simple","compound"):
            d=out/("-".join(scope)+f"-{bps}-{sizing}");d.mkdir()
            r=w.replay(cs,bars,scope,bps,sizing,d,terminal_mark=True,runner_dd_only=True)
            assert sum(sum(x.values()) for x in r["counts"].values())==sum(x["runner"] in scope for x in cs)
            with (d/"mtm.jsonl").open() as f:
                first=json.loads(next(f));last=first
                for line in f:last=json.loads(line)
            assert first["atMs"]==w.START and last["atMs"]==w.END
            assert abs(last["equity"]-r["terminal"])<1e-7
            report["results"].append(r)
            print(json.dumps({k:v for k,v in r.items() if k not in ("outputs","counts")}),flush=True)
(out/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
