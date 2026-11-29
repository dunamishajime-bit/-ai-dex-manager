"""Independent read-only check of GPT03's two Yahoo price-proxy variants.
No adopted strategy change, venue order or executable L2 claim.
"""
import gzip,json,hashlib,sys,math,datetime
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[2]/"docs/research/gpt02-secondary-20261129"
START,END,M=1759276800000,1790812800000,300000
shared,out=map(Path,sys.argv[1:3])
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
def lines(b):return [json.loads(l) for l in b.splitlines() if l]
def close(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7)
names=["v52-yahoo-annual-proxy-v1","v52-yahoo-annual-proxy-prior-volume-v1"]
m5={};result={"schema":"gpt02-v52-yahoo-peer-audit/v1","orderAuthority":False,"nativeAnnualCertified":False,"actualVenueFillCertified":False,"period":[START,END],"summaries":{},"cases":[]}
for i,name in enumerate(names):
    p=shared/name; sb=(p/"summary.json").read_bytes(); s=json.loads(sb)
    assert not any(s[k] for k in ("actualVenueFillCertified","fullNativeV52AnnualReplay","historicalL2Certified","orderAuthority"))
    assert s["periodUtc"]==[START,END] and len(s["results"])==4
    result["summaries"][name]={"sha256":sha(sb),"peerCommit":s["peerCommit"],"limits":s["limits"]}
    assert sha((shared/"public-v4/data-manifest.json").read_bytes())==s["asterManifestSha256"]
    assert sha((shared/"public-funding-reference/reference-manifest.json").read_bytes())==s["referenceManifestSha256"]
    for path,h in s["asterInputPins"].items():
        b=(shared/"public-v4"/path).read_bytes();assert sha(b)==h
        sym=path.split("/")[1][:-4]
        if sym not in m5:m5[sym]={int(a[0]):a for a in lines(gzip.decompress(b))}
    for r in s["referenceAudit"]:
        sym=r["symbol"]
        assert sha((shared/"v52-yahoo-gap-recovery-v1"/(sym+".json")).read_bytes())==r["recoveryRawSha256"]
        assert sha((shared/"public-funding-reference/YAHOO_REFERENCE"/(sym+"USDT")/"1h.jsonl.gz").read_bytes())==r["originalSha256"]
        for c in r["providerClosingRecords"]:
            assert sha((shared/"v52-yahoo-early-close-recheck-v1"/(sym+"-"+c["date"]+".json")).read_bytes())==c["rawSha256"]
    for r in s["results"]:
        bps,sizing=r["feeBps"],r["sizing"]
        folder=p/f"{bps}-{sizing}"
        raw={f:(folder/f).read_bytes() for f in r["files"]}
        assert all(sha(raw[f])==d for f,d in r["files"].items())
        tr,mtm,dec,term,daily=(lines(raw[f+".jsonl"]) for f in ("trades","mtm","decisions","terminal","daily-loss"))
        assert len(dec)==r["decisionCount"]==1002
        assert len(tr)==r["closed"]==r["entries"] and not term and r["terminalOpen"]==0
        assert len({(t["slot"],t["entryTs"]) for t in tr})==len(tr)
        assert all(a["at"]<b["at"] for a,b in zip(mtm,mtm[1:]))
        assert all(START<=x["at"]<END for x in mtm)
        assert all(START<=t["entryTs"]<t["exitTs"]<END for t in tr)
        assert all(t["sign"] in (-1,1) and t["qty"]>0 for t in tr)
        volume=Counter()
        for t in tr:
            q,ep,xp,sg=t["qty"],t["entryPrice"],t["exitPrice"],t["sign"]
            pnl=sg*q*(xp-ep);ef=q*ep*bps/20000;xf=q*xp*bps/20000
            assert all(close(a,b) for a,b in [(pnl,t["grossPnl"]),(ef,t["entryFee"]),(xf,t["exitFee"]),(pnl-ef-xf,t["netPnl"])])
            b=m5[t["symbol"]]
            for key,u in (("entryPriorM5ZeroVolume",t["entryTs"]-M),("entryCurrentM5ZeroVolumeRetrospective",t["entryTs"]),("exitCurrentM5ZeroVolumeRetrospective",t["exitTs"])):
                assert u in b
                volume[key]+=float(b[u][5])==0
        assert dict(volume)==r["audit"]["zeroVolumeDiagnostics"],(name,bps,sizing,volume)
        assert close(10000+sum(t["netPnl"] for t in tr),r["terminal"])
        assert close(mtm[-1]["equity"],r["terminal"])
        assert close(sum(t["entryFee"]+t["exitFee"] for t in tr),r["fees"])
        assert sum(t["netPnl"]>0 for t in tr)==r["wins"]
        assert sum(d["reason"]=="MODELED_MAKER_ENTRY" for d in dec)==len(tr)
        peak=10000;postdd=0
        for x in mtm:
            peak=max(peak,x["equity"]);postdd=max(postdd,1-x["equity"]/peak)
        assert postdd<=r["maxDd"]+1e-10
        assert close(max(x["maximumDd"] for x in mtm),r["maxDd"])
        if i:assert volume["entryPriorM5ZeroVolume"]==0
        result["cases"].append({"variant":name,"feeBps":bps,"sizing":sizing,"fileHashes":r["files"],"closed":len(tr),"wins":r["wins"],"terminal":r["terminal"],"maximumDd":r["maxDd"],"postMarkDd":postdd,"decisions":len(dec),"mtmRows":len(mtm),"volume":dict(volume),"exitReasons":dict(Counter(t["exitReason"] for t in tr))})
        print(json.dumps({k:v for k,v in result["cases"][-1].items() if k!="fileHashes"}),flush=True)
result["limitations"]=["No executable historical depth or signed fill inference. Zero prior trade volume is not proof of an empty order book; nonzero volume is not proof of fillability either.","Second variant is separate non-adopted diagnostic; current-M5 and exit-volume checks are retrospective only, not admission inputs.","Post-mark DD is independently recomputed; recorded intra-step DD may be higher. Source proxy freshness, maker fills and spread/depth remain modeled."]
assert len(result["cases"])==8
with out.open("x",encoding="utf8",newline="\n") as f:json.dump(result,f,indent=2,allow_nan=False);f.write("\n")
print("8/8 independent wallet/chronology/volume audits; 40/40 output digests")
