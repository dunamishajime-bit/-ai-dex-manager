"""Audit V4 single-gap observations against immutable prior candidate tape."""
import collections,gzip,hashlib,json,subprocess
from pathlib import Path
CORE="61315b8addcf7e228edf9338ceb9ffcce593c198"
P=Path("docs/research/stable4-dd30-gpt01")
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    oldpath=P/"v4-entry/T03-unique-candidates.json.gz"
    oldraw=subprocess.check_output(["git","show",CORE+":"+oldpath.as_posix()])
    old={x["key"]:x for x in json.loads(gzip.decompress(oldraw))["candidates"]}
    p=P/"v4-single-btc-gap/T03-gap-recovery.json.gz";raw=p.read_bytes();d=json.loads(gzip.decompress(raw))
    assert len(old)==1464 and len(d["records"])==d["recoveredClocks"]==81 and d["blockedClocks"]==0
    grouped=collections.defaultdict(list)
    for r in d["records"]:
        assert r["status"]=="OBSERVED" and r["sourceCutoffTs"]==r["t"]-3600000
        for c in r["candidates"]:
            k="|".join(map(str,[c["symbol"],c["route"],c["effectiveSide"],c["eligibleEntryTs"]]))
            assert c["eligibleEntryTs"]<=r["t"] and not c["orderEnabled"]
            grouped[k].append((r["t"],c))
    assert sum(map(len,grouped.values()))==35 and len(grouped)==18
    assert len(set(grouped)-set(old))==17 and len(set(grouped)&set(old))==1
    entries=[]
    for k,rr in sorted(grouped.items()):
        t,c=min(rr,key=lambda x:x[0]);assert t==c["eligibleEntryTs"]
        entries.append({"key":k,"firstObservedTs":t,"entryEligibleTs":c["eligibleEntryTs"],"firstObservedAtEligibleClock":True,"candidate":c,"previousFirstObservedTs":old[k]["firstObservedTs"] if k in old else None,"observations":len(rr)})
    report={"schema":"gpt01-v4-single-gap-candidate-reconciliation/v1","sourceCommit":CORE,"priorCandidateSha256":sha(oldraw),"recoverySha256":sha(raw),"priorUniqueCandidates":1464,"recoveredClocks":81,"newObservationCount":35,"recoveredUnique":18,"additionalUnique":17,"previousLateCandidateRecovered":1,"unionUnique":1481,"remainingPriorNativeErrorClocks":34,"candidateEntries":entries,"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"limits":["Only 81 old BTC gap clocks recovered; 34 old native internal errors remain. Candidate observations are not fills or admissions. Overlapping old late candidate must be replaced, not appended.","No portfolio result for the supplemental candidate tape; old wallet preserved. No production changes."]}
    (p.parent/"T03-gap-reconciliation.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("V4_GAP_RECONCILED",len(grouped),17,1,1481)
if __name__=="__main__":main()
