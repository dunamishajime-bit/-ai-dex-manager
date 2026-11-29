"""Offline public market archive normalization, never requests or issues orders."""
import argparse,csv,gzip,hashlib,json,math,re,zipfile
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
from decimal import Decimal
M=300000;H=3600000;D=24*H
START=int(datetime(2025,10,1,tzinfo=timezone.utc).timestamp()*1000)
END=int(datetime(2026,10,1,tzinfo=timezone.utc).timestamp()*1000)
STOCK={"AMZNUSDT","METAUSDT","MSFTUSDT","NVDAUSDT","TSLAUSDT"}
FIELDS=["openTime","open","high","low","close","baseVolume","closeTime","quoteVolume","tradeCount","takerBuyBaseVolume","takerBuyQuoteVolume"]
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def bars(path):
    if path.name.endswith(".jsonl.gz"):
        with gzip.open(path,"rt",encoding="utf8") as f:
            for line in f:yield json.loads(line)
    elif path.suffix==".jsonl":
        with path.open("rt",encoding="utf8") as f:
            for line in f:yield json.loads(line)
    elif path.suffix==".zip":
        with zipfile.ZipFile(path) as z:
            names=[n for n in z.namelist() if n.endswith(".csv")]
            if len(names)!=1:raise ValueError("unexpected ZIP contents")
            with z.open(names[0]) as f:
                for line in f:
                    r=next(csv.reader([line.decode("utf8").strip()]))
                    if r and r[0].lower().replace("_","")=="opentime":continue
                    yield r
    else:
        data=json.loads(path.read_bytes())
        if not isinstance(data,list):raise ValueError("expected list")
        yield from data
def norm(r,step):
    if isinstance(r,dict):
        r=[r["openTime"],r["open"],r["high"],r["low"],r["close"],r["volume"],r["closeTime"],None,None,None,None]
    t=int(r[0]); e=int(r[6]);o,h,l,c,v=(float(r[i]) for i in range(1,6))
    extra=[float(r[i]) if len(r)>i and r[i] is not None else None for i in (7,8,9,10)]
    if t%step or e!=t+step-1 or t<=0 or e>=END or not all(math.isfinite(x) for x in (o,h,l,c,v)) or min(o,h,l,c)<=0 or h<max(o,c) or l>min(o,c) or l>h or v<0:raise ValueError("invalid OHLC/time")
    if any(x is not None and (not math.isfinite(x) or x<0) for x in extra):raise ValueError("invalid volume")
    if extra[1] is not None and not extra[1].is_integer():raise ValueError("invalid trade count")
    if extra[2] is not None and extra[2]>v+max(v*1e-9,1e-9):raise ValueError("taker exceeds volume")
    if extra[0] is not None and extra[3] is not None and extra[3]>extra[0]+max(extra[0]*1e-9,1e-9):raise ValueError("taker quote exceeds volume")
    return (t,o,h,l,c,v,e,*extra)
def merge(files,step):
    result={};conflict=set();stats=[]
    for label,path in files:
        seen=set();previous=None;invalid=duplicate=reverse=overlap=conflicts=0;count=zero=0;first=last=None
        for raw in bars(path):
            count+=1
            try:r=norm(raw,step)
            except (ValueError,TypeError,KeyError,IndexError,OverflowError):invalid+=1;continue
            t=r[0];first=t if first is None else min(t,first);last=t if last is None else max(last,t)
            zero+=r[5]==0
            if t in seen:duplicate+=1
            if previous is not None and t<previous:reverse+=1
            seen.add(t);previous=t
            if t in conflict:continue
            if t in result:
                if result[t]==r:overlap+=1
                else:
                    # Known absent auxiliary fields do not conflict with a native
                    # record, only when all shared fields agree exactly.
                    old=result[t]
                    if all(a==b or (i>=7 and (a is None or b is None)) for i,(a,b) in enumerate(zip(old,r))):
                        result[t]=tuple(a if a is not None else b for a,b in zip(old,r));overlap+=1
                    else:
                        conflict.add(t);del result[t];conflicts+=1
            else:result[t]=r
        stats.append({"source":label,"sha256":sha(path),"rows":count,"invalid":invalid,"duplicateInFile":duplicate,"reverse":reverse,"identicalOverlap":overlap,"conflictingOverlap":conflicts,"zeroVolume":zero,"first":first,"last":last})
    return sorted(result.values()),stats,len(conflict)
def aggregate(rows,lower,upper,anchor=0):
    group=[]
    for r in rows:
        bucket=((r[0]-anchor)//upper)*upper+anchor
        if group and ((group[0][0]-anchor)//upper)*upper+anchor!=bucket:
            group=[]
        group.append(r)
        if len(group)==upper//lower:
            if group[0][0]==bucket and all(x[0]==bucket+i*lower for i,x in enumerate(group)):
                def total(i):return sum(x[i] for x in group) if all(x[i] is not None for x in group) else None
                yield (bucket,group[0][1],max(x[2] for x in group),min(x[3] for x in group),group[-1][4],total(5),bucket+upper-1,total(7),total(8),total(9),total(10))
            group=[]
def closed_at(rows,asof):
    return [r for r in rows if r[6]<asof]
def coverage(rows,step,anchor=0):
    expected_start=((START-anchor+step-1)//step)*step+anchor
    expected_end=((END-anchor)//step)*step+anchor
    active=[r for r in rows if expected_start<=r[0]<expected_end]
    gaps=[];cursor=expected_start
    for r in active:
        if r[0]>cursor:gaps.append([cursor,r[0],(r[0]-cursor)//step])
        cursor=r[0]+step
    if cursor<expected_end:gaps.append([cursor,expected_end,(expected_end-cursor)//step])
    return {"rows":len(rows),"annualRows":len(active),"expectedFullUtcBars":max(0,(expected_end-expected_start)//step),"missingBars":sum(g[2] for g in gaps),"gapIntervals":gaps,"warmupRows":sum(r[0]<START for r in rows),"first":rows[0][0] if rows else None,"last":rows[-1][0] if rows else None,"zeroVolumeAnnual":sum(r[5]==0 for r in active),"auxMissingAnnual":{FIELDS[i]:sum(r[i] is None for r in active) for i in (7,8,9,10)}}
def write_series(root,relative,rows):
    p=root/relative;p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("xb") as f:
        with gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0,compresslevel=3) as z:
            for r in rows:z.write((json.dumps(r,separators=(",",":"),allow_nan=False)+"\n").encode())
    return sha(p)
def source_inventory(archive,binance,verified=None,aster_gaps=None):
    groups=defaultdict(list);refs=[]
    names=["aster-public-v3-5m-prefix","aster-public-v3-5m-suffix","aster-public-v3-h1","aster-public-v3-h1-early","aster-public-v3-h1-q102-prewarm","aster-public-v3-h1-q102-warmup","aster-public-v3-h1-warmup","V11_ASTER_5M_FULLPERIOD_20261111","binance-um-1h-aster-early-gap-proxy","binance-um-1h-uni-extended-pretarget"]
    for d in names:
        for p in sorted((archive/d).glob("*")):
            m=re.match(r"^([A-Z0-9]+USDT)-(5m|1h)-",p.name)
            if m and p.is_file() and not p.is_symlink():
                groups[("BINANCE" if d.startswith("binance") else "ASTER",m[1],m[2])].append(("archive/"+d+"/"+p.name,p))
    if verified is not None:
        v=json.loads((verified/"archive-manifest.json").read_bytes())
        if v.get("sourceClass")!="PUBLIC_MARKET_ARCHIVE_ONLY" or v.get("orderAuthority") is not False:raise ValueError("invalid archive manifest")
        for f in v["files"]:
            if not f["status"].startswith("VERIFIED_"):continue
            p=verified/f["name"]
            if p.name!=f["name"] or p.is_symlink() or not p.is_file() or sha(p)!=f["publisherSha256"]:raise ValueError("verified archive digest mismatch")
            groups[("BINANCE",f["symbol"],f["interval"])].append(("binance-verified-monthly/"+p.name,p))
    if aster_gaps is not None:
        v=json.loads((aster_gaps/"archive-manifest.json").read_bytes())
        if v.get("sourceClass")!="PUBLIC_ASTER_GET_ONLY" or v.get("orderAuthority") is not False:raise ValueError("invalid ASTER manifest")
        for f in v["results"]:
            if f["status"]!="ROWS":continue
            p=aster_gaps/f["name"]
            if p.name!=f["name"] or p.is_symlink() or not p.is_file() or sha(p)!=f["sha256"]:raise ValueError("ASTER raw response digest mismatch")
            groups[("ASTER",f["symbol"],f["interval"])].append(("aster-gap-raw/"+p.name,p))
    for p in sorted(binance.glob("*_H1_*.json")):
        groups[("BINANCE",p.name.split("_")[0],"1h")].append(("binance-refetch/"+p.name,p))
    for d in ["aster-public-funding","yahoo-public-stock-h1","hype-aster-historical"]:
        for p in sorted((archive/d).glob("*.json")):
            if p.is_file() and not p.is_symlink():refs.append(("archive/"+d+"/"+p.name,p))
    for p in sorted(binance.glob("*FUNDING*.json")):refs.append(("binance-refetch/"+p.name,p))
    return groups,refs
def run(archive,binance,output,report,verified=None,aster_gaps=None):
    groups,refs=source_inventory(archive,binance,verified,aster_gaps)
    if not groups:raise ValueError("no data")
    output.mkdir(parents=True,exist_ok=False)
    rowsout=[];refout=[];symbols=sorted({key[1] for key in groups})
    for (venue,sym,tf),files in sorted(groups.items()):
        step=M if tf=="5m" else H
        rows,stats,conflict=merge(files,step)
        rec={"venue":venue,"symbol":sym,"sourceInterval":tf,"sources":stats,"conflictingTimestamps":conflict,"outputs":[]}
        for tag,upper,anchor,series in [(tf,step,0,rows)]+[(tag,u,a,list(aggregate(rows,step,u,a))) for tag,u,a in ([("15m",3*M,0)] if step==M else [("4h",4*H,0),("6h",6*H,0),("12h",12*H,0),("1d",D,0),("1w",7*D,4*D)])]:
            rel=f"{venue}/{sym}/{tag}.jsonl.gz"
            meta=coverage(series,upper,anchor);meta.update({"interval":tag,"path":rel,"sha256":write_series(output,rel,series),"derived":upper!=step})
            rec["outputs"].append(meta)
        rowsout.append(rec)
        print(venue,sym,tf,len(rows),"conflict",conflict,flush=True)
    for label,p in refs:
        info={"source":label,"sha256":sha(p),"bytes":p.stat().st_size}
        if "funding" in label.lower() and "historical" not in label:
            data=json.loads(p.read_bytes());times=set();duplicate=invalid=outside=0
            for r in data:
                try:
                    t=int(r["fundingTime"]);rate=Decimal(str(r["fundingRate"]))
                    if not rate.is_finite():raise ValueError()
                    duplicate+=t in times;times.add(t);outside+=not START<=t<END
                except (ValueError,KeyError,TypeError,ArithmeticError):invalid+=1
            info.update({"rows":len(data),"duplicateTime":duplicate,"invalid":invalid,"outsideAnnual":outside,"first":min(times) if times else None,"last":max(times) if times else None})
        refout.append(info)
    bykey={(x["venue"],x["symbol"],x["sourceInterval"]):x for x in rowsout}
    missing=[{"venue":v,"symbol":s,"interval":tf} for s in symbols if s not in STOCK for v in ("ASTER","BINANCE") for tf in ("5m","1h") if (v,s,tf) not in bykey]
    doc={"schema":"stable4-gpt03-public-data/v1","status":"PARTIAL_ARCHIVE_COVERAGE_REVIEW_ONLY","sourceClass":"PUBLIC_ARCHIVE_NOT_SIGNED_NOT_EXECUTABLE","orderAuthority":False,"window":[START,END],"barFields":FIELDS,"availabilityRule":"closeTime < decisionTime; timestamps UTC ms; no fill-forward","venueSymbolsObserved":symbols,"adoptionUniverseCertified":False,"groups":rowsout,"rawReferenceFiles":refout,"missingVenueSeries":missing,"limits":["Archived source names indicate venue; raw fetch provenance not independently certified","Conflicting overlapping timestamps are excluded, not reconciled by price guessing","Stock zero-volume bars are not executable; Yahoo underlying references separate, no paired L2 coverage","Incomplete higher timeframes omitted; weekly Monday UTC anchor","Binary64 normalized values; raw archive retained for exact source strings","No full warmup certification; per-series warmup counts provided","Missing feeds remain blocked; publisher-checksummed Binance monthly archive used when supplied"]}
    payload=(json.dumps(doc,sort_keys=True,separators=(",",":"))+"\n").encode()
    (output/"data-manifest.json").write_bytes(payload)
    report.write_bytes(payload)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("archive","binance","output","report"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--verified",type=Path)
    p.add_argument("--aster-gaps",type=Path)
    a=p.parse_args();run(a.archive,a.binance,a.output,a.report,a.verified,a.aster_gaps)
