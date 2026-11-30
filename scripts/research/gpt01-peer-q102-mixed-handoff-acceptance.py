"""Audit immutable Q102 research handoff across GPT01/03/04.
No wallet simulation, no strategy changes, no execution."""
import collections,gzip,hashlib,json,subprocess
from pathlib import Path
CORE="a555e507d5c09441daf35c976a90181775cbf07f"
DATA="9d9e64aa2436a9ec206fe5f9028000636c29cf78"
JOINT="82d8a6f23a84565b8a81549d66682e356570c8a7"
P="docs/research/stable4-dd30-gpt01/"
M=300000
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    pins={}
    def get(rev,p):
        ref=rev+":"+p;raw=subprocess.check_output(["git","show",ref]);pins[ref]=sha(raw)
        return json.loads(gzip.decompress(raw) if p.endswith(".gz") else raw)
    man=get(CORE,P+"q102/T05-aster-first-binance-gap-data.json")
    ind=get(DATA,"docs/research/gpt03-data-infrastructure/peer01-mixed-source-independent-audit.json")
    assert ind["annualCounts"]==man["annualCounts"] and ind["warmupH1Counts"]==man["warmupH1Counts"]
    assert ind["rowsVerified"]==2385600 and ind["seriesVerified"]==40
    assert ind["trainingClocksPureAster"]==942 and ind["trainingClocksWithAnyBinanceRow"]==7818
    assert ind["peerReceiptSha256"]==pins[CORE+":"+P+"q102/T05-aster-first-binance-gap-data.json"]
    m={(x["symbol"],x["interval"]):x for x in man["rows"]}
    for x in ind["series"]:
        a=m[x["symbol"],x["interval"]]
        assert x["sha256"]==a["outputSha256"] and x["counts"]==a["counts"]
    ref=get(CORE,P+"q102/T05-d126-reconciled-screen.json")
    old={x["decisionTs"]:x["signal"] for x in ref["observations"] if x["signal"]["side"]}
    assert len(old)==38
    strict=get(CORE,P+"q102-aster-first-exits/T05-independent-exits.json.gz")["rows"]
    overdue=get(CORE,P+"q102-aster-first-overdue-exits/T05-independent-exits.json.gz")["rows"]
    source={x["decisionTs"]:x for x in strict};alt={x["decisionTs"]:x for x in overdue}
    assert len(source)==len(alt)==459 and set(source)==set(alt)
    for t,s in old.items():assert source[t]["signal"]==s
    rep=get(JOINT,"docs/research/STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_20261130.json")
    audit=get(JOINT,"docs/research/STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_AUDIT_20261130.json")
    tp="docs/research/STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_TAPE_20261130.json.gz"
    tape=get(JOINT,tp)["candidates"]
    receipt=rep["inputReceipt"]
    assert receipt["oldQ102Removed"]==38 and receipt["newQ102Candidates"]==459
    assert pins[JOINT+":"+tp]==receipt["candidateTapeSha256"]==audit["candidateTapeSha256"]
    assert len(tape)==len({x["id"] for x in tape})==2886
    q={x["entryTs"]-M:x for x in tape if x["runner"]=="Q102"}
    assert len(q)==459 and set(q)==set(source)
    for p,h in receipt["peerPins"].items():
        raw=subprocess.check_output(["git","show",receipt["peerRef"]+":"+P+p])
        assert sha(raw)==h
    deltas=[]
    for t,r in source.items():
        x=r["exit"];s=r["signal"];c=q[t];y=alt[t]
        assert c["symbol"]==s["symbol"] and c["family"]==s["family"]
        assert c["side"]==("LONG" if s["side"]==1 else "SHORT")
        assert c["requestedGross"]==s["requestedGross"] and c["peerStatus"]==x["status"]
        assert c["route"]==s["family"]+":"+str(s.get("variant",""))
        assert c["referenceVenue"]==r["entryVenue"] and c["entryPrice"]==x.get("entryPrice")
        assert c["exitTs"]==x.get("exitTs") and c["exitPrice"]==x.get("exitPrice")
        assert c["exitReason"]==x.get("reason",x["status"])
        assert c["fundingEvents"]==r["fundingEvents"]
        assert c["entryFilter"]==(x["status"] if x["status"]=="FIRST_CONFIRMED_M5_ZERO_VOLUME" else None)
        assert c["unknownFrom"]==(x["observedThrough"]+M if x["status"]=="TIME_EXIT_PRICE_UNAVAILABLE" else None)
        assert y["signal"]==s and y["entryVenue"]==r["entryVenue"]
        if y!=r:
            z=y["exit"];assert x["status"]=="TIME_EXIT_PRICE_UNAVAILABLE" and z["reason"]=="TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE"
            delay=(z["exitTs"]-x["observedThrough"])//60000
            assert 5<=delay<=60
            deltas.append({"candidateId":c["id"],"decisionTs":t,"strictUnknownFrom":c["unknownFrom"],"referenceExitTs":z["exitTs"],"referenceExitPrice":z["exitPrice"],"delayMinutes":delay,"referenceFundingEventCount":len(y["fundingEvents"])})
    assert len(deltas)==34
    assert len(audit["arms"])==8
    for a in audit["arms"].values():
        assert a["finalEquity"] is None and a["firstUnknownTs"]==1760159400000
        assert a["entryGrossBreaches"]==0 and a["admissionsAfterObservedDd30"]==0
    out={"schema":"gpt01-peer-q102-handoff-acceptance/v1","coreCommit":CORE,"dataCommit":DATA,"jointCommit":JOINT,"inputPins":pins,"independentDataRowsVerified":ind["rowsVerified"],"independentSeriesVerified":40,"oldNativeSignalsPreserved":38,"newCandidates":459,"additionalCandidates":421,"jointUniqueCandidates":2886,"jointStrictMappingsVerified":459,"strictPeerPinsVerified":len(receipt["peerPins"]),"strictUnknownArms":8,"strictFirstUnknownTs":1760159400000,"overdueOnlyChanged":34,"overdueUnchanged":425,"overdueDeltas":deltas,"orderAuthority":False,"fullNativeBt":False,"releaseRecommended":False,"limitations":["Audit of immutable modeled candidate evidence and peer receipt, not replay or venue fill certification.","Overdue outcome is separate reference sensitivity; strict tape remains unchanged. No shared-wallet result for overdue tape asserted here.","The 421 added candidates replace old partial coverage, not independent validation of venue execution."]}
    Path(P+"handoff/peer-q102-mixed-handoff-acceptance.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("HANDOFF_ACCEPTED",len(q),len(old),len(deltas),len(receipt["peerPins"]))
if __name__=="__main__":main()
