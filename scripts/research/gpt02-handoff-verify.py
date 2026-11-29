"""Verify immutable GPT02 integration tapes without PC-only archives or venue APIs."""
import gzip,hashlib,json,sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[2]/"docs/research/gpt02-secondary-20261129"
START,END,H,M=1759276800000,1790812800000,3600000,300000
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_text(encoding="utf8"))
def verify(folder,real):
    m=read(folder/"manifest.json");assert m["orderAuthority"] is False and m["fullNativeSevenRunnerBt"] is False
    data={}
    for r in m["files"]:
        name=r["file"];b=(folder/name).read_bytes();raw=gzip.decompress(b)
        assert sha(b)==r["gzipSha256"] and sha(raw)==r["decodedSha256"],name
        rows=[json.loads(l) for l in raw.splitlines() if l]
        assert len(rows)==r["sourceRows" if real else "rows"],name
        data[name]=rows
    return m,data
def key(r):return (r["symbol"],r["entryTs"])
def main():
    m,d=verify(ROOT/"integration-tapes",True)
    count=Counter();obs=Counter();fund=0
    for runner in ("IDLE","FET","HYPE"):
        cs=d[runner+"-candidates.jsonl.gz"];o=d[runner+"-observations.jsonl.gz"];f=d["funding-v1-"+runner+"-funding.jsonl.gz"]
        assert len({key(x) for x in cs})==len(cs)==len(f)
        assert {key(x) for x in cs}=={key(x) for x in f}
        assert all(START<=x["entryTs"]<END for x in cs)
        assert all(START<=x["at"]<END for x in o)
        assert all(x["officialFill"] is None for x in f)
        assert all(x["entryTs"]<e["atMs"]<x["exitTs"] for x in f for e in x["fundingEvents"])
        fund+=sum(len(x["fundingEvents"]) for x in f)
        if runner!="FET":
            ex=d["M5-exits-v2-"+runner+"-m5-exits.jsonl.gz"]
            assert {key(x) for x in cs}=={key(x) for x in ex}
        count[runner]=len(cs);obs[runner]=len(o)
    assert dict(count)=={"IDLE":849,"FET":11,"HYPE":27}
    assert dict(obs)=={"IDLE":43800,"FET":8760,"HYPE":1460}
    assert fund==8522
    # Coverage rows are not V52 trade candidates; do not convert them into trades.
    cov=[x for name,x in d.items() if name.startswith("V52-")]
    assert len(cov)==5 and all(len(x)==105120 for x in cov)
    del d,cov
    a,z=verify(ROOT/"aligned-synthetic-handoff",False)
    assert (a["start"],a["end"],a["seed"],a["warmupDays"])==(START,END,202611272401,10)
    n=0;nn=0
    for regime in ("BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL"):
        cs=z[regime+"-candidates.jsonl.gz"];os=z[regime+"-observations.jsonl.gz"]
        assert len(os)==54020
        assert len({x["id"] for x in cs})==len(cs)
        assert all(START<=x["entryTs"]<END and not x["fundingEvents"] for x in cs)
        assert all(x["exitTs"] is None or x["entryTs"]<=x["exitTs"]<=END for x in cs)
        assert all(START<=x["atMs"]<END for x in os)
        n+=len(cs);nn+=len(os)
    assert (n,nn)==(16107,324120)
    proof=read(ROOT/"gpt03-shared-replay-proof.json")
    assert proof["byteExactOutputCount"]==6 and proof["walletRecalculationRequired"] is False
    w=read(ROOT/"annual-wallet-v2-summary.json")
    assert w["orderAuthority"] is False and w["fullNativeSevenRunnerBt"] is False and len(w["results"])==16
    v=read(ROOT/"v52-annual-synthetic-summary.json")
    assert v["orderAuthority"] is False and v["actualHistoricalL2"] is False and len(v["results"])==30
    e=read(ROOT/"v52-early-close-study-summary.json")
    assert not e["adopted"] and not e["productionModified"] and len(e["results"])==24
    assert sum(x["beforeCrossSessionTrades"] for x in e["results"])==22
    assert sum(x["afterCrossSessionTrades"] for x in e["results"])==0
    report={"schema":"gpt02-handoff-verified/v1","periodUtc":["2025-10-01T00:00:00Z","2026-10-01T00:00:00Z"],"realCandidates":dict(count),"realObservations":dict(obs),"fundingEvents":fund,"v52CoverageRows":525600,"syntheticCandidates":n,"syntheticObservations":nn,"compressedFilesVerified":len(m["files"])+len(a["files"]),"orderAuthority":False,"fullNativeSevenRunnerBt":False}
    print(json.dumps(report))
    if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
if __name__=="__main__":main()
