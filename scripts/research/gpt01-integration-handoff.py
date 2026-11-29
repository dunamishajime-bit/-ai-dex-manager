"""Offline integration handoff index with immutable Git-blob provenance.
Does not run a shared wallet or grant order authority.
"""
import argparse, collections, gzip, hashlib, json, subprocess
from pathlib import Path

BASE="41a7674285f6db85714d7030beac9c7c458655ff"
PREFIX="docs/research/stable4-dd30-gpt01/"
START=1759276800000
END=1790812800000
def git(*args):
    return subprocess.check_output(["git",*args])
def sha(b):
    return hashlib.sha256(b).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("evidence_commit")
    ap.add_argument("out",type=Path)
    a=ap.parse_args()
    commit=git("rev-parse",a.evidence_commit).decode().strip()
    assert len(commit)==40
    git("merge-base","--is-ancestor",BASE,commit)
    paths=git("ls-tree","-r","--name-only",commit,"--",PREFIX).decode().splitlines()
    hashes={}
    for path in paths:
        raw=git("show",commit+":"+path)
        hashes[path[len(PREFIX):]]={"sha256":sha(raw),"bytes":len(raw)}
    def read(path):
        raw=git("show",commit+":"+PREFIX+path)
        assert sha(raw)==hashes[path]["sha256"]
        return json.loads(gzip.decompress(raw) if path.endswith(".gz") else raw)
    vpath="v4-r21-m5-parity/T03-independent-model-exits.json.gz"
    ppath="p91-strict/T04-candidates-and-exits.json.gz"
    qpath="q102/T05-d126-selected-exits.json"
    entries=read("v4-entry/T03-unique-candidates.json.gz")["candidates"]
    by_key={x["key"]:x for x in entries}
    assert len(by_key)==1464
    index=[]
    def append(runner,raw_id,symbol,route,side,gross,decision_ts,model_entry_ts,status,path,idx,extra):
        assert START<=decision_ts<END
        assert model_entry_ts is None or START<=model_entry_ts<END
        assert side in (-1,1) and gross>0
        index.append({"id":runner+"|"+raw_id,"runner":runner,"symbol":symbol,"route":route,"side":side,"requestedGrossModel":gross,"decisionTs":decision_ts,"modelEntryTs":model_entry_ts,"modelStatus":status,"sharedWalletAdmission":"NOT_EVALUATED","source":{"path":path,"rowIndex":idx,"sha256":hashes[path]["sha256"]},"orderAuthority":False,"venueFillCertified":False,**extra})
    for i,x in enumerate(read(vpath)["models"]):
        c=x["candidate"];e=by_key[x["key"]];t=x["entryTs"]
        is_r21=c["route"] in ("R21_OLD24","R21_NEW48")
        status="BLOCKED_ENTRY" if x["entryPrice"] is None else "MODELED_CLOSED" if x["exitTs"] is not None else "TERMINAL_OPEN" if x["reason"]=="PERIOD_END_OPEN" else "UNRESOLVED"
        append("V4",x["key"],c["symbol"],c["route"],1 if c["effectiveSide"]=="LONG" else -1,c["requestedGross"],t,t if x["entryPrice"] is not None else None,status,vpath,i,{"firstObservedTs":e["firstObservedTs"],"firstObservedAtEligibleClock":e["firstObservedAtEligibleClock"],"nativeRank":c["rank"],"r21InsideV4":is_r21,"modelReason":x["reason"]})
    assert sum(x["r21InsideV4"] for x in index)==390
    for i,x in enumerate(read(ppath)["models"]):
        c=x["review"]
        assert x["entryPrice"] is not None and x["status"]=="MODELED_EXIT_NOT_FILL"
        append("PENGU",x["id"],c["symbol"],c["route"],c["side"],1.0,c["decisionTs"],x["entryTs"],"MODELED_CLOSED",ppath,i,{"candidateReviewGross":c["gross"],"exitEventCount":len(x["exits"]),"modelReason":x["status"],"grossContract":"STRICT_FIXED_1X"})
    for i,x in enumerate(read(qpath)["rows"]):
        c=x["signal"];t=x["entryTs"]
        status={"FIRST_CONFIRMED_M5_ZERO_VOLUME":"BLOCKED_ENTRY","TIME_EXIT_PRICE_UNAVAILABLE":"UNRESOLVED","MODELED_EXIT_NOT_FILL":"MODELED_CLOSED","STUDY_END_OPEN_POSITION":"TERMINAL_OPEN"}[x["status"]]
        append("Q102",f'{c["symbol"]}|{c["family"]}|{t}',c["symbol"],c["family"],c["side"],c["requestedGross"],t,x.get("modelEntryTs") if x.get("entryPrice") is not None else None,status,qpath,i,{"modelReason":x["status"],"variant":c.get("variant"),"nativeHardStop":c["hardStop"]})
    index.sort(key=lambda r:(r["decisionTs"],r["runner"],r["id"]))
    assert len(index)==len({r["id"] for r in index})==1578
    counts={r:dict(collections.Counter(x["modelStatus"] for x in index if x["runner"]==r)) for r in ("V4","PENGU","Q102")}
    assert counts=={"V4":{"BLOCKED_ENTRY":1,"MODELED_CLOSED":1462,"TERMINAL_OPEN":1},"PENGU":{"MODELED_CLOSED":76},"Q102":{"BLOCKED_ENTRY":8,"MODELED_CLOSED":26,"UNRESOLVED":3,"TERMINAL_OPEN":1}}
    q=read("q102/T05-d126-reconciled-screen.json")
    assert (q["readyClocks"],q["blockedClocks"])==(942,7818)
    compare=read("T02-T03-parity-all-six.json")
    cases=compare["cases"][1:]
    assert len(cases)==6
    assert sum(x["matched"] for x in cases)==6884
    assert sum(len(x["onlyR21"]) for x in cases)==165
    assert all(not x["priceTimingFundingDifferences"] and not x["onlyV4"] for x in cases)
    v4=[p for p in hashes if p.startswith("v4-synthetic/") and p.endswith("/exit/T03-exit-summary.json")]
    p91=[p for p in hashes if p.startswith("p91-strict-synthetic/") and p.endswith("/T04-summary.json")]
    q102=[p for p in hashes if p.startswith(("q102-synthetic-rolling/","q102-synthetic-screened/")) and p.endswith("/T05-wallet-summary.json")]
    assert (len(v4),len(p91),len(q102))==(6,4,2)
    payload={"schema":"gpt01-historical-candidate-reference-index/v1","sourceCommit":BASE,"evidenceCommit":commit,"periodUtc":[START,END],"modelOnly":True,"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"sharedWalletComplete":False,"counts":counts,"rows":index}
    a.out.mkdir(parents=True,exist_ok=True)
    ib=gzip.compress((json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n").encode(),mtime=0)
    (a.out/"historical-candidate-reference-index.json.gz").write_bytes(ib)
    manifest={"schema":"gpt01-integration-handoff/v1","baseSourceCommit":BASE,"immutableEvidenceCommit":commit,"periodUtc":[START,END],"initialCapitalJPY":10000,"feeBps":[10,30],"sizing":["FIXED_INITIAL","CURRENT_EQUITY"],"riskContract":{"cryptoGrossCap":3.0,"stockGrossCap":4.0,"totalGrossCap":4.25,"runnerDrawdownNewEntryStop":0.30},"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"sharedWalletComplete":False,"historicalCandidateReferenceIndex":{"path":"historical-candidate-reference-index.json.gz","sha256":sha(ib),"bytes":len(ib),"count":len(index),"counts":counts},"historicalSources":{"V4":{"independentModels":vpath,"candidateDecisions":"v4-entry/T03-unique-candidates.json.gz","alternativeBaseline":"v4-strict-rank/T03-independent-model-exits.json.gz","R21Included":390},"PENGU":{"independentModels":ppath,"grossMode":"STRICT_FIXED_1X","candidateGrossAlternative":"p91/T04-candidates-and-exits.json.gz"},"Q102":{"independentModels":qpath,"decisionCoverage":"q102/T05-annual-clock-candidates.json.gz","readyClocks":942,"blockedClocks":7818,"separateOverdueSensitivity":"q102-overdue-sensitivity/T05-d126-selected-exits.json","nativeCacheParityClocks":96}},"artificial":{"R21_V4":{"sharedScenarioFamily":True,"v4Summaries":sorted(v4),"commonR21Candidates":6884,"standaloneOnlyBlockedAtV4":165},"PENGU":{"summaries":sorted(p91),"sharedWithR21_V4":False},"Q102":{"summaries":sorted(q102),"sharedWithR21_V4OrPENGU":False,"missingRegimes":["RANGE","REVERSAL"],"bearHistoryMode":"GROWING_PREFIX","bullHistoryMode":"ROLLING_225D"},"jointTapeCertified":False},"integrationRules":["Do not add standalone T02 R21 candidates to V4; V4 already includes 390 R21 candidates.","Use reference rows as candidates, not actual fills. Recompute common-account sizing, fees, funding, exposure, locks and MTM from independent source rows and source market tapes. Do not sum standalone final balances or use standalone admission as common-account admission.","PENGU strict gross 1.0x is a separate execution-contract model; preserve partial exit fractions and funding on remaining quantity.","Q102 missing-source clocks must remain explicitly unavailable, not NO_SIGNAL. Keep deadline-unknown and overdue-sensitivity alternatives separate.","Same artificial regime name is not evidence of a shared price path. R21/V4 share one generator, PENGU and Q102 use different tapes. Joint artificial BT requires one certified shared market tape.","DD30 is a modeled per-runner cumulative new-entry latch; post-admission mark movement can exceed 30%. Gross mark ratios can exceed entry caps after price movements.","No production authority. Native poll timing, exact preemption fills and venue filters remain unverified."],"blockers":["Q102 historical coverage incomplete: 7818 clocks lack required source history.","Q102 RANGE/REVERSAL annual artificial evidence absent; new run blocked by safety check.","V4 actual runner polling, exact preemption and shared-wallet reconciliation incomplete.","Synthetic common-tape certification across runners incomplete."],"evidenceFiles":hashes}
    (a.out/"handoff-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("HANDOFF",commit,"FILES",len(hashes),"CANDIDATES",len(index),counts)
if __name__=="__main__":main()
