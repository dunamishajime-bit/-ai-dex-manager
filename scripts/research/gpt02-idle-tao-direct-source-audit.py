"""Exact missing clock recheck via public ASTER trade endpoints only."""
import gzip,hashlib,json,sys,urllib.request,urllib.parse,urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
H=3600000
D=Path(__file__).resolve().parents[2]/"docs/research/gpt02-secondary-20261129"
source=(D/"IDLE-unresolved-clock-audit.json").read_bytes()
a=json.loads(source)
clocks=sorted({q["openTs"] for r in a["rows"] for q in r["missing"] if q["symbol"]=="TAOUSDT"})
assert len(clocks)==1338
spans=[]
for t in clocks:
    if spans and t==spans[-1][-1]+H and len(spans[-1])<500:spans[-1].append(t)
    else:spans.append([t])
def sha(b):return hashlib.sha256(b).hexdigest()
def fetch(job):
    v,ts=job
    url="https://fapi.asterdex.com/fapi/"+v+"/klines?"+urllib.parse.urlencode({"symbol":"TAOUSDT","interval":"1h","startTime":ts[0],"endTime":ts[-1]+H-1,"limit":len(ts)})
    body=None;status=None;error=None
    try:
        with urllib.request.urlopen(urllib.request.Request(url,method="GET",headers={"User-Agent":"DisDex-offline-evidence/1.0"}),timeout=15) as r:status=r.status;body=r.read()
    except urllib.error.HTTPError as e:status=e.code;body=e.read();error=str(e)
    except Exception as e:error=repr(e)
    valid=[];unexpected=[]
    if status==200:
        arr=json.loads(body)
        assert isinstance(arr,list)
        for z in arr:
            t=int(z[0])
            if t in ts and int(z[6])==t+H-1:valid.append(t)
            else:unexpected.append(t)
        assert len(valid)==len(set(valid))
    r={"endpoint":v,"start":ts[0],"endExclusive":ts[-1]+H,"expected":len(ts),"httpStatus":status,"error":error,"responseSha256":sha(body) if body is not None else None,"responseUtf8":body.decode("utf8") if body is not None else None,"recoveredClocks":valid,"unexpectedClocks":unexpected}
    print(v,ts[0],len(ts),status,len(valid),flush=True)
    return r
out=Path(sys.argv[1]);out.mkdir(exist_ok=False)
with ThreadPoolExecutor(max_workers=2) as pool:rec=list(pool.map(fetch,[(v,t) for v in ("v1","v3") for t in spans]))
raw=gzip.compress(json.dumps(rec,separators=(",",":")).encode(),mtime=0)
(out/"IDLE-tao-direct-source-raw.json.gz").write_bytes(raw)
recovered=set(t for r in rec for t in r["recoveredClocks"])
report={"schema":"gpt02-idle-tao-direct-source-audit/v1","sourceCanonicalLfSha256":sha(source.replace(b"\r\n",b"\n")),"rawSha256":sha(raw),"expectedMissingClocks":len(clocks),"requests":len(rec),"spans":len(spans),"endpoints":{v:{"httpStatusCounts":{str(k):sum(r["endpoint"]==v and r["httpStatus"]==k for r in rec) for k in set(r["httpStatus"] for r in rec if r["endpoint"]==v)},"recovered":len(set(t for r in rec if r["endpoint"]==v for t in r["recoveredClocks"]))} for v in ("v1","v3")},"recoveredClocks":sorted(recovered),"fullyRecoveredCandidates":sum(all(q["openTs"] in recovered for q in r["missing"]) for r in a["rows"]),"orderAuthority":False,"adopted":False,"limits":["Public trade OHLC only; no MARK_PRICE or Binance substitution. Empty HTTP200 bounded response is evidence of unavailable history through this query, not proof that instrument was never listed.","No new source adoption, no native annual certification. Errors are not evidence of absent data."]}
(out/"IDLE-tao-direct-source-audit.json").write_bytes((json.dumps(report,indent=2)+"\n").encode());print(json.dumps(report),flush=True)
