"""Verify all artifacts in an annual diagnostic wallet output directory."""
import hashlib,json,sys
from pathlib import Path
p=Path(sys.argv[1])
m=json.loads((p/"summary.json").read_text(encoding="utf8"))
assert m["schema"]=="gpt02-annual-wallet-diagnostic/v2" and len(m["results"])==16
n=0
for r in m["results"]:
    d=p/("-".join(r["scope"])+f"-{r['feeBps']}-{r['sizing']}")
    for f,h in r["outputs"].items():
        assert hashlib.sha256((d/f).read_bytes()).hexdigest()==h,(d,f)
        n+=1
print("verified files",n,"post-period candidate exits",m["candidateExitAtOrAfterEnd"])
