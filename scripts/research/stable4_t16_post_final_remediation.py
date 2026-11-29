"""Post-final peer evidence intake; research only, no authority."""
import collections,gzip,hashlib,json,pathlib,subprocess
ROOT=pathlib.Path(__file__).resolve().parents[2]
D=ROOT/"docs/research"
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
REFS={"gpt01":"c5872860b09b2546f476ef734cd35ed073d9dd89","gpt02":"9469b3c5","gpt03":"57c27286"}
P1="docs/research/stable4-dd30-gpt01/"
P2="docs/research/gpt02-secondary-20261129/"
P3="docs/research/gpt03-data-infrastructure/"
START,END,H=1759276800000,1790812800000,3600000
def git(*args):return subprocess.check_output(["git",*args],cwd=ROOT)
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    refs={k:git("rev-parse",v).decode().strip() for k,v in REFS.items()}
    prior=json.loads((D/"STABLE4_T16_FINAL_RESEARCH_AUDIT_20261130.json").read_bytes())
    pins={}
    def blob(k,p):
        b=git("show",refs[k]+":"+p);pins[k+"/"+p]=sha(b);return b
    def obj(k,p):return json.loads(blob(k,p))
    for k,c in refs.items():
        subprocess.check_call(["git","merge-base","--is-ancestor",prior["pinnedCommits"][k],c],cwd=ROOT)
    q=obj("gpt01",P1+"q102-all-ready-canonical/T05-ready-clock-canonical-selector.json")
    qcache=obj("gpt01",P1+"q102/T05-cache-source-prefix-equivalence.json")
    old=json.loads(gzip.decompress(blob("gpt01",P1+"q102/T05-annual-clock-candidates.json.gz")))
    assert q["sourceCommit"]==qcache["sourceCommit"]==BASE
    rows=q["rows"];assert len(rows)==len({r["decisionTs"] for r in rows})==942
    assert all(START<=r["decisionTs"]<END and r["decisionTs"]%H==0 for r in rows)
    before={m["signal"]["referenceTs"]:m["signal"] for m in old["candidateModels"]}
    after={m["decisionTs"]:m["signal"] for m in rows if m["signal"]["side"]!=0}
    assert before==after and len(after)==38
    assert qcache["symbolClockWindowChecks"]==18840 and qcache["monthSymbolChecks"]==40
    assert q["blockedClocks"]==7818 and not q["fullAnnualReplay"]
    idle=obj("gpt02",P2+"IDLE-unresolved-clock-audit.json")
    assert idle["uniqueMissingH1"]==1338 and idle["uniqueMissingH1With12M5"]==0 and idle["retainedUnknown"]==51
    l2=obj("gpt03",P3+"v52-annual-l2-inventory/manifest.json")
    raw=blob("gpt03",P3+"v52-annual-l2-inventory/annual-hourly-source-index.json.gz")
    assert sha(raw)==l2["index"]["sha256"] and len(raw)==l2["index"]["bytes"]
    idx=list(map(json.loads,gzip.decompress(raw).splitlines()))
    expected={(t,s,v) for t in range(START,END,H) for s in ("AMZN","META","MSFT","NVDA","TSLA") for v in ("ASTER","HYPERLIQUID_XYZ")}
    assert len(idx)==87600 and {(x["hourOpenTime"],x["symbol"],x["venue"]) for x in idx}==expected
    coverage=collections.Counter((x["priority"],x["status"]) for x in idx)
    assert coverage==collections.Counter({(x["priority"],x["status"]):x["count"] for x in l2["coverageByPriority"]})
    assert l2["verifiedLocalFiles"]==22 and l2["notAcquiredFiles"]==87578 and not l2["fullAnnualL2Certified"]
    rawintake=blob("gpt03","scripts/research/stable4_gpt03_mtm_raw_intake.py")
    assert b'RAW_BYTES_AND_PRIOR_CAPTURE_COUNTS_REVIEWED' in rawintake
    v4=obj("gpt01",P1+"handoff/v4-native-timing-gap-audit.json")
    assert v4["knownIssue"]["classificationMismatch"] and v4["entryWindowMs"]==900000
    repair=json.loads((D/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.json").read_bytes())
    assert repair["testsPassed"]==10 and not repair["productionChanged"] and not repair["orderAuthority"]
    for p,h in repair["sourcePins"].items():assert sha(git("show",BASE+":"+p))==sha(git("show","HEAD:"+p))==h
    out={"schema":"stable4-t16-post-final-remediation/v1","status":"ADDITIONAL_RESEARCH_VERIFIED_CERTIFICATION_BLOCKED","orderAuthority":False,"productionChanged":False,"releaseRecommended":False,"fullNativeSevenRunnerBt":False,"officialMtmCertified":False,"peerCommits":refs,"priorAuditSha256":sha((D/"STABLE4_T16_FINAL_RESEARCH_AUDIT_20261130.json").read_bytes()),"peerPins":pins,"q102":{"evaluatedReadyClocks":942,"newlyEvaluatedPreviouslyScreenedClocks":q["screenedClocksNowEvaluated"],"blockedClocks":7818,"candidates":38,"signalContentDifferences":0,"symbolClockChecks":18840,"directNativeAllReadyCertified":False},"idle":{"unknownCandidates":60,"retainedUnknown":51,"missingH1":1338,"fullyM5RecoverableCandidateWindows":0},"v52":{"annualFileKeys":len(idx),"verifiedLocalFiles":22,"notAcquired":87578,"regularSessionKeys":17510,"verifiedRegularSessionFiles":18,"fullAnnualL2Certified":False},"v4":{"offlineRepairCandidateTestCount":10,"entryWindowMs":900000,"patchSha256":repair["patchSha256"],"reportSha256":sha((D/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.json").read_bytes()),"nativeLifecycleCertified":False},"official":{"intakeValidatorAvailable":True,"recoveredRawRows":0,"signedRequests":0,"ownerCertified":False,"mtmCertified":False},"remaining":["Q102 native ASTER source gaps; all-ready direct native parity not certified.","IDLE missing TAO history, V52 full initialized paired L2 and reference coverage.","Official signed raw export location unverified. Existing receipts do not prove wire provenance or complete account ledger.","V4 patch not applied or deployed; exact poll/partial/pending lifecycle remains unproven.","HYPE DD and external sizing contract discrepancy; FET hold contract; all diagnostic DD outcomes remain unchanged."]}
    (D/"STABLE4_T16_POST_FINAL_REMEDIATION_20261130.json").write_bytes((json.dumps(out,indent=2,sort_keys=True)+"\n").encode())
    print(json.dumps({k:out[k] for k in ("status","q102","idle","v52","v4","official")},indent=2))
if __name__=="__main__":main()
