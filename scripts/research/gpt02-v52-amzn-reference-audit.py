"""Offline replay of frozen AMZN Yahoo H1 gate, not V52 L2 admission.
Input is a post-collected public H1 archive. No live fetch or execution.
"""
import csv,gzip,hashlib,json,subprocess,sys
from pathlib import Path
from datetime import datetime
from collections import Counter
ROOT=Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
START,END,H=1759276800000,1790812800000,3600000
ref,archive,out=map(Path,sys.argv[1:4])
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_text(encoding="utf8"))
rel="scripts/dd-reduction/v52_amzn_yahoo_gate.py"
src=subprocess.check_output(["git","show",BASE+":"+rel],cwd=ROOT)
assert src.replace(b"\r\n",b"\n")== (ROOT/rel).read_bytes().replace(b"\r\n",b"\n")
ns={"__name__":"offline_reference_gate"}
exec(compile(src,"<frozen-yahoo-gate>","exec"),ns)
evaluate=ns["evaluate_amzn_short_yahoo_gate"]
mb=(ref/"reference-manifest.json").read_bytes();m=json.loads(mb)
assert m["orderAuthority"] is False
p=next(x for x in m["stockReferences"] if x["symbol"]=="AMZNUSDT")
raw=(ref/p["path"]).read_bytes();assert sha(raw)==p["sha256"]
bars=[{"start_ms":int(a[0]),"close":float(a[4])} for a in (json.loads(l) for l in gzip.decompress(raw).splitlines())]
assert len(bars)==p["rows"]==1742 and len({b["start_ms"] for b in bars})==1742
assert ns["normalize_yahoo_h1_bars"](bars)==bars
coverage=ROOT/"docs/research/gpt02-secondary-20261129/integration-tapes"
cb=(coverage/"V52-AMZN-coverage.jsonl.gz").read_bytes()
cm=read(coverage/"manifest.json")
assert sha(cb)==next(f["gzipSha256"] for f in cm["files"] if f["file"]=="V52-AMZN-coverage.jsonl.gz")
clocks=[]
for l in gzip.decompress(cb).splitlines():
    a=json.loads(l)
    if a["sourceRegularSession"] and a["ny"][11:16] in ("11:30","12:30","13:30"):
        t=int(datetime.fromisoformat(a["utc"]).timestamp()*1000)
        assert START<=t<END
        z=evaluate(decision_ms=t,bars=bars)
        # Prove identical result on the confirmed prefix, no future bars.
        pre=[b for b in bars if b["start_ms"]+H<=t]
        assert z==evaluate(decision_ms=t,bars=pre)
        if z["status"] in ("PASS","BLOCK"):
            assert z["previousBarCompletedTs"]<=z["latestBarCompletedTs"]<=t
            assert z["previousNySessionDate"]<z["decisionNyDate"]
        clocks.append({"decisionTs":t,"ny":a["ny"],"referenceCashRegularSession":a["referenceCashRegularSession"],"gate":z,"nativeTradeCandidate":None,"officialFill":None})
assert len({x["decisionTs"] for x in clocks})==len(clocks)
lookup={x["decisionTs"]:x for x in clocks}
# Audit archived price-only selected records, not promoted to native candidates.
legacy=archive/"V52_FULLPERIOD_PRICE_MODEL_AMZN_GATE_20261110"
lm=read(legacy/"manifest.json")
assert lm["source_hashes"]["yahoo_AMZN"]==p["sourceSha256"]
legacy_rows=[]
for bps in (10,30):
    path=legacy/f"v52_{bps}bps_selected.jsonl"
    b=path.read_bytes();selected=[json.loads(l) for l in b.splitlines()]
    assert len(selected)==lm["results"][str(bps)]["selected"]
    amzn=[x for x in selected if x["symbol"]=="AMZNUSDT" and x["side"]=="SHORT"]
    for x in amzn:
        t=x["entry_ts_ms"];z=evaluate(decision_ms=t,bars=bars)
        assert z==evaluate(decision_ms=t,bars=[a for a in bars if a["start_ms"]+H<=t])
        legacy_rows.append({"feeBps":bps,"entryTs":t,"gate":z,"archivedPriceOnlySelected":True,"sourceFileSha256":sha(b),"referenceCashRegularSession":lookup.get(t,{}).get("referenceCashRegularSession"),"nativeCandidate":None})
env=archive/"V11_PRICE_EVIDENCE_ENVELOPE_20261111"
es=read(env/"SUMMARY.json")
eb=(env/"v11-price-evidence-envelope.csv").read_bytes()
er=list(csv.DictReader(eb.decode("utf-8-sig").splitlines()))
def truth(x):return x.lower()=="true"
assert len(er)==es["days"]
assert sum(truth(x["possiblePriceCandidate"]) for x in er)==es["possiblePriceCandidateDays"]
assert sum(truth(x["robustPriceCandidate"]) for x in er)==es["robustPriceCandidateDays"]
result={"schema":"gpt02-v52-amzn-reference-replay/v1","sourceSha":BASE,"gateSourceSha256":sha(src),"orderAuthority":False,"officialFillsProven":False,"nativeCandidateReplayComplete":False,"historicalL2Available":False,"periodUtc":["2025-10-01T00:00:00Z","2026-10-01T00:00:00Z"],"referenceManifestSha256":sha(mb),"reference":p,"coverageSha256":sha(cb),"sourceClockCount":len(clocks),"referenceSessionClockCount":sum(x["referenceCashRegularSession"] for x in clocks),"statusCounts":dict(Counter(x["gate"]["status"] for x in clocks)),"referenceSessionStatusCounts":dict(Counter(x["gate"]["status"] for x in clocks if x["referenceCashRegularSession"])),"legacyPriceOnlySelectedAmznShort":legacy_rows,"legacyV11PriceEnvelope":{"summarySha256":sha((env/"SUMMARY.json").read_bytes()),"csvSha256":sha(eb),"days":len(er),"possiblePriceCandidateDays":es["possiblePriceCandidateDays"],"robustPriceCandidateDays":es["robustPriceCandidateDays"],"classification":es["classification"],"unmodeledLiveGates":es["unmodeledLiveGates"]},"limitations":["Archive starts inside evaluation period, no pre-period previous session is imputed.","Frozen H1 gate uses start+one hour confirmation, including its previous-session selection; no change to short-session semantics.","All potential V50 decision clocks are evaluated conditionally for AMZN SHORT, not actual L2-admitted trades. The actual gate runs only for AMZN SHORT in V50 candidate evaluation.","Public retrospective bars cannot prove historical API latency/cache availability or signed execution.","V11 historical price envelope is non-executable, no robust candidates inferred; native spread, book, time alignment and fill gates remain unresolved."],"clocks":clocks}
with out.open("x",encoding="utf8",newline="\n") as f:json.dump(result,f,indent=2,allow_nan=False);f.write("\n")
print(json.dumps({k:v for k,v in result.items() if k not in ("clocks","legacyPriceOnlySelectedAmznShort")}))
print("legacy AMZN SHORT conditional gate",dict(Counter((str(x["feeBps"]),x["gate"]["status"]) for x in legacy_rows)))
