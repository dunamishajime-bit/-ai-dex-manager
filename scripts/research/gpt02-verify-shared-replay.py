"""Verify GPT03-input rerun byte identity against GPT02 previous aligned tapes."""
import hashlib,json,sys
from pathlib import Path
old,new,inputs,out=map(Path,sys.argv[1:5])
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
a=json.loads((old/"manifest.json").read_text());b=json.loads((new/"manifest.json").read_text())
im=json.loads((inputs/"manifest.json").read_text())
assert a==b and len(a["manifest"])==6
rows=[]
for x in b["manifest"]:
    f=x["file"];d=sha(new/f);old_digest=sha(old/f)
    assert d==old_digest==x["sha256"]
    rows.append({"file":f,"sha256":d,"candidates":x["candidates"],"observations":x["observations"]})
assert sum(x["candidates"] for x in rows)==16107 and sum(x["observations"] for x in rows)==324120
out.write_text(json.dumps({"schema":"gpt02-gpt03-shared-replay-proof/v1","orderAuthority":False,"sourceManifestSha256":im["sourceManifestSha256"],"sharedInputManifestSha256":sha(inputs/"manifest.json"),"previousOutputManifestSha256":sha(old/"manifest.json"),"newOutputManifestSha256":sha(new/"manifest.json"),"byteExactOutputCount":len(rows),"walletRecalculationRequired":False,"walletReason":"Same candidates, observations and mark tapes byte-for-byte; previous diagnostic wallet code and input digest remain bound.","rows":rows},indent=2),encoding="utf8")
print("6/6 complete native model candidate, observation and M5 mark tapes byte-identical")
