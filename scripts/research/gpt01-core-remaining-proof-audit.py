"""Read-only closure audit of the core runner evidence and outstanding official proof.
No production edits, no patch application, no new authenticated account calls."""
import hashlib,json,subprocess
from pathlib import Path
CORE="60af123f162e3f10382092f65e4b6528eadf28fe"
JOINT="b308a639d4801f465cf25a0103a5738a742de4d3"
P="docs/research/"
C=P+"stable4-dd30-gpt01/"
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    pins={}
    def get(rev,p,parse=True):
        k=rev+":"+p;b=subprocess.check_output(["git","show",k]);pins[k]=sha(b);return json.loads(b) if parse else b
    v=get(CORE,C+"handoff/v4-native-timing-gap-audit.json")
    p=P+"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130"
    repair=get(JOINT,p+".json");patch=get(JOINT,p+".patch",False);fixture=get(JOINT,p.replace("CANDIDATE","FIXTURE")+".ts.txt",False)
    assert sha(patch)==repair["patchSha256"] and sha(fixture)==repair["fixtureSha256"]
    assert repair["testsPassed"]==10 and repair["testsFailed"]==0 and repair["guardMs"]==v["entryWindowMs"]==900000
    assert not repair["productionChanged"] and not repair["orderAuthority"]
    for f,h in repair["sourcePins"].items():
        b=get(repair["base"],f,False);assert sha(b)==h
        assert Path(f).read_bytes().replace(b"\r\n",b"\n")==b.replace(b"\r\n",b"\n")
    check=subprocess.run(["git","apply","--check","-"],input=patch,capture_output=True)
    assert check.returncode==0,check.stderr
    prior=get(CORE,C+"p91-strict/T04-summary.json")
    hist=get(JOINT,P+"STABLE4_MTM_HISTORICAL_FILL_LINEAGE_REVIEW_20261128.json")
    final=get(JOINT,P+"STABLE4_MTM_FINAL_TRADE_ORIGIN_CANDIDATE_REVIEW_20261128.json")
    orig=get(JOINT,P+"STABLE4_MTM_FULL_WINDOW_OWNER_REVIEW_20261128.json")
    funding=get(JOINT,P+"STABLE4_MTM_FUNDING_EXACT_ID_AND_OWNER_INTERVAL_REVIEW_20261128.json")
    fees=get(JOINT,P+"STABLE4_MTM_COMMISSION_REBATE_OFFLINE_VALIDATION_20261128.json")
    post=get(JOINT,P+"STABLE4_T16_POST_FINAL_REMEDIATION_20261130.json")
    assert all(not x["orderAuthority"] for x in (hist,final,orig,funding,fees,post))
    assert final["officialTradeRows"]==orig["capture"]["officialTradeRows"]==193
    assert final["unclassifiedTradeRows"]==0 and not final["ownerAttestationIssued"]
    assert orig["capture"]["incomeRows"]==560 and not orig["completeHistoryProven"]
    assert fees["actualRowsProcessedThisRun"]==0 and not fees["privateEvidencePathVerified"]
    assert not post["official"]["mtmCertified"] and not post["official"]["ownerCertified"]
    assert prior["candidateCount"]==76 and not prior["venueFillCertified"]
    report={"schema":"gpt01-core-remaining-proof-audit/v1","coreCommit":CORE,"peerCommit":JOINT,"inputPins":pins,"v4":{"patchCheck":True,"patchSha256":repair["patchSha256"],"peerFixturePassed":10,"entryWindowMs":v["entryWindowMs"],"actualPollingCertified":False,"modeledLaterTicksMinimum":v["totals"]["entriesRequiringLaterTickAtMinimum"],"productionChanged":False},"pengu":{"priorCandidateCount":prior["candidateCount"],"priorBlockedClocks":prior["statusCounts"]["BLOCKED_SOURCE"],"historicalOwnerCandidatesAdditional":hist["candidateOwners"].get("PENGU_DUAL_LS_V2_FINAL"),"groupedCloseCandidates":final["newGroupedCloseCandidates"],"notificationIncomeMatches":orig["ownerJoin"]["notificationOwners"].get("PENGU_DUAL_LS_V2_FINAL"),"priorFundingOwnerCandidates":funding["candidateOwnerCounts"].get("PENGU_DUAL_LS_V2_FINAL"),"officialTradeRowsAllStrategies":193,"officialIncomeRowsAllStrategies":560,"unclassifiedTradeRowsAllStrategies":0,"ownerAttested":False,"actualP91FillParityCertified":False},"official":{"rawRowsRecoveredInPriorRemediation":post["official"]["recoveredRawRows"],"fundingUnresolvedAllStrategies":fees["fundingUnresolved"],"rebatesUnresolvedAllStrategies":fees["rebateRowsUnresolved"],"mtmCertified":False},"orderAuthority":False,"fullNativeBt":False,"releaseRecommended":False,"limits":["Hash and applicability check of peer's offline repair patch only. No applying patch or duplicating peer test run. Actual poll/quote/pending/partial/preemption timing remains unproven.","Historical notification and grouped-close owner candidates are review classifications, not verified P91 owner/fill matches. Counts refer to prior different review stages and must not be summed.","No new access to previously restricted private evidence. Signed exact owner IDs, marks, initial positions/equity and complete flows are needed for official acceptance."]}
    Path(C+"handoff/core-remaining-proof-audit.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("CORE_PROOF_AUDIT",len(pins),repair["testsPassed"])
if __name__=="__main__":main()
