"""Exact missing H1 clock inventory for IDLE R26; no cross-venue substitution."""
import gzip,json,hashlib,sys,collections,datetime
from pathlib import Path
archive,shared,out=map(Path,sys.argv[1:4])
H,M=3600000,300000
root=Path(__file__).resolve().parents[2]/"docs/research/gpt02-secondary-20261129"
def sha(b):return hashlib.sha256(b).hexdigest()
def rows(b):return [json.loads(x) for x in gzip.decompress(b).splitlines()]
def utc(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
mraw=(shared/"data-manifest.json").read_bytes()
m=json.loads(mraw);pins={x["path"]:x["sha256"] for g in m["groups"] for x in g["outputs"]}
src=(root/"integration-tapes/IDLE-candidates.jsonl.gz").read_bytes()
old=rows(src);unknown=[x for x in old if x["latestGate"].get("status")=="MISSING_OR_INVALID_INPUT"]
assert len(unknown)==60 and sum(x["r26"]["retained"] for x in unknown)==51
sources={};maps={};m5maps={}
for sym in ("TAOUSDT","BTCUSDT"):
    p=archive/"aster-public-v3-h1"/f"{sym}-1h-20250924-20261001.jsonl.gz"
    b=p.read_bytes();o={int(x[0]):x for x in rows(b)}
    rp=f"ASTER/{sym}/1h.jsonl.gz";a=(shared/rp).read_bytes();assert sha(a)==pins[rp]
    q={int(x[0]):x for x in rows(a)}
    maps[sym]=set(o)|set(q)
    mp=f"ASTER/{sym}/5m.jsonl.gz";mb=(shared/mp).read_bytes();assert sha(mb)==pins[mp]
    mm={int(x[0]):x for x in rows(mb)}
    m5maps[sym]=mm
    sources[sym]={"originalH1Sha256":sha(b),"sharedH1Sha256":sha(a),"sharedM5Sha256":sha(mb),"firstAvailableH1":utc(min(maps[sym])),"firstAvailableM5":utc(min(mm))}
result=[];all_missing=set()
for x in unknown:
    t=x["entryTs"];missing=[]
    for sym in maps:
        for u in range(t-84*H,t,H):
            if u not in maps[sym]:
                n=sum(v in m5maps[sym] for v in range(u,u+H,M))
                missing.append({"symbol":sym,"openTs":u,"availableM5":n})
                all_missing.add((sym,u,n))
    assert missing,x["id"]
    result.append({"id":x["id"],"symbol":x["symbol"],"entryTs":t,"entryUtc":utc(t),"archivedRetained":x["r26"]["retained"],"originalReason":x["latestGate"]["reason"],"missing":missing,"allMissingHoursHave12M5":all(z["availableM5"]==12 for z in missing),"admission":"UNRESOLVED_NO_IMPUTATION"})
r={"schema":"gpt02-idle-unresolved-clock-audit/v1","orderAuthority":False,"sourceSha":"41a7674285f6db85714d7030beac9c7c458655ff","sharedManifestSha256":sha(mraw),"candidateSha256":sha(src),"sources":sources,"unknownCandidates":len(result),"retainedUnknown":sum(x["archivedRetained"] for x in result),"uniqueMissingH1":len(all_missing),"uniqueMissingH1With12M5":sum(n==12 for _,_,n in all_missing),"fullyM5RecoverableCandidateWindows":sum(x["allMissingHoursHave12M5"] for x in result),"missingBySymbol":dict(collections.Counter(sym for sym,_,_ in all_missing)),"missingM5CoverageCounts":dict(collections.Counter(str(n) for _,_,n in all_missing)),"rows":result,"limitations":["84h source window inventory; no H1 synthesis or Binance substitution. Even full M5 aggregation does not establish exact native H1 parity.","Retains frozen candidates and UNKNOWN results; archived retained does not mean current exact gate PASS."]}
with out.open("x",encoding="utf8",newline="\n") as f:json.dump(r,f,indent=2);f.write("\n")
print(json.dumps({k:v for k,v in r.items() if k!="rows"}))
