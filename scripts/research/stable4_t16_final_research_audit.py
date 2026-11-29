"""T16 read-only closure of pinned research evidence; explicit unresolved certification gates."""
import hashlib,json,pathlib,subprocess,collections,sys,gzip,math
ROOT=pathlib.Path(__file__).resolve().parents[2]; D=ROOT/"docs/research"
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
REFS={"gpt01":"b04b16efbab5397ee602b2ab15c8ac0b0ce26c00","gpt02":"293cc7ed18dfa3dc1c1e0bd7ee1a55654668855b","gpt03":"a135d96c599d418ac8de7d1b5b280f0287add3e6","gpt04":"7228138a7d6f7786479805c222ce6304070c0ef8"}
CI={"gpt01":46310479354,"gpt02":46310624529,"gpt03":46310782748,"gpt04":46310648277}
P1="docs/research/stable4-dd30-gpt01/";P2="docs/research/gpt02-secondary-20261129/";P3="docs/research/gpt03-data-infrastructure/"
def git(*args):return subprocess.check_output(["git",*args],cwd=ROOT)
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    pins={};changed={};overlaps={}
    def blob(k,p):
        raw=git("show",REFS[k]+":"+p);pins[k+"/"+p]=sha(raw);return raw
    def obj(k,p):return json.loads(blob(k,p))
    for k,c in REFS.items():
        subprocess.check_call(["git","merge-base","--is-ancestor",BASE,c],cwd=ROOT)
        rows=git("diff","--name-status",BASE,c).decode().splitlines()
        assert all(x.startswith("A\t") for x in rows),(k,[x for x in rows if not x.startswith("A\t")])
        changed[k]={x.split("\t",1)[1] for x in rows}
    for i,k in enumerate(REFS):
        for j in list(REFS)[i+1:]:
            common=changed[k]&changed[j]
            if common:overlaps[k+"/"+j]=sorted(common)
    assert not overlaps,overlaps
    official=obj("gpt03",P3+"official-receipt-audit.json")
    receipt_checks={}
    for row in official["receipts"]:
        path="docs/research/"+row["path"]
        b=git("show",BASE+":"+path);assert sha(b)==row["sha256"],path
        receipt_checks[path]=sha(b)
    assert official["actualRowsReprocessed"]==0 and not official["mtmCertified"] and not official["fullHistoryProven"] and not official["newSignedGet"]
    ui=obj("gpt03",P3+"official-ui-snapshot-lineage.json")
    assert not ui["official193RawReacquired"] and not ui["officialIncome560RawReacquired"] and not ui["fullMtmCertified"]
    q=obj("gpt03",P3+"q102-public-v4-readiness.json")
    assert q["priorNativeReadyClocks"]==942 if "priorNativeReadyClocks" in q else q["results"][0]["ready"]==942
    assert not q["fullQ102AnnualReplay"]
    l2=obj("gpt03",P3+"v52-five-stock-l2-sample-audit.json")
    l2prior=obj("gpt03",P3+"v52-preceding-hour-snapshot-audit.json")
    assert not l2["fullAnnualL2Certified"] and not l2["nativeV52EntryReplayComplete"]
    assert all(not x["initialBookEstablished"] for x in l2prior["cases"])
    h48=blob("gpt02",P2+"HYPE-DD-CONTRACT-AUDIT.md").decode("utf-8")
    assert "portfolio currentDrawdownPct >=30" in h48 and "maximumDd >0.30" in h48
    peer=obj("gpt01",P1+"handoff/peer-matrix-acceptance.json")
    sec=obj("gpt02",P2+"handoff-verified.json")
    assert sec["v52CoverageRows"]==525600 and not sec["fullNativeSevenRunnerBt"]
    assert peer["historicalQ102"]["asterReady"]==942 and peer["historicalQ102"]["asterBlocked"]==7818
    result={"schema":"stable4-t16-final-research-audit/v1","status":"RESEARCH_AUDIT_COMPLETE_CERTIFICATION_BLOCKED","base":BASE,"pinnedCommits":REFS,"verifiedPriorCiRuns":CI,"period":[1759276800000,1790812800000],"baselineModifiedFiles":0,"peerPathOverlaps":overlaps,"addedFiles":{k:len(v) for k,v in changed.items()},"orderAuthority":False,"fullNativeSevenRunnerBt":False,"officialMtmCertified":False,"releaseRecommended":False,"officialReceipts":receipt_checks,"officialEvidence":{"capturedTrades":official["historicalCapture"]["trades"],"capturedIncome":official["historicalCapture"]["income"],"rawRowsReprocessed":official["actualRowsReprocessed"],"ownerAttestation":official["tradeReview"]["verifiedOwnerAttestation"],"unresolvedFunding":official["funding"]["unresolved"],"unresolvedRebates":official["rebateUnresolved"],"legacyUiRows":ui["local"]["entryCount"],"newSignedRequests":0},"matrix":{},"blockers":[{"id":"Q102_ASTER_HISTORY","status":"BLOCKED","readyClocks":942,"blockedClocks":7818,"resolution":"Obtain missing source-native ASTER histories or formally review a different source; do not substitute Binance without strategy adoption."},{"id":"V52_L2","status":"BLOCKED","sampleHour":l2["sampleHourUtc"],"sampleFiles":l2["files"],"missingInitialBookSymbols":[x["symbol"] for x in l2prior["cases"]],"resolution":"Acquire complete initialized paired books, source clocks and reference series, then replay native gates; no fabricated quotes."},{"id":"OFFICIAL_OWNER_MTM","status":"BLOCKED","resolution":"Recover signed raw trades/income/order readback, starting equity/positions, flows, fees/rebates and historical marks; verify exact IDs and attribution."},{"id":"HYPE_NATIVE_DD_SIZING","status":"BLOCKED","resolution":"Resolve frozen native portfolio current DD gate versus per-runner cumulative DD model, exact external sizing and resident STOP8 tick proof without bypassing any safety gate."},{"id":"NATIVE_LIFECYCLE","status":"BLOCKED","resolution":"Complete exact priority, reversal/preemption, pending reservations and partial fill parity; FET hold contract and IDLE history gaps remain."},{"id":"RISK_OUTCOME","status":"FAIL","resolution":"All synthetic arms exceed portfolio DD30 and at least one runner DD30; new-entry latch alone does not cap existing losses. Do not promote diagnostics to production."}],"assumptions":["Research only; no live changes. Fee-net compound, HYPE modeled cap 1.5x, FET24, no virtual preemption, modeled immediate fills, diagnostic daily hold, V52 synthetic basis overlay. T14 annual incomplete source coverage."],"inputPins":pins}
    for label,name,pkey in [("six","STABLE4_T15_COMMON_SIX_MATRIX_20261130.json","sixRunnerZeroBasis"),("seven","STABLE4_T15_SEVEN_BASIS_MATRIX_20261130.json","sevenRunnerSyntheticBasis")]:
        p="docs/research/"+name;raw=blob("gpt04",p);m=json.loads(raw)
        assert sha(raw)==peer[pkey]["sha256"] and len(m["results"])==24 and m["mtmRows"]==2522904
        assert not m["orderAuthority"]
        for f,h in m["files"].items():assert sha(blob("gpt04","docs/research/"+f))==h
        assert m["entryGrossBreaches"]==0
        late=m.get("afterObservedRunnerDD30",m.get("admissionsAfterObservedRunnerDD30"));assert late==0
        r=m["results"];result["matrix"][label]={"cases":len(r),"mtmRows":m["mtmRows"],"entryGrossBreaches":0,"afterObservedRunnerDD30":late,"markedGrossDrift":m.get("markGrossBreaches",m.get("markGrossBreachRows")),"portfolioDd30Overshoots":sum(x["maxDd"]>.30 for x in r),"runnerDd30Overshoots":sum(max(x["runnerMaxDd"].values())>.30 for x in r),"worstDd":max(x["maxDd"] for x in r),"profitableCases":sum(x["finalEquity"]>10000 for x in r),"closed":sum(x["closed"] for x in r)}
        assert result["matrix"][label]["portfolioDd30Overshoots"]==24 and result["matrix"][label]["runnerDd30Overshoots"]==24
    a=obj("gpt04","docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json")
    b=obj("gpt04","docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_AUDIT_20261130.json")
    assert b["reportSha256"]==pins["gpt04/docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json"]
    t=blob("gpt04","docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz");assert sha(t)==a["candidateTapeSha256"]==b["candidateTapeSha256"]
    cs=json.loads(gzip.decompress(t))["candidates"]
    assert len(cs)==2465 and sum(c["entryFilter"] is None for c in cs)==1750 and b["verifiedFundingEvents"]==7043
    assert len(a["results"])==4 and not a["fullNativeSevenRunnerBt"]
    assert all(x["entryGrossBreaches"]==x["afterObservedRunnerDD30"]==0 for x in b["arms"].values())
    result["matrix"]["annual"]={"cases":4,"mtmRows":sum(x["mtmRows"] for x in b["arms"].values()),"candidates":2465,"modelReady":1750,"verifiedFundingEvents":7043,"worstDd":max(x["maxDd"] for x in a["results"]),"terminalOpenEach":1,"entryGrossBreaches":0,"afterObservedRunnerDD30":0,"scope":a["scope"]}
    result["tasks"]={"T01":"SOURCE_PINS_AND_CI_VERIFIED","T02":"R21_MODEL_VERIFIED","T03":"V4_CANDIDATES_AND_EXIT_MODELS_VERIFIED_NATIVE_LIFECYCLE_OPEN","T04":"P91_MODEL_VERIFIED_EXECUTION_OPEN","T05":"SYNTHETIC_MODEL_VERIFIED_ANNUAL_SOURCE_BLOCKED","T06":"IDLE_PARTIAL_HISTORY_BLOCKED","T07":"FET_MODEL_HOLD_CONTRACT_OPEN","T08":"HYPE_MODEL_NATIVE_DD_AND_SIZING_OPEN","T09":"V52_SYNTHETIC_MODEL_ANNUAL_L2_BLOCKED","T10":"PUBLIC_DATA_MANIFEST_VERIFIED_WITH_GAPS","T11":"RECEIPT_HASH_AUDIT_COMPLETE_RAW_CERTIFICATION_BLOCKED","T12":"ALIGNED_SYNTHETIC_DATA_VERIFIED","T13":"MODELED_COMMON_ALLOCATOR_VERIFIED_NATIVE_PARITY_OPEN","T14":"ANNUAL_PARTIAL_DIAGNOSTIC_COMPLETE","T15":"48_SYNTHETIC_DIAGNOSTIC_ARMS_COMPLETE_NOT_NATIVE_CERTIFICATION","T16":"FINAL_RESEARCH_AUDIT_COMPLETE_CERTIFICATION_BLOCKED"}
    out=D/"STABLE4_T16_FINAL_RESEARCH_AUDIT_20261130.json"
    out.write_bytes((json.dumps(result,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print(json.dumps({k:result[k] for k in ("status","addedFiles","officialEvidence","matrix","tasks")},indent=2),flush=True)
if __name__=="__main__":main()
