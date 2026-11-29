"""Portable synthetic observations/candidates only. All price/MTM tapes remain hash-pinned on owner PC."""
import sys,json,gzip,hashlib
from pathlib import Path
src,wallet,out=map(Path,sys.argv[1:4]);out.mkdir(exist_ok=False)
def sha(b):return hashlib.sha256(b).hexdigest()
m=json.loads((src/"manifest.json").read_text());w=json.loads((wallet/"summary.json").read_text())
assert len(m["manifest"])==6 and len(w["results"])==24
report={"schema":"gpt02-aligned-synthetic-handoff/v1","orderAuthority":False,"fullNativeSevenRunnerBt":False,"start":m["start"],"end":m["end"],"seed":m["seed"],"warmupDays":10,"fundingPolicy":"SYNTHETIC_NO_FUNDING_BY_DESIGN","files":[],"walletFiles":[]}
for row in m["manifest"]:
    raw=(src/row["file"]).read_bytes();assert sha(raw)==row["sha256"]
    x=json.loads(raw);assert x["regime"]==row["file"][:-5] and x["start"]==m["start"] and x["end"]==m["end"]
    assert len(x["observations"])==54020 and len(x["candidates"])==row["candidates"]
    reg=x["regime"]
    for key in ("observations","candidates"):
        data=("".join(json.dumps(y,separators=(",",":"),allow_nan=False)+"\n" for y in x[key])).encode()
        z=gzip.compress(data,compresslevel=6,mtime=0);name=f"{reg}-{key}.jsonl.gz";(out/name).write_bytes(z)
        report["files"].append({"file":name,"rows":len(x[key]),"gzipSha256":sha(z),"decodedSha256":sha(data),"sourceTapeSha256":row["sha256"],"btcM5ArraySha256":row["btcM5ArraySha256"]})
    for result in [r for r in w["results"] if r["regime"]==reg]:
        d=wallet/f"{reg}-{result['feeBps']}-{result['sizing']}"
        for name,pin in result["outputs"].items():
            p=d/name;assert sha(p.read_bytes())==pin
            report["walletFiles"].append({"relativePath":str(p.relative_to(wallet)).replace("\\","/"),"sha256":pin})
report["counts"]={"observations":sum(r["rows"] for r in report["files"] if "observations" in r["file"]),"candidates":sum(r["rows"] for r in report["files"] if "candidates" in r["file"])}
assert report["counts"]=={"observations":324120,"candidates":16107}
(out/"manifest.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
print(json.dumps({"counts":report["counts"],"files":len(report["files"]),"walletFilesVerified":len(report["walletFiles"])}))
