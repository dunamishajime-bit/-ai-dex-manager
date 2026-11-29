"""Backtrack a bounded four prior hours for META/MSFT, then replay causally.
Separate source availability diagnostic; does not certify annual native V52.
"""
import argparse,bisect,collections,datetime,hashlib,json,sys,time,urllib.request,urllib.error
from pathlib import Path
from stable4_v52_public_paired_onehour_l2_book_rebuild_hypothesis import StrictBook
from stable4_gpt03_v52_five_stock_l2_sample import source_book
URL="https://api.cryptohftdata.com/v1/download?file="
NS=10**9;H=3600*NS;AGE=1500000000
START=int(datetime.datetime(2026,9,9,16,tzinfo=datetime.timezone.utc).timestamp())*NS
def digest(b):return hashlib.sha256(b).hexdigest()
def check(p,expected):
    b=p.read_bytes()
    if digest(b)!=expected or b[:4]!=b"PAR1" or b[-4:]!=b"PAR1":raise ValueError("source pin "+p.name)
def read_hour(db,p,s,h):
    rows=db.execute("""SELECT received_time,event_type,first_update_id,final_update_id,prev_final_update_id,last_update_id,side,price,quantity,symbol FROM read_parquet(?) ORDER BY received_time,event_type,side,price""",[str(p)]).fetchall()
    low=START+(h-16)*H
    if any(not low<=r[0]<low+H or r[-1]!=s+"USDT" for r in rows):raise ValueError("hour/market mismatch")
    return rows
def process(book,rows,effective):
    packets=collections.defaultdict(list);counts=collections.Counter();states=[]
    for r in rows:packets[r[0]].append(r[:-1])
    for t,rs in sorted(packets.items()):
        try:
            kinds={r[1] for r in rs}
            if kinds=={"snapshot"}:status=book.snapshot(t,rs)
            elif kinds=={"update"}:status=book.update(t,rs)
            else:book.valid=False;status="MIXED_CLOCK_INVALID"
            quote=book.quote()
            if quote is not None and status in ("FRESH_REINITIALIZED_SNAPSHOT","CONTIGUOUS_DELTA_APPLIED"):effective=t
            if quote is None:effective=None
        except ValueError as e:
            book.valid=False;effective=None;status="INVALID_PACKET:"+str(e)
        counts[status]+=1;states.append((t,effective))
    return effective,states,dict(counts)
def acquire(s,h,out):
    path=f"aster_futures/2026-09-09/{h:02d}/{s}USDT_orderbook.parquet"
    dest=out/f"{s}-{h:02d}.parquet"
    # Max 4 MiB per file, eight files; no retries or bulk acquisition.
    try:
        with urllib.request.urlopen(urllib.request.Request(URL+path,headers={"User-Agent":"DisDexBoundedL2Research/1.0"}),timeout=30) as resp:
            raw=resp.read(4*1024*1024+1)
        if len(raw)>4*1024*1024 or raw[:4]!=b"PAR1" or raw[-4:]!=b"PAR1":return {"hour":h,"datasetFile":path,"status":"SIZE_OR_FORMAT_NOT_ACCEPTED"}
        with dest.open("xb") as f:f.write(raw)
        return {"hour":h,"datasetFile":path,"status":"ACQUIRED","name":dest.name,"sha256":digest(raw),"bytes":len(raw)}
    except urllib.error.HTTPError as e:return {"hour":h,"datasetFile":path,"status":"HTTP_ERROR","httpStatus":e.code}
    except (urllib.error.URLError,TimeoutError) as e:return {"hour":h,"datasetFile":path,"status":"NETWORK_ERROR","errorType":type(e).__name__}
def main():
    p=argparse.ArgumentParser()
    for n in ("root","reader","sample","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();base=a.sample.read_bytes();d=json.loads(base)
    prior=json.loads((a.root/"preceding-hour/capture-receipt.json").read_bytes())
    out=a.root/"backtrack-v1";out.mkdir(exist_ok=False)
    sys.path.insert(0,str(a.reader));import duckdb
    db=duckdb.connect(":memory:");cases=[];stopped=False;total=0
    for s in ("META","MSFT"):
        orig=next(x for x in d["cases"] if x["symbol"]==s)
        old=next(x for x in prior if x["symbol"]==s)
        p15=a.root/"preceding-hour"/(s+"-ASTER.parquet");check(p15,old["sha256"])
        p16=a.root/orig["sources"]["ASTER"]["name"];check(p16,orig["sources"]["ASTER"]["sha256"])
        xp=a.root/orig["sources"]["HYPERLIQUID_XYZ"]["name"];check(xp,orig["sources"]["HYPERLIQUID_XYZ"]["sha256"])
        paths={15:p15,16:p16};receipts=[]
        for h in range(14,10,-1):
            if stopped:break
            r=acquire(s,h,out);total+=1;receipts.append(r)
            if r.get("httpStatus")==429:stopped=True;break
            if r["status"]!="ACQUIRED":break
            pth=out/r["name"];check(pth,r["sha256"]);paths[h]=pth
            counts=db.execute("SELECT event_type,count(*) FROM read_parquet(?) GROUP BY event_type",[str(pth)]).fetchall()
            r["eventRows"]=dict(counts)
            print(s,h,r["eventRows"],flush=True)
            if r["eventRows"].get("snapshot",0):break
            time.sleep(1.2)
        book=StrictBook();eff=None;states=[];hours=[]
        for h in sorted(paths):
            rows=read_hour(db,paths[h],s,h)
            eff,ss,counts=process(book,rows,eff);states.extend(ss)
            hours.append({"hour":h,"rows":len(rows),"events":counts,"validAtEnd":book.valid})
        xyz=source_book(db,xp,"xyz:"+s,"HYPERLIQUID_XYZ",START)["state"]
        clocks=[r[0] for r in states];xc=[r[0] for r in xyz];c=collections.Counter()
        for i in range(3600):
            t=START+i*NS
            j=bisect.bisect_right(clocks,t)-1;k=bisect.bisect_right(xc,t)-1
            x=states[j][1] if j>=0 else None;y=xyz[k][1] if k>=0 else None
            af=x is not None and 0<=t-x<=AGE;hf=y is not None and 0<=t-y<=AGE
            c["ASTER"]+=int(af);c["XYZ"]+=int(hf);c["both"]+=int(af and hf)
        cases.append({"symbol":s,"additionalReceipts":receipts,"hours":hours,"freshSeconds":dict(c),"initialSnapshotsApplied":book.reset_count})
        print("RESULT",s,dict(c),"snapshots",book.reset_count,flush=True)
    result={"schema":"gpt03-v52-bounded-initial-book-backtrack/v1","sampleAuditSha256":digest(base),"maxAdditionalRequests":8,"actualRequests":total,"stoppedOn429":stopped,"cases":cases,"fullAnnualL2Certified":False,"nativeV52EntryReplayComplete":False,"orderAuthority":False,"limits":["Backtrack at most four additional contiguous hours per symbol; if missing or rate limited do not skip across gap. No book state inferred from empty book. Prior source updates and snapshot hypothesis only, no native fills."]}
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(result,f,sort_keys=True,indent=2);f.write("\n")
if __name__=="__main__":main()
