"""Read-only V52 source-calendar and public bar coverage audit; not native BT."""
import datetime as dt
import gzip
import hashlib
import json
import pathlib
import sys
from collections import Counter
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from disdex_us_equity_calendar import regular_us_equity_session, NEW_YORK

archive, ref, out = map(pathlib.Path, sys.argv[1:4])
out.mkdir(parents=True, exist_ok=False)
start = dt.datetime(2025,10,1,tzinfo=dt.timezone.utc)
end = dt.datetime(2026,10,1,tzinfo=dt.timezone.utc)
step = dt.timedelta(minutes=5)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
report = {"schema":"gpt02-v52-coverage/v1","orderAuthority":False,"nativeCandidateReplayComplete":False,"officialFillsProven":False,"calendar":"FROZEN_SOURCE_REGULAR_SESSION_NOT_EARLY_CLOSE_AWARE","periodUtc":[start.isoformat(),end.isoformat()],"missingRequiredInputs":["ASTER historical L2 snapshots","simultaneous executable reference quotes","V11 prior signal and spread/mid history","AMZN Yahoo gate history"],"binanceReferenceSha256":sha(ref),"symbols":[]}
for item in json.loads(ref.read_text(encoding="utf-8"))["items"]:
    sym = item["underlying"]
    p = archive / "V11_ASTER_5M_FULLPERIOD_20261111" / f"{sym}USDT-5m-20251001-20261001.jsonl.gz"
    raw = gzip.open(p,"rt",encoding="utf-8").read().splitlines()
    rows = [json.loads(line) for line in raw if line.strip()]
    by = {int(x[0]):x for x in rows}
    counts = Counter()
    t = start
    with (out / f"{sym}-coverage.jsonl").open("x",encoding="utf-8") as f:
        while t < end:
            ms = int(t.timestamp()*1000)
            x = by.get(ms)
            regular = regular_us_equity_session(t)
            bar = "MISSING" if x is None else ("ZERO_VOLUME" if float(x[5]) == 0 else "PRESENT")
            status = "MISSING_NATIVE_L2_AND_REFERENCE" if regular else "OUTSIDE_SOURCE_REGULAR_SESSION"
            counts[status] += 1
            counts[bar] += 1
            f.write(json.dumps({"symbol":sym,"utc":t.isoformat(),"ny":t.astimezone(NEW_YORK).isoformat(),"coverageGridOnly":True,"sourceRegularSession":regular,"asterBar":bar,"nativeDecision":None,"status":status,"binancePreListing":ms<int(item["metadata"]["onboardDate"]),"modelFill":None,"officialFill":None},separators=(",",":"))+"\n")
            t += step
    samples=[]
    for b in item["sample"]["result"]:
        a=by.get(int(b[0]))
        samples.append({"openTime":int(b[0]),"asterPresent":a is not None,"closeTimeEqual":a is not None and int(a[6])==int(b[6]),"asterClose":float(a[4]) if a else None,"binanceClose":float(b[4]),"closeDifferenceBps":(float(b[4])/float(a[4])-1)*10000 if a and float(a[4])>0 else None,"asterVolume":float(a[5]) if a else None,"equivalentExecution":False})
    report["symbols"].append({"symbol":sym,"counts":dict(counts),"asterSha256":sha(p),"archiveRows":len(rows),"duplicateTimestamps":len(rows)-len(by),"coverageSha256":sha(out/f"{sym}-coverage.jsonl"),"binanceSamples":samples})
(out/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
print(json.dumps(report))
