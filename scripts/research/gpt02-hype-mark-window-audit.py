"""Public GET-only ASTER MARK_PRICE observations for fixed H48 windows.
No credentials, execution, position changes, or new strategy selection.
"""
import gzip,hashlib,json,math,sys,urllib.request,urllib.parse,urllib.error,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[2]
D=ROOT/"docs/research/gpt02-secondary-20261129"
M=300000
def sha(b):return hashlib.sha256(b).hexdigest()
def rows(b):return [json.loads(l) for l in gzip.decompress(b).splitlines()]
cp=(D/"integration-tapes/HYPE-candidates.jsonl.gz").read_bytes()
cs=rows(cp);assert len(cs)==27
shared=Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/public-v4"
rel="ASTER/HYPEUSDT/5m.jsonl.gz"
mb=(shared/"data-manifest.json").read_bytes();manifest=json.loads(mb)
tb=(shared/rel).read_bytes()
assert sha(tb)==next(x["sha256"] for g in manifest["groups"] for x in g["outputs"] if x["path"]==rel)
trade={int(x[0]):x for x in rows(tb)}
def fetch(c):
    t=c["entryTs"];end=c["signal"]["logicalExitTs"]
    assert end-t==48*3600000
    params={"symbol":"HYPEUSDT","interval":"5m","startTime":t,"endTime":end-1,"limit":576}
    url="https://fapi.asterdex.com/fapi/v3/markPriceKlines?"+urllib.parse.urlencode(params)
    body=None;error=None;status=None
    try:
        with urllib.request.urlopen(urllib.request.Request(url,method="GET",headers={"User-Agent":"DisDex-offline-evidence/1.0"}),timeout=20) as r:
            status=r.status;body=r.read()
    except urllib.error.HTTPError as e:
        status=e.code;body=e.read();error=str(e)
    except Exception as e:error=type(e).__name__+": "+str(e)
    rec={"entryTs":t,"logicalExitTs":end,"url":url,"httpStatus":status,"responseSha256":sha(body) if body is not None else None,"responseUtf8":body.decode("utf8") if body is not None else None,"error":error}
    print(t,status,len(body or b""),flush=True)
    return rec
def audit(c,rec):
    t=c["entryTs"];end=c["signal"]["logicalExitTs"];entry=c["signal"]["entryReferenceOpen"]
    threshold=math.ceil(entry*.92/.001-1e-10)*.001
    expected=set(range(t,end,M));m={};invalid=[]
    if rec["httpStatus"]==200:
        data=json.loads(rec["responseUtf8"])
        assert isinstance(data,list)
        for a in data:
            u=int(a[0]);v=list(map(float,a[1:5]))
            if u not in expected or u in m or int(a[6])!=u+M-1 or not all(math.isfinite(x) and x>0 for x in v) or v[2]>min(v[0],v[3]) or v[1]<max(v[0],v[3]):
                invalid.append(u);continue
            m[u]=a
    missing=sorted(expected-set(m));tradeMissing=sorted(expected-set(trade))
    def trig(z):
        return next((u for u in sorted(expected&set(z)) if float(z[u][3])<=threshold+1e-12),None)
    first=trig(m);tf=trig(trade)
    complete=not missing and not invalid
    return {"entryTs":t,"entryReferencePrice":entry,"modeledRoundedStop":threshold,"expectedBars":576,"validMarkBars":len(m),"missingMarkClocks":missing,"invalidMarkClocks":invalid,"markComplete":complete,"tradeComplete":not tradeMissing,"firstMarkLowAt":first if complete else None,"firstTradeLowAt":tf if not tradeMissing else None,"markMinLow":min((float(a[3]) for a in m.values()),default=None),"tradeMinLow":min((float(trade[u][3]) for u in expected&set(trade)),default=None),"markCrossed":first is not None if complete else None,"tradeCrossed":tf is not None if not tradeMissing else None,"responseSha256":rec["responseSha256"]}
out=Path(sys.argv[1]);out.mkdir(exist_ok=False)
with ThreadPoolExecutor(max_workers=2) as pool: raw=list(pool.map(fetch,cs))
b=gzip.compress(json.dumps(raw,separators=(",",":"),ensure_ascii=True).encode(),mtime=0)
(out/"HYPE-mark-price-public-windows.json.gz").write_bytes(b)
rr=[audit(c,x) for c,x in zip(cs,raw)]
result={"schema":"gpt02-hype-mark-price-window-audit/v1","orderAuthority":False,"adopted":False,"actualFillCertified":False,"historicalTickCertified":False,"markRawSha256":sha(b),"candidateSha256":sha(cp),"tradeSha256":sha(tb),"manifestSha256":sha(mb),"expectedWindows":27,"completeMarkWindows":sum(x["markComplete"] for x in rr),"completeTradeWindows":sum(x["tradeComplete"] for x in rr),"expectedMarkBars":27*576,"validMarkBars":sum(x["validMarkBars"] for x in rr),"markCrossedWindows":sum(x["markCrossed"] is True for x in rr),"tradeCrossedWindows":sum(x["tradeCrossed"] is True for x in rr),"rows":rr,"limits":["Public ASTER mark OHLC, not signed venue order history. Entry reference and tick .001 are modeled/post-period; actual historical entry fills and filter changes unknown.","A 5m low at or below rounded STOP8 demonstrates a modeled threshold crossing within a candle only; not exact trigger time or fill price. At entry candle, order may not yet have been armed. No inference about position actually held.","Fixed 27 historical candidates, no new candidate search, no wallet replay. No assumption that a failed or missing response proves no crossing."]}
(out/"HYPE-mark-price-window-audit.json").write_bytes((json.dumps(result,indent=2,allow_nan=False)+"\n").encode())
print(json.dumps({k:v for k,v in result.items() if k!="rows"}),flush=True)
print([(x["entryTs"],x["firstMarkLowAt"],x["firstTradeLowAt"]) for x in rr if x["markCrossed"] or x["tradeCrossed"]],flush=True)
