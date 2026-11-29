"""Replay the source-generated synthetic tapes with the previous diagnostic wallet."""
import sys,json,hashlib,importlib.util
from pathlib import Path
here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("gpt02_wallet",here/"gpt02-secondary-wallet.py")
wallet=importlib.util.module_from_spec(spec);spec.loader.exec_module(wallet)
src,out=map(Path,sys.argv[1:3]);out.mkdir(exist_ok=False)
manifest=json.loads((src/"manifest.json").read_text(encoding="utf-8"))
report={"schema":"gpt02-gpt01-aligned-wallet/v1","orderAuthority":False,"officialFillsProven":False,"fullNativeSevenRunnerBt":False,"syntheticOnly":True,"scope":"IDLE,FET,HYPE only; no external positions or pending; model precedence FET,HYPE,IDLE; HYPE 1.5x ceiling; not official sizing; no synthetic funding as GPT01; HYPE tick .001 assumed; FET frozen 24h exit; no peer preemptions","results":[],"inputManifestSha256":wallet.sha(src/"manifest.json"),"walletSourceSha256":wallet.sha(here/"gpt02-secondary-wallet.py")}
for row in manifest["manifest"]:
    p=src/row["file"];assert wallet.sha(p)==row["sha256"]
    x=json.loads(p.read_text(encoding="utf-8"));assert x["orderAuthority"] is False
    wallet.START=x["start"];wallet.END=x["end"]
    bars={s:{int(b[0]):tuple(b[1:]) for b in series} for s,series in x["bars"].items()}
    for bps in (10,30):
        for sizing in ("simple","compound"):
            folder=out/(x["regime"]+f"-{bps}-{sizing}");folder.mkdir()
            result=wallet.replay(x["candidates"],bars,wallet.RUNNERS,bps,sizing,folder,terminal_mark=True,runner_dd_only=True)
            assert sum(sum(d.values()) for d in result["counts"].values())==len(x["candidates"])
            result.update(regime=x["regime"],seed=x["seed"],candidateCount=len(x["candidates"]),observationCount=len(x["observations"]))
            report["results"].append(result)
            print(json.dumps({k:v for k,v in result.items() if k not in ("outputs","counts")}),flush=True)
(out/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
