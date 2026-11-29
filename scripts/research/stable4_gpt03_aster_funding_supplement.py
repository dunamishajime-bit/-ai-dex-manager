"""Fill three missing public ASTER funding histories and keep HYPE marks separate."""
import argparse,json,gzip,hashlib,urllib.parse,urllib.request,shutil
from pathlib import Path
from decimal import Decimal
from stable4_gpt03_market import START,END,H,norm
from stable4_gpt03_funding_reference import write,merge,rate
from stable4_gpt03_binance_archive import sha
SYMBOLS=("FILUSDT","LDOUSDT","TRXUSDT")
BASE="https://fapi.asterdex.com/fapi/v3/fundingRate"
def main():
    p=argparse.ArgumentParser()
    for n in ("archive","output","manifest"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
    refs=[];results=[]
    for s in SYMBOLS:
        start=START;items=[];pages=[]
        for page in range(100):
            params={"symbol":s,"startTime":start,"endTime":END-1,"limit":1000}
            with urllib.request.urlopen(BASE+"?"+urllib.parse.urlencode(params),timeout=20) as f:raw=f.read(1000001)
            if len(raw)>1000000:raise ValueError("oversize")
            data=json.loads(raw)
            if not isinstance(data,list):raise ValueError("unexpected payload")
            name=f"{s}-funding-page-{page:03}.json";p=a.output/"raw"/name;p.parent.mkdir(exist_ok=True)
            p.write_bytes(raw)
            pages.append({"path":"raw/"+name,"sha256":sha(p),"rows":len(data),"startTime":start})
            if not data:break
            ts=[]
            for r in data:
                t=int(r["fundingTime"])
                if r["symbol"]!=s or not start<=t<END:raise ValueError("symbol or time")
                ts.append(t);items.append((t,rate(r["fundingRate"]),None))
            if ts!=sorted(set(ts)):raise ValueError("duplicate or nonascending")
            start=ts[-1]+1
            if len(data)<1000:break
        else:raise ValueError("page bound")
        rows,c,d=merge(items)
        rec=write(a.output,f"ASTER/{s}/funding.jsonl.gz",rows);rec.update({"symbol":s,"conflicts":c,"duplicates":d,"pages":pages,"first":rows[0][0] if rows else None,"last":rows[-1][0] if rows else None,"source":BASE})
        results.append(rec)
        print(s,"funding rows",len(rows),flush=True)
    p=a.archive/"aster-public-funding"/"HYPEUSDT-markprice-1h-20251001-20261001.json"
    rows=[norm(r,H) for r in json.loads(p.read_bytes())]
    if len({x[0] for x in rows})!=len(rows):raise ValueError("duplicate marks")
    marks=write(a.output,"ASTER/HYPEUSDT/markprice-1h.jsonl.gz",sorted(rows))
    marks.update({"sourceSha256":sha(p),"source":p.name,"sourceClass":"PUBLIC_MARK_PRICE_NOT_OFFICIAL_ACCOUNT_MTM"})
    d={"schema":"gpt03-aster-public-funding-supplement/v1","sourceClass":"PUBLIC_FUNDING_AND_MARKS_NOT_ACCOUNT_CASHFLOWS","orderAuthority":False,"funding":results,"markPriceReference":marks,"limits":["Public rate history only; no actual cash flow","No history completeness certified from empty or short response","Earlier funding reference manifest incorrectly attempted to parse the separately named HYPE mark-price file as funding; it is now explicitly classified as a mark-price series"]}
    body=(json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode()
    a.manifest.write_bytes(body);(a.output/"supplement-manifest.json").write_bytes(body)
if __name__=="__main__":main()
