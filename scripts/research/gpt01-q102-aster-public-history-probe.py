"""Read-only official ASTER public H1 history availability audit.
Do not replace archived candles or make trading requests."""
import json, hashlib, datetime as dt, urllib.request, urllib.parse, urllib.error, time
from pathlib import Path
from collections import Counter
UTC=dt.timezone.utc
H=3600000
def ms(s):return int(dt.datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp()*1000)
def iso(t):return dt.datetime.fromtimestamp(t/1000,UTC).isoformat()
def request(path,params):
    url="https://fapi.asterdex.com"+path+"?"+urllib.parse.urlencode(params)
    record={"url":url,"retrievedUtc":dt.datetime.now(UTC).isoformat()}
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"DisDex-offline-market-history-audit/1.0"}),timeout=15) as r:
            raw=r.read()
            record.update(httpStatus=r.status,responseSha256=hashlib.sha256(raw).hexdigest())
            return record,json.loads(raw)
    except (urllib.error.URLError,TimeoutError,ValueError) as e:
        record["error"]=str(e)
        if isinstance(e,urllib.error.HTTPError):record["httpStatus"]=e.code
        return record,None
def probe(symbol,start,end,version):
    r,data=request(f"/fapi/{version}/klines",{"symbol":symbol,"interval":"1h","startTime":start,"endTime":end-1,"limit":1500})
    rows=[];invalid=0;outside=0
    if isinstance(data,list):
        for a in data:
            try:
                t=int(a[0]);o,h,l,c,v,q=map(float,[a[1],a[2],a[3],a[4],a[5],a[7]])
                if not start<=t<end:outside+=1;continue
                if t%H or int(a[6])!=t+H-1 or not (0<l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0):invalid+=1;continue
                rows.append(a)
            except (ValueError,TypeError,IndexError):invalid+=1
        status="ROWS_AVAILABLE" if rows else "EMPTY_OR_INVALID_IN_REQUESTED_RANGE"
    else:status="UNAVAILABLE_RESPONSE"
    r.update(symbol=symbol,startUtc=iso(start),endExclusiveUtc=iso(end),version=version,status=status,returned=len(data) if isinstance(data,list) else None,validInRange=len(rows),invalid=invalid,outside=outside,firstValidUtc=iso(rows[0][0]) if rows else None,lastValidUtc=iso(rows[-1][0]) if rows else None,rows=rows)
    print(symbol,version,iso(start),status,len(rows),flush=True)
    return r
def main():
    p=Path("docs/research/stable4-dd30-gpt01/q102")
    baseline=json.loads((p/"T05-expanded-local-archive-readiness.json").read_bytes())
    info,raw=request("/fapi/v3/exchangeInfo",{})
    syms={x["symbol"]:x for x in raw.get("symbols",[]) } if isinstance(raw,dict) else {}
    info["symbols"]=[{k:syms.get(x["symbol"],{}).get(k) for k in ["symbol","contractType","onboardDate","status","baseAsset","quoteAsset"]} for x in baseline["symbols"]]
    probes=[]
    # Fixed bounded windows immediately before the first local bar and the
    # invalid historical BTC clock. No extrapolation from empty responses.
    for x in baseline["symbols"]:
        s=x["symbol"];first=int(dt.datetime.fromisoformat(x["firstValidUtc"]).timestamp()*1000)
        origin=ms("2025-02-18T00:00:00")
        if first>origin:
            for version in ["v3","v1"]:
                probes.append(probe(s,max(origin,first-264*H),first,version))
                time.sleep(.3)
        if s=="BTCUSDT":
            t=1757768400000
            for version in ["v3","v1"]:
                probes.append(probe(s,t,t+H,version))
    result={"schema":"gpt01-q102-aster-public-history-probe/v1","periodUtc":baseline["periodUtc"],"warmupOriginUtc":baseline["warmupOriginUtc"],"sourceDocumentation":["https://asterdex.github.io/aster-api-website/futures-v3/market-data/","https://asterdex.github.io/aster-api-website/futures/market-data/"],"exchangeInfo":info,"probes":probes,"sourceArchiveModified":False,"orderAuthority":False,"venueFillCertified":False,"fullAnnualReplay":False,"limitations":["Bounded public API samples only; an empty response is not proof of delisting or absence across all earlier dates.","Current exchangeInfo onboardDate is metadata, not historical proof that all intervening candles exist.","No API credentials or private endpoint; no substitute venue prices. Returned valid rows are candidate supplements, requiring duplicate/conflict and annual coverage audit before adoption."]}
    (p/"T05-aster-public-history-probe.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("PROBE_COMPLETE",len(probes),dict(Counter(r["status"] for r in probes)),flush=True)
if __name__=="__main__":main()
