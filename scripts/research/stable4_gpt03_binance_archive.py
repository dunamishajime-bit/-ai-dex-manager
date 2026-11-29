"""Download only public Binance USD-M historical archive; verify publisher checksum."""
import argparse,hashlib,json,re,shutil,time,urllib.request,urllib.error
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
BASE="https://data.binance.vision/data/futures/um/monthly/klines"
STOCK={"AMZNUSDT","METAUSDT","MSFTUSDT","NVDAUSDT","TSLAUSDT"}
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def months(start_year,start_month):
    y,m=start_year,start_month
    while (y,m)<=(2026,9):
        yield f"{y:04}-{m:02}"
        m+=1
        if m==13:y+=1;m=1
def checksum_text(text,name):
    fields=text.split()
    if len(fields)!=2 or not re.fullmatch("[0-9a-fA-F]{64}",fields[0]) or fields[1].lstrip("*")!=name:
        raise ValueError("invalid publisher checksum")
    return fields[0].lower()
def fetch(item,out,existing):
    sym,tf,month=item
    name=f"{sym}-{tf}-{month}.zip"
    url=f"{BASE}/{sym}/{tf}/{name}"
    target=out/name
    result={"symbol":sym,"interval":tf,"month":month,"name":name,"url":url,"checksumUrl":url+".CHECKSUM"}
    try:
        with urllib.request.urlopen(url+".CHECKSUM",timeout=15) as f:expected=checksum_text(f.read(512).decode("ascii"),name)
    except urllib.error.HTTPError as e:
        return {**result,"status":"UNAVAILABLE_HTTP_"+str(e.code)}
    except Exception as e:
        return {**result,"status":"CHECKSUM_ERROR_"+type(e).__name__}
    result["publisherSha256"]=expected
    if target.is_file():
        if sha(target)==expected:return {**result,"status":"VERIFIED_EXISTING","bytes":target.stat().st_size}
        return {**result,"status":"EXISTING_HASH_MISMATCH"}
    for p in existing.get(name,[]):
        if p.is_file() and sha(p)==expected:
            with target.open("xb") as f,p.open("rb") as src:shutil.copyfileobj(src,f)
            return {**result,"status":"VERIFIED_REUSED","bytes":target.stat().st_size}
    part=out/(name+".part")
    if part.exists():return {**result,"status":"PARTIAL_EXISTS_REVIEW"}
    try:
        with urllib.request.urlopen(url,timeout=30) as f,part.open("xb") as dst:shutil.copyfileobj(f,dst)
        if sha(part)!=expected:return {**result,"status":"DOWNLOADED_HASH_MISMATCH"}
        part.rename(target)
        return {**result,"status":"VERIFIED_DOWNLOADED","bytes":target.stat().st_size}
    except urllib.error.HTTPError as e:return {**result,"status":"DATA_HTTP_"+str(e.code)}
    except Exception as e:return {**result,"status":"DATA_ERROR_"+type(e).__name__}
def main():
    p=argparse.ArgumentParser()
    for n in ("source","archive","output","manifest"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--workers",type=int,default=8)
    a=p.parse_args();assert 1<=a.workers<=12
    symbols=sorted(set(json.loads(a.source.read_bytes())["venueSymbolsObserved"])-STOCK)
    assert all(re.fullmatch("[A-Z0-9]+USDT",s) for s in symbols)
    a.output.mkdir(parents=True,exist_ok=True)
    existing={}
    for d in ("binance-um-1h-aster-early-gap-proxy","binance-um-1h-uni-extended-pretarget"):
        for f in (a.archive/d).glob("*.zip"):existing.setdefault(f.name,[]).append(f)
    tasks=[(s,tf,m) for s in symbols for tf,start in (("1h",(2025,3)),("5m",(2025,9))) for m in months(*start)]
    results=[]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        future=[pool.submit(fetch,x,a.output,existing) for x in tasks]
        for n,f in enumerate(as_completed(future),1):
            results.append(f.result())
            if n%50==0 or n==len(tasks):print("archive",n,"/",len(tasks),"verified",sum(x["status"].startswith("VERIFIED_") for x in results),flush=True)
    results.sort(key=lambda x:(x["symbol"],x["interval"],x["month"]))
    data={"schema":"gpt03-binance-publisher-checksum-archive/v1","sourceClass":"PUBLIC_MARKET_ARCHIVE_ONLY","orderAuthority":False,"files":results,"requested":len(tasks),"verified":sum(x["status"].startswith("VERIFIED_") for x in results),"symbols":symbols}
    body=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
    a.manifest.write_bytes(body)
    (a.output/"archive-manifest.json").write_bytes(body)
if __name__=="__main__":main()
