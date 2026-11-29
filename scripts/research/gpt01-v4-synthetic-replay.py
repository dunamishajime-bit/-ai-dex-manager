"""Run V4 research-only artificial market replay on previously pinned R21 synthetic tapes."""
import argparse,gzip,json,hashlib,subprocess
from pathlib import Path
H=3600000; M=300000; START=1759276800000
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write_gz(p,rows):
    with p.open("wb") as f:
        with gzip.GzipFile(fileobj=f,filename="",mode="wb",mtime=0) as g:
            for row in rows:g.write((json.dumps(row,separators=(",",":"),allow_nan=False)+"\n").encode())
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("tape",type=Path);ap.add_argument("r21",type=Path);ap.add_argument("work",type=Path);ap.add_argument("out",type=Path)
    a=ap.parse_args()
    scenario=json.loads((a.tape/"scenario.json").read_text())
    assert scenario["fundingPolicy"]=="SYNTHETIC_NO_FUNDING_BY_DESIGN"
    assert scenario["start"]==START
    for d in ("aster-public-v3-h1-early","aster-public-v3-h1","aster-public-v3-5m-prefix","aster-public-v3-5m-suffix"):
        (a.work/d).mkdir(parents=True,exist_ok=True)
    pins={}
    for f in sorted(a.tape.glob("*.json.gz")):
        x=json.loads(gzip.decompress(f.read_bytes()));sym=f.name.split(".")[0]+"USDT";pins[f.name]=sha(f)
        def rows(key,clock,width):
            for i,r in enumerate(x[key]):
                t=x[clock]+i*width;o,h,l,c,v=r[:5]
                yield [t,o,h,l,c,v,t+width-1,v*c]
        hh=list(rows("h","startH",H))
        mm=list(rows("m","startM",M))
        for d,data in (("aster-public-v3-h1-early",[r for r in hh if r[0]<START]),("aster-public-v3-h1",[r for r in hh if r[0]>=START]),("aster-public-v3-5m-prefix",mm[:len(mm)//2]),("aster-public-v3-5m-suffix",mm[len(mm)//2:])):
            write_gz(a.work/d/(sym+"-synthetic.jsonl.gz"),data)
    (a.work/"scenario.json").write_text(json.dumps({"scenario":scenario,"inputPins":pins,"quoteVolumeConvention":"synthetic H1 close times synthetic H1 volume; not exchange evidence","funding":"ABSENT_BY_DESIGN","warmupLimitation":"10-day source warmup; first 259 clocks blocked by 499 closed H1 requirement"},indent=2),encoding="utf-8")
    entry=a.out/"entry";exit=a.out/"exit";entry.mkdir(parents=True,exist_ok=True)
    subprocess.run(["node","--import","tsx","scripts/research/gpt01-v4-native-annual-entry.ts",str(a.work),str(a.r21),str(entry)],check=True)
    unique={}
    for f in sorted(entry.glob("T03-entry-20*.json.gz")):
        d=json.loads(gzip.decompress(f.read_bytes()))
        for r in d["records"]:
            if r["status"]!="OBSERVED":continue
            for c in r["candidates"]:
                k="|".join(str(c[z]) for z in ("symbol","route","effectiveSide","eligibleEntryTs"))
                if k not in unique:
                    atr=r["entryAtrByCandidate"].get(k)
                    assert atr is not None,k
                    unique[k]={"key":k,"firstObservedTs":r["t"],"entryEligibleTs":c["eligibleEntryTs"],"firstObservedAtEligibleClock":r["t"]==c["eligibleEntryTs"],"candidate":c,"entryAtr":atr,"status":"ENTRY_CANDIDATE_NOT_ADMISSION_NOT_FILL"}
    f=entry/"T03-unique-candidates.json.gz"
    f.write_bytes(gzip.compress(json.dumps({"schema":"gpt01-v4-synthetic-candidates/v1","orderAuthority":False,"venueFillCertified":False,"candidates":list(unique.values())},allow_nan=False).encode(),mtime=0))
    (a.out/"scenario.json").write_bytes((a.work/"scenario.json").read_bytes())
    subprocess.run(["node","--import","tsx","scripts/research/gpt01-v4-annual-exit-model.ts",str(a.work),str(f),str(exit),"SYNTHETIC_NO_FUNDING"],check=True)
    print("V4_SYNTHETIC_COMPLETE",scenario["regime"],len(unique),flush=True)
if __name__=="__main__":main()
