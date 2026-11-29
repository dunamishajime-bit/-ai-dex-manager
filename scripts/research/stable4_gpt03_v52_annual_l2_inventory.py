"""Exact annual V52 acquisition inventory: existing verified files, unacquired hours.
A file's presence or candle history is not initialized-book or execution coverage.
"""
import argparse,ast,collections,datetime,gzip,hashlib,json
from pathlib import Path
from zoneinfo import ZoneInfo
START=1759276800000;END=1790812800000;H=3600000
SYMS=("AMZN","META","MSFT","NVDA","TSLA")
VENUES=("ASTER","HYPERLIQUID_XYZ")
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
def key(s,v,t):
    market=s+"USDT" if v=="ASTER" else "xyz:"+s
    folder="aster_futures" if v=="ASTER" else "hyperliquid_futures"
    d=datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc)
    return f"{folder}/{d:%Y-%m-%d}/{d:%H}/{market}_orderbook.parquet"
def calendar(path):
    tree=ast.parse(path.read_text(encoding="utf8"));out={}
    for stmt in tree.body:
        if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name) and stmt.targets[0].id in ("HOLIDAYS","EARLY"):
            out[stmt.targets[0].id]=ast.literal_eval(stmt.value)
    if set(out)!={"HOLIDAYS","EARLY"}:raise ValueError("calendar constants")
    return out
def hour_type(t,c):
    zone=ZoneInfo("America/New_York");d=datetime.datetime.fromtimestamp(t/1000,zone);day=d.date();ds=day.isoformat()
    if day.weekday()>=5 or ds in c["HOLIDAYS"]:return "OFFSESSION_OR_POSITION_MARK"
    a=datetime.datetime(day.year,day.month,day.day,9,30,tzinfo=zone).timestamp()*1000
    b=datetime.datetime(day.year,day.month,day.day,13 if ds in c["EARLY"] else 16,tzinfo=zone).timestamp()*1000
    if t<b and t+H>a:return "REGULAR_SESSION_INTERSECT"
    if t+H<=a and t+H>a-H:return "PRE_SESSION_SEED_SEARCH"
    return "OFFSESSION_OR_POSITION_MARK"
def main():
    p=argparse.ArgumentParser()
    for n in ("root","old-root","docs","calendar","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();docs=a.docs;root=a.root/"v52-five-stock-l2-20260909-16";known={}
    def add(path,record):
        raw=path.read_bytes()
        if sha(raw)!=record["sha256"] or raw[:4]!=b"PAR1" or raw[-4:]!=b"PAR1":raise ValueError("local source mismatch")
        k=record["datasetFile"]
        if k in known:raise ValueError("duplicate capture")
        known[k]={"sha256":sha(raw),"bytes":len(raw)}
    sample=read(docs/"v52-five-stock-l2-sample-audit.json")
    for c in sample["cases"]:
        for r in c["sources"].values():add(root/r["name"],r)
    for r in read(root/"preceding-hour/capture-receipt.json"):
        if r["status"]=="FILE_ACQUIRED":add(root/"preceding-hour"/(r["symbol"]+"-ASTER.parquet"),r)
    back=read(docs/"v52-initial-book-backtrack-audit.json")
    for c in back["cases"]:
        for r in c["additionalReceipts"]:
            if r["status"]=="ACQUIRED":add(root/"backtrack-v1"/r["name"],r)
    old=read(docs.parent/"STABLE4_V52_PUBLIC_PAIRED_ONEHOUR_L2_PROFILE_20261128.json")
    for r in old["files"].values():add(a.old_root/r["localFilename"],r)
    if len(known)!=22:raise ValueError("expected 22 local source files")
    daily=read(docs/"v52-xyz-public-daily-observation.json")
    first={r["coin"].split(":")[1]:int(datetime.datetime.fromisoformat(r["firstObservedDayUtc"]).timestamp()*1000) for r in daily["results"]}
    c=calendar(a.calendar);counts=collections.Counter();rows=[];hourcounts=collections.Counter()
    for t in range(START,END,H):
        htype=hour_type(t,c);hourcounts[htype]+=1
        for s in SYMS:
            for v in VENUES:
                k=key(s,v,t);r={"path":k,"hourOpenTime":t,"symbol":s,"venue":v,"priority":htype,"beforeFirstObservedXyzDaily":v=="HYPERLIQUID_XYZ" and t<first[s],"status":"LOCAL_HASH_VERIFIED_FILE" if k in known else "NOT_ACQUIRED"}
                if k in known:r.update(known[k])
                counts[(htype,r["status"])]+=1;rows.append(r)
    assert len(rows)==87600 and sum(r["status"]=="LOCAL_HASH_VERIFIED_FILE" for r in rows)==22
    a.output.mkdir(exist_ok=False)
    ix=a.output/"annual-hourly-source-index.json.gz"
    with ix.open("xb") as f:
        with gzip.GzipFile(fileobj=f,mode="wb",filename="",mtime=0) as g:
            for r in rows:g.write((json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode())
    doc={"schema":"gpt03-v52-annual-l2-acquisition-inventory/v1","periodUtc":[START,END],"calendarSourceSha256":sha(a.calendar.read_bytes()),"calendarBasis":"Pinned synthetic research NY regular session calendar, not independently certified native session gate","hours":dict(hourcounts),"files":len(rows),"verifiedLocalFiles":len(known),"notAcquiredFiles":len(rows)-len(known),"localBytes":sum(r["bytes"] for r in known.values()),"coverageByPriority":[{"priority":k[0],"status":k[1],"count":v} for k,v in sorted(counts.items())],"index":{"path":ix.name,"sha256":sha(ix.read_bytes()),"bytes":ix.stat().st_size},"dailyFirstObservationNotListingProof":True,"requiredAdditionalClasses":["Prior initialized book before every continuous run; gap invalidation and exact sequence.","Contemporaneous reference quotes and prior NY session V11EQ snapshot.","Native maker/IOC/hedge and order lifecycle evidence; resident marks and stops."],"fullAnnualL2Certified":False,"orderAuthority":False,"limits":["Inventory is a comprehensive annual file-key grid, not provider-confirmed availability or mandatory download scope. Regular session priority is a diagnostic scheduling aid, not a native restriction or justification to omit overnight positions.","No assumption that all requested keys exist. Before first observed daily candle is not a certified listing date. Local file hash is not initialized-book coverage. Preperiod seed sources may also be required.","Do not bulk download until disk and provider access/rate constraints are addressed; no paid access, no credentials or account data."]}
    (a.output/"manifest.json").write_text(json.dumps(doc,sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
    print(json.dumps({k:v for k,v in doc.items() if k not in ("limits","requiredAdditionalClasses")},sort_keys=True),flush=True)
if __name__=="__main__":main()
