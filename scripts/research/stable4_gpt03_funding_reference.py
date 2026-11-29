"""Checksum-verified public funding-rate archive and shared rate/stock reference datasets."""
import argparse,hashlib,json,csv,zipfile,urllib.request,urllib.error,shutil,gzip,math
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from collections import Counter,defaultdict
from decimal import Decimal
from stable4_gpt03_binance_archive import months,checksum_text,sha,STOCK
from stable4_gpt03_market import START,END
BASE="https://data.binance.vision/data/futures/um/monthly/fundingRate"
def fetch(item,out):
    sym,m=item;name=f"{sym}-fundingRate-{m}.zip";p=out/name;url=f"{BASE}/{sym}/{name}"
    rec={"symbol":sym,"month":m,"name":name,"url":url}
    try:
        with urllib.request.urlopen(url+".CHECKSUM",timeout=15) as f:expected=checksum_text(f.read(512).decode("ascii"),name)
        rec["publisherSha256"]=expected
        if p.exists():
            if sha(p)!=expected:return {**rec,"status":"HASH_MISMATCH"}
        else:
            part=p.with_suffix(".part")
            if part.exists():return {**rec,"status":"PARTIAL_EXISTS"}
            with urllib.request.urlopen(url,timeout=30) as f,part.open("xb") as dst:shutil.copyfileobj(f,dst)
            if sha(part)!=expected:return {**rec,"status":"HASH_MISMATCH"}
            part.rename(p)
        return {**rec,"status":"VERIFIED"}
    except urllib.error.HTTPError as e:return {**rec,"status":"HTTP_"+str(e.code)}
    except Exception as e:return {**rec,"status":"ERROR_"+type(e).__name__}
def rate(raw):
    x=Decimal(str(raw))
    if not x.is_finite():raise ValueError("invalid rate")
    return x
def b_rows(p):
    with zipfile.ZipFile(p) as z:
        names=[n for n in z.namelist() if n.endswith(".csv")]
        if len(names)!=1:raise ValueError("invalid archive")
        with z.open(names[0]) as f:
            lines=(l.decode("utf-8-sig") for l in f)
            for r in csv.DictReader(lines):
                t=int(r["calc_time"]);hours=int(r["funding_interval_hours"]);x=rate(r["last_funding_rate"])
                if not START<=t<END or not 1<=hours<=24:raise ValueError("funding time/cadence")
                yield t,x,hours
def write(root,rel,rows):
    p=root/rel;p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("xb") as f:
        with gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0) as z:
            for r in rows:z.write((json.dumps(r,separators=(",",":"),allow_nan=False)+"\n").encode())
    return {"path":rel,"sha256":sha(p),"rows":len(rows)}
def merge(items):
    records={};conflict=set();duplicate=0
    for t,x,h in items:
        if t in conflict:continue
        if t in records:
            a,b=records[t]
            if a!=x or (h is not None and b is not None and h!=b):del records[t];conflict.add(t)
            else:records[t]=(a,h if h is not None else b);duplicate+=1
        else:records[t]=(x,h)
    return [[t,str(x),h] for t,(x,h) in sorted(records.items())],len(conflict),duplicate
def main():
    p=argparse.ArgumentParser()
    for n in ("source","archive","output","manifest"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();symbols=json.loads(a.source.read_bytes())["venueSymbolsObserved"]
    raw=a.output/"binance-raw";raw.mkdir(parents=True,exist_ok=False)
    tasks=[(s,m) for s in symbols if s not in STOCK for m in months(2025,10)]
    fetched=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        fs=[pool.submit(fetch,x,raw) for x in tasks]
        for n,f in enumerate(as_completed(fs),1):
            fetched.append(f.result())
            if n%50==0 or n==len(tasks):print("funding archive",n,"/",len(tasks),flush=True)
    fetched.sort(key=lambda x:(x["symbol"],x["month"]))
    inputs=defaultdict(list);sources=defaultdict(list);invalid=[]
    for r in fetched:
        if r["status"]!="VERIFIED":continue
        p=raw/r["name"]
        try:
            rows=list(b_rows(p));inputs[("BINANCE",r["symbol"])].extend(rows);sources[("BINANCE",r["symbol"])].append({"name":p.name,"sha256":sha(p),"rows":len(rows)})
        except Exception as e:invalid.append({"name":p.name,"error":type(e).__name__})
    for p in sorted((a.archive/"aster-public-funding").glob("*USDT-*.json")):
        s=p.name.split("-")[0]
        if s not in symbols:continue
        try:
            rows=[]
            for x in json.loads(p.read_bytes()):
                t=int(x["fundingTime"])
                if x.get("symbol",s)!=s:raise ValueError("symbol")
                if START<=t<END:rows.append((t,rate(x["fundingRate"]),None))
            inputs[("ASTER",s)].extend(rows);sources[("ASTER",s)].append({"name":p.name,"sha256":sha(p),"rows":len(rows)})
        except Exception as e:invalid.append({"name":p.name,"error":type(e).__name__})
    series=[]
    for (v,s),items in sorted(inputs.items()):
        rows,conflict,dups=merge(items)
        cadence=Counter(str((rows[i][0]-rows[i-1][0])//3600000) for i in range(1,len(rows)))
        rec=write(a.output,f"{v}/{s}/funding.jsonl.gz",rows);rec.update({"venue":v,"symbol":s,"conflict":conflict,"identicalDuplicate":dups,"observedIntervalHours":dict(cadence),"first":rows[0][0] if rows else None,"last":rows[-1][0] if rows else None,"sources":sources[(v,s)]})
        series.append(rec)
    stocks=[]
    for p in sorted((a.archive/"yahoo-public-stock-h1").glob("*-Yahoo-H1-*.json")):
        sym=p.name.split("-")[0]+"USDT"
        if sym not in STOCK:continue
        rows=[];seen=set();bad=0
        for r in json.loads(p.read_bytes()):
            t=int(r["tsSeconds"])*1000;vals=[float(r[k]) for k in ("open","high","low","close","volume")]
            o,h,l,c,v=vals
            if not START<=t<END or t in seen or not all(math.isfinite(x) for x in vals) or min(o,h,l,c)<=0 or h<max(o,c) or l>min(o,c) or v<0:bad+=1;continue
            seen.add(t);rows.append([t,*vals])
        rows.sort();rec=write(a.output,f"YAHOO_REFERENCE/{sym}/1h.jsonl.gz",rows);rec.update({"symbol":sym,"source":p.name,"sourceSha256":sha(p),"invalid":bad})
        stocks.append(rec)
    d={"schema":"gpt03-public-funding-reference/v1","sourceClass":"PUBLIC_RATES_AND_STOCK_REFERENCE_NOT_EXECUTION","orderAuthority":False,"fundingFields":["fundingTime","fundingRateDecimalString","publishedIntervalHoursOrNull"],"stockFields":["openTime","open","high","low","close","volume"],"fundingArchive":fetched,"fundingSeries":series,"stockReferences":stocks,"invalid":invalid,"limits":["Funding rates are not account cash flows; no missing rate imputation","Stock H1 source timestamps retained; no fabricated closeTime or executable depth","ASTER interval varies; cadence observation not proof of complete payment history","Binance archive funding completeness may differ by listing and provider availability"]}
    body=(json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode()
    a.manifest.write_bytes(body);(a.output/"reference-manifest.json").write_bytes(body)
    print("verified",sum(x["status"]=="VERIFIED" for x in fetched),"funding series",len(series),"stocks",len(stocks),"invalid",len(invalid),flush=True)
if __name__=="__main__":main()
