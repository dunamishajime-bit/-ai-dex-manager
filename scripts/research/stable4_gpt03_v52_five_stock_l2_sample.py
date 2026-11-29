"""Bounded 5-stock 1-hour public archive capture and causal source-book hypothesis.
No synthetic order fills, no full-year claims. Reuse pinned strict book logic.
"""
import argparse,bisect,collections,datetime,hashlib,json,sys,time,urllib.request,urllib.error
from pathlib import Path
from decimal import Decimal
from stable4_v52_public_paired_onehour_l2_book_rebuild_hypothesis import StrictBook
HOST="https://api.cryptohftdata.com/download?file="
NS=1000000000;AGE=1500000000
def sha(b):return hashlib.sha256(b).hexdigest()
def capture(rows,out):
    assert len(rows)==10 and sum(r["fileByteLength"] for r in rows)<=16*1024*1024
    files={}
    for r in rows:
        assert r["status"]=="PARQUET_MAGIC_HEADER_ONLY"
        key=(r["symbol"],r["venue"]);p=out/(key[0]+"-"+key[1]+".parquet")
        if p.exists():raw=p.read_bytes()
        else:
            req=urllib.request.Request(HOST+r["datasetFile"],headers={"User-Agent":"DisDexBoundedPublicL2Research/1.0"})
            with urllib.request.urlopen(req,timeout=30) as resp:raw=resp.read(r["fileByteLength"]+1)
            if len(raw)!=r["fileByteLength"] or raw[:4]!=b"PAR1" or raw[-4:]!=b"PAR1":raise ValueError("archive size/magic mismatch "+str(key))
            with p.open("xb") as f:f.write(raw)
            time.sleep(1.2)
        if len(raw)!=r["fileByteLength"] or raw[:4]!=b"PAR1" or raw[-4:]!=b"PAR1":raise ValueError("local size/magic mismatch")
        files[key]={"name":p.name,"bytes":len(raw),"sha256":sha(raw),"datasetFile":r["datasetFile"]}
        print("ACQUIRED",key,len(raw),flush=True)
    return files
def source_book(db,p,market,venue,start):
    raw=db.execute("""SELECT received_time,event_type,first_update_id,final_update_id,prev_final_update_id,last_update_id,side,price,quantity,symbol FROM read_parquet(?) ORDER BY received_time,event_type,side,price""",[str(p)]).fetchall()
    packs=collections.defaultdict(list)
    for row in raw:
        if row[-1]!=market or not start<=row[0]<start+3600*NS:raise ValueError("market/hour mismatch")
        packs[row[0]].append(row[:-1])
    if not packs:raise ValueError("empty parquet")
    book=StrictBook();events=collections.Counter();states=[];effective=None;invalid=0
    for t,rs in sorted(packs.items()):
        if venue=="ASTER":
            kinds={r[1] for r in rs}
            try:
                if kinds=={"snapshot"}:status=book.snapshot(t,rs)
                elif kinds=={"update"}:status=book.update(t,rs)
                else:
                    book.valid=False;status="MIXED_CLOCK_INVALID"
                q=book.quote()
                # Ignore duplicate snapshots and skipped deltas for freshness.
                if q is not None and status in ("FRESH_REINITIALIZED_SNAPSHOT","CONTIGUOUS_DELTA_APPLIED"):effective=t
                if q is None:effective=None
            except ValueError as e:
                book.valid=False;q=None;effective=None;status="INVALID_PACKET:"+str(e);invalid+=1
        else:
            try:
                if len(rs)!=40 or sum(r[6]=="bid" for r in rs)!=20 or any(r[1]!="snapshot" for r in rs) or len({r[5] for r in rs})!=1:raise ValueError("XYZ_SNAPSHOT_GRAIN")
                levels=book._levels(rs)
                if any(q<=0 for _,_,q in levels):raise ValueError("XYZ_ZERO_QTY")
                bid=max(p for s,p,q in levels if s=="bid");ask=min(p for s,p,q in levels if s=="ask")
                if bid>=ask:raise ValueError("XYZ_CROSSED")
                q=(bid,ask);effective=t;status="XYZ_VALID_SNAPSHOT"
            except ValueError as e:q=None;effective=None;status="INVALID_PACKET:"+str(e);invalid+=1
        events[status]+=1;states.append((t,effective if q is not None else None))
    return {"rows":len(raw),"receivedClocks":len(packs),"invalidPackets":invalid,"events":dict(events),"first":min(packs),"last":max(packs),"state":states}
def fresh(states,now):
    # latest as-of receipt, not nearest; effective time advances only on accepted observation
    i=bisect.bisect_right(states,(now,float("inf")))-1
    if i<0:return False
    effective=states[i][1]
    return effective is not None and 0<=now-effective<=AGE
def main():
    p=argparse.ArgumentParser()
    for n in ("header","output","reader","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();h=a.header.read_bytes();d=json.loads(h)
    assert d["sampleDateUtc"]=="2026-09-09" and d["sampleHourUtc"]==16 and len(d["pairedHeaderSymbols"])==5
    a.output.mkdir(parents=True,exist_ok=True)
    files=capture(d["results"],a.output)
    sys.path.insert(0,str(a.reader));import duckdb
    db=duckdb.connect(":memory:")
    start=int(datetime.datetime(2026,9,9,16,tzinfo=datetime.timezone.utc).timestamp())*NS
    cases=[]
    for s in d["pairedHeaderSymbols"]:
        streams={}
        for v in ("ASTER","HYPERLIQUID_XYZ"):
            f=files[s,v];path=a.output/f["name"]
            if sha(path.read_bytes())!=f["sha256"]:raise ValueError("source hash changed")
            streams[v]=source_book(db,path,s+"USDT" if v=="ASTER" else "xyz:"+s,v,start)
        counters=collections.Counter();longest=run=0
        # Integer-index lookup avoids comparing None to numbers when exact receive time occurs.
        clocks={v:[x[0] for x in st["state"]] for v,st in streams.items()}
        for i in range(3600):
            t=start+i*NS;ok={}
            for v,st in streams.items():
                j=bisect.bisect_right(clocks[v],t)-1
                e=st["state"][j][1] if j>=0 else None
                ok[v]=e is not None and 0<=t-e<=AGE
                counters[v]+=int(ok[v])
            both=all(ok.values());counters["both"]+=int(both)
            run=0 if both else run+1;longest=max(longest,run)
        for st in streams.values():del st["state"]
        cases.append({"symbol":s,"sources":{v:files[s,v] for v in streams},"profile":streams,"freshSeconds":dict(counters),"pairedFreshPct":counters["both"]/36,"longestPairedUnavailableSeconds":longest})
        print("AUDITED",s,dict(counters),flush=True)
    result={"schema":"gpt03-v52-five-stock-paired-source-book-sample/v1","headerReceiptSha256":sha(h),"sampleHourUtc":"2026-09-09T16:00:00Z","strictBookCodeSha256":sha(Path("scripts/research/stable4_v52_public_paired_onehour_l2_book_rebuild_hypothesis.py").read_bytes()),"duckdbVersion":duckdb.__version__,"files":len(files),"bytes":sum(f["bytes"] for f in files.values()),"cases":cases,"nativeV52EntryReplayComplete":False,"actualVenueFillCertified":False,"fullAnnualL2Certified":False,"orderAuthority":False,"limits":["Single source hour, third-party public archive only. StrictBook absolute delta semantics is a hypothesis. Same-clock mixed packets invalid, stale/duplicate packets cannot extend effective freshness.","One-second as-of received timestamps with 1500ms necessary freshness, not full V13D/V11EQ decision, reference/queue/hedge or actual fill proof. No interpolation or price substitution."]}
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(result,f,sort_keys=True,indent=2);f.write("\n")
if __name__=="__main__":main()
