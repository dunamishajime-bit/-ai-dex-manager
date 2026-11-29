"""Bounded public ASTER gap retrieval; no authentication, no account or order APIs."""
import argparse,gzip,hashlib,json,threading,time,urllib.request,urllib.parse,urllib.error
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from datetime import datetime,timezone
BASE="https://fapi.asterdex.com/fapi/v3/klines"
M=300000;H=3600000;D=24*H
START=int(datetime(2025,10,1,tzinfo=timezone.utc).timestamp()*1000)
END=int(datetime(2026,10,1,tzinfo=timezone.utc).timestamp()*1000)
STOCK={"AMZNUSDT","METAUSDT","MSFTUSDT","NVDAUSDT","TSLAUSDT"}
LOCK=threading.Lock();STOP=threading.Event();NEXT=0.
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def missing_chunks(times,start,end,step,limit=1000):
    present=set(times);a=start
    while a<end:
        if a in present:a+=step;continue
        b=a
        while b<end and b not in present and b-a<limit*step:b+=step
        yield a,b
        a=b
def rate_gate():
    global NEXT
    with LOCK:
        delay=max(0,NEXT-time.monotonic())
        if delay:time.sleep(delay)
        NEXT=time.monotonic()+.34
    return not STOP.is_set()
def fetch(task,out):
    sym,tf,a,b=task;step=M if tf=="5m" else H
    name=f"{sym}-{tf}-{a}-{b}.json"
    info={"symbol":sym,"interval":tf,"start":a,"end":b,"name":name,"endpoint":BASE}
    target=out/name
    if target.exists():return {**info,"status":"EXISTING_WITHOUT_CHECKPOINT"}
    if not rate_gate():return {**info,"status":"RATE_LIMIT_ABORTED"}
    params={"symbol":sym,"interval":tf,"startTime":a,"endTime":b-1,"limit":(b-a)//step}
    try:
        req=urllib.request.Request(BASE+"?"+urllib.parse.urlencode(params),headers={"User-Agent":"DisDexOfflineMarketGapReview/1.0"})
        with urllib.request.urlopen(req,timeout=20) as response:raw=response.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError("oversize")
        rows=json.loads(raw)
        if not isinstance(rows,list):raise ValueError("unexpected payload")
        times=[]
        for x in rows:
            if not isinstance(x,list) or len(x)<7:raise ValueError("invalid row")
            t=int(x[0]);e=int(x[6])
            if not a<=t<b or t%step or e!=t+step-1:raise ValueError("out of window")
            times.append(t)
        if times!=sorted(set(times)):raise ValueError("duplicate or reversed")
        if times:
            with target.open("xb") as f:f.write(raw)
        return {**info,"status":"ROWS" if times else "EMPTY","rows":len(rows),"first":times[0] if times else None,"last":times[-1] if times else None,"sha256":hashlib.sha256(raw).hexdigest()}
    except urllib.error.HTTPError as e:
        if e.code in (418,429):STOP.set()
        return {**info,"status":"HTTP_"+str(e.code)}
    except Exception as e:return {**info,"status":"ERROR_"+type(e).__name__}
def main():
    p=argparse.ArgumentParser()
    for n in ("source","public","output","manifest"):p.add_argument("--"+n,type=Path,required=True)
    args=p.parse_args();j=json.loads(args.source.read_bytes())
    args.output.mkdir(parents=True,exist_ok=True)
    checkpoint=args.output/"checkpoint.jsonl"
    tasks=[];series={}
    for g in j["groups"]:
        if g["venue"]!="ASTER":continue
        series[(g["symbol"],g["sourceInterval"])]=g["outputs"][0]["path"]
    for sym in j["venueSymbolsObserved"]:
        for tf in ("5m","1h"):
            step=M if tf=="5m" else H
            start=START-(7*D if tf=="5m" else 225*D) if sym not in STOCK else START
            present=set()
            rel=series.get((sym,tf))
            if rel:
                with gzip.open(args.public/rel,"rt",encoding="utf8") as f:
                    for line in f:
                        t=int(json.loads(line)[0])
                        if start<=t<END:present.add(t)
            tasks.extend((sym,tf,a,b) for a,b in missing_chunks(present,start,END,step))
    old={}
    if checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf8").splitlines():
            f=json.loads(line);key=(f["symbol"],f["interval"],f["start"],f["end"])
            if f["status"]=="ROWS" and sha(args.output/f["name"])!=f["sha256"]:raise ValueError("checkpoint digest mismatch")
            if f["status"] in ("ROWS","EMPTY"):old[key]=f
    pending=[t for t in tasks if t not in old]
    results=list(old.values())
    print("gap request count",len(tasks),"resume",len(old),"pending",len(pending),flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool,checkpoint.open("a",encoding="utf8",newline="\n") as f:
        futures=[pool.submit(fetch,t,args.output) for t in pending]
        for n,future in enumerate(as_completed(futures),1):
            r=future.result();results.append(r);f.write(json.dumps(r,sort_keys=True)+"\n");f.flush()
            if n%50==0 or n==len(pending):print("gap",n,"/",len(pending),"rows",sum(x.get("rows",0) for x in results),"rateLimited",STOP.is_set(),flush=True)
    results.sort(key=lambda x:(x["symbol"],x["interval"],x["start"]))
    d={"schema":"gpt03-aster-public-gap-fetch/v1","sourceClass":"PUBLIC_ASTER_GET_ONLY","orderAuthority":False,"requests":len(tasks),"results":results,"rateLimited":STOP.is_set(),"limitations":["No signed account APIs, no inference from empty response, no substitute venue","Requested exact 225-day crypto H1 and seven-day M5 prehistory; strategy readiness requires separate source checks"]}
    body=(json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode()
    args.manifest.write_bytes(body);(args.output/"archive-manifest.json").write_bytes(body)
if __name__=="__main__":main()
