"""Read-only cross-GPT reconciliation: distinguish prior zero-funding arm
from GPT04's complete public-rate proxy arm. No strategy changes."""
import gzip,hashlib,json,math,subprocess,sys
from pathlib import Path
D=Path(__file__).resolve().parents[2]/"docs/research/gpt02-secondary-20261129"
P="b2c5960455a45bcd594d20fbe67efe567f354242"
M=300000
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(p):return subprocess.check_output(["git","show",P+":docs/research/"+p])
def obj(p):return json.loads(blob(p))
def near(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-12)
def read(p):return json.loads(p.read_bytes())
base=blob("STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz")
new=blob("STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_TAPE_20261130.json.gz")
peer=obj("STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json")
receipt=peer["idleGapReceipt"]
assert sha(base)==receipt["sourceTapeSha256"] and sha(new)==receipt["candidateTapeSha256"]
local=read(D/"IDLE-joint-yahoo-fallback-ab-summary.json")
assert local["tapeSha256"]==sha(base)
assert set(receipt["changedIds"])=={x["id"] for x in local["changedCandidates"]}
a=json.loads(gzip.decompress(base));b=json.loads(gzip.decompress(new))
assert len(a["candidates"])==len(b["candidates"])==2465
fp=D/"integration-tapes/funding-v1-IDLE-funding.jsonl.gz";fb=fp.read_bytes()
oldfund={(x["symbol"],x["entryTs"]):x for x in map(json.loads,gzip.decompress(fb).splitlines())}
assert len(oldfund)==849
shared=Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03"
pins=obj("STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json")["marketPins"]
bars={};rates={};rows=[]
for x,y in zip(a["candidates"],b["candidates"]):
    assert x["id"]==y["id"]
    if x==y:continue
    assert x["id"] in receipt["changedIds"] and x["runner"]=="IDLE"
    assert set(x)==set(y) and {k for k in x if x[k]!=y[k]} <= {"entryFilter","fundingEvents"}
    assert x["entryFilter"]=="R26_HISTORY_UNVERIFIED" and y["entryFilter"] is None and not x["fundingEvents"]
    sym=x["symbol"];t=x["entryTs"];end=x["exitTs"]
    f=oldfund[(sym,t)]
    assert all(f[k]==x[k] for k in ("entryTs","exitTs","entryPrice","exitPrice","side"))
    if sym not in bars:
        rel=f"public-v4/ASTER/{sym}/5m.jsonl.gz";raw=(shared/rel).read_bytes();assert sha(raw)==pins[rel]
        bars[sym]={int(z[0]):z for z in map(json.loads,gzip.decompress(raw).splitlines())}
        rel=next(k for k in pins if k.endswith(f"ASTER/{sym}/funding.jsonl.gz"));raw=(shared/rel).read_bytes();assert sha(raw)==pins[rel]
        rates[sym]=[(int(z[0]),float(z[1])) for z in map(json.loads,gzip.decompress(raw).splitlines())]
    expected=[(ft,r) for ft,r in rates[sym] if t<ft<end]
    assert [(e["sourceTs"],e["rate"]) for e in y["fundingEvents"]]==expected
    # Compare raw event time/rate with earlier secondary H1 mark model.
    legacy=[(e["atMs"],e["rate"]) for e in f["fundingEvents"]]
    for e in y["fundingEvents"]:
        ft=e["sourceTs"];mark=bars[sym][ft//M*M-M][4]
        assert t<ft<end and e["atMs"]==((ft+M-1)//M)*M
        assert near(e["markProxy"],mark) and near(e["cashflowPerUnit"],mark*e["rate"])
    rows.append({"id":x["id"],"symbol":sym,"entryTs":t,"peerEvents":len(expected),"legacyEvents":len(legacy),"exactRawTimeRateMatch":legacy==expected,"legacyH1CashflowPerUnit":sum(e["cashflowPerUnit"] for e in f["fundingEvents"]),"peerM5CashflowPerUnit":sum(e["cashflowPerUnit"] for e in y["fundingEvents"])})
assert len(rows)==28 and sum(r["peerEvents"] for r in rows)==receipt["addedFundingEvents"]==76
cases=[]
for c in local["cases"]:
    r=next(r for r in peer["results"] if (r["variant"],r["bps"],r["mode"])==(c["variant"],c["bps"],c["mode"]))
    assert r["closed"]==c["after"]["closed"] and r["wins"]==c["after"]["wins"]
    assert r["counts"]==c["after"]["counts"]
    cases.append({"variant":c["variant"],"bps":c["bps"],"mode":c["mode"],"before":c["before"]["finalEquity"],"localWithoutRestoredFunding":c["after"]["finalEquity"],"peerWithRestoredFunding":r["finalEquity"],"delta":r["finalEquity"]-c["after"]["finalEquity"],"peerMaxDd":r["maxDd"],"closed":r["closed"],"wins":r["wins"]})
assert sum(c["peerWithRestoredFunding"]<c["before"] for c in cases)==7
assert sum(c["peerWithRestoredFunding"]==c["before"] for c in cases)==1
out={"schema":"gpt02-peer-idle-funding-reconciliation/v1","orderAuthority":False,"adopted":False,"fullNativeSevenRunnerBt":False,"peerCommit":P,"baseTapeSha256":sha(base),"peerTapeSha256":sha(new),"localFundingTapeSha256":sha(fb),"localComparisonSha256":sha((D/"IDLE-joint-yahoo-fallback-ab-summary.json").read_bytes()),"localComparisonCanonicalLfSha256":sha((D/"IDLE-joint-yahoo-fallback-ab-summary.json").read_bytes().replace(b"\r\n",b"\n")),"peerSummarySha256":sha(blob("STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json")),"changedCandidates":28,"verifiedPeerEvents":76,"legacyEvents":sum(r["legacyEvents"] for r in rows),"rawTimeRateMatchCandidates":sum(r["exactRawTimeRateMatch"] for r in rows),"rows":rows,"cases":cases,"limitations":["Previous GPT02 joint counterfactual retained empty funding fields for the 28 re-enabled candidates; superseded for funded joint diagnostic by GPT04 result. Earlier standalone/three-runner comparison used its own H1 funding model.","GPT04 public rate plus previous confirmed M5 mark proxy; earlier GPT02 H1 mark proxy and raw timestamps distinct. No actual funding payment or venue fill certified.","No further duplicate wallet replay: GPT04 already executed all eight funded cases; verify exact tape differences, input hashes and arithmetic outcomes here."]}
with Path(sys.argv[1]).open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2,allow_nan=False);f.write("\n")
print(json.dumps({k:v for k,v in out.items() if k!="rows"}))
