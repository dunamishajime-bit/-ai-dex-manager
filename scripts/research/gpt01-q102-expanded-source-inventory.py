"""Inventory all local ASTER H1 sources without replacing conflicting candles."""
import argparse,collections,datetime,gzip,hashlib,json,math
from pathlib import Path
H=3600000;START=1759276800000;END=1790812800000;N=225*24
def utc(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
def valid(r):
    try:
        t,o,h,l,c,v,ct,q=map(float,r[:8])
        return t==int(t) and int(t)%H==0 and ct==t+H-1 and all(math.isfinite(x) for x in (o,h,l,c,v,q)) and 0<l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0
    except (ValueError,TypeError,IndexError):return False
def main():
    ap=argparse.ArgumentParser();ap.add_argument("archive",type=Path);ap.add_argument("screen",type=Path);ap.add_argument("out",type=Path);a=ap.parse_args()
    screen=json.loads(a.screen.read_bytes());symbols=screen["symbols"];assert len(symbols)==20
    folders=["aster-public-v3-h1-early","aster-public-v3-h1","aster-public-v3-h1-q102-warmup","aster-public-v3-h1-q102-prewarm","aster-public-v3-h1-warmup"]
    origin=START-N*H;L=(END-origin)//H
    all_ready=[True]*((END-START)//H);rows=[];pins={}
    for sym in symbols:
        by={};bad=set();invalid=0;conflicts=0;duplicates=0
        for folder in folders:
            for p in sorted((a.archive/folder).glob(sym+"-1h-*")):
                if not p.is_file() or not (p.name.endswith(".json") or p.name.endswith(".jsonl") or p.name.endswith(".jsonl.gz")):continue
                raw=p.read_bytes();pins[folder+"/"+p.name]=hashlib.sha256(raw).hexdigest()
                decoded=gzip.decompress(raw) if p.name.endswith(".gz") else raw
                data=json.loads(decoded) if p.name.endswith(".json") else (json.loads(l) for l in decoded.splitlines() if l.strip())
                for r in data:
                    t=int(r[0])
                    if not origin<=t<END:continue
                    if not valid(r):
                        invalid+=1;bad.add(t);by.pop(t,None);continue
                    if t in bad:continue
                    v=tuple(map(float,r[:8]))
                    if t in by:
                        if by[t]!=v:conflicts+=1;bad.add(t);by.pop(t,None)
                        else:duplicates+=1
                    else:by[t]=v
        pref=[0]
        for t in range(origin,END,H):pref.append(pref[-1]+int(t not in by))
        ready=[];run=0;longest=0
        for i in range(L):
            if origin+i*H in by:run+=1;longest=max(longest,run)
            else:run=0
            if i<N:continue
            ok=pref[i]-pref[i-N]==0 and origin+i*H in by
            all_ready[i-N] &= ok
            if ok:ready.append(origin+i*H)
        row={"symbol":sym,"validHours":len(by),"invalidObservations":invalid,"conflictHours":conflicts,"identicalDuplicates":duplicates,"firstValidUtc":utc(min(by)) if by else None,"lastValidUtc":utc(max(by)) if by else None,"longestContiguousHours":longest,"readyClocks":len(ready),"firstReadyUtc":utc(ready[0]) if ready else None}
        rows.append(row);print(json.dumps(row))
    rr={"schema":"gpt01-q102-local-archive-expanded-readiness/v1","periodUtc":[utc(START),utc(END)],"warmupOriginUtc":utc(origin),"requiredHours":N,"symbols":rows,"inputPins":pins,"readyClocks":sum(all_ready),"blockedClocks":len(all_ready)-sum(all_ready),"firstReadyUtc":utc(START+all_ready.index(True)*H) if any(all_ready) else None,"note":"Local archive inventory only. All conflicts rejected; current open requires valid whole bar in this stricter retrospective coverage arm. No strategy execution or synthetic/Binance substitution. Does not establish venue history availability beyond local archives.","orderAuthority":False,"fullAnnualReplay":False}
    a.out.write_text(json.dumps(rr,indent=2)+"\n",encoding="utf-8")
    print("TOTAL",rr["readyClocks"],rr["blockedClocks"],rr["firstReadyUtc"])
if __name__=="__main__":main()
