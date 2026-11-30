"""Final offline evidence closure: no additional threshold search or order authority."""
import collections,gzip,hashlib,json,math,pathlib,subprocess
D=pathlib.Path("docs/research");HOME=pathlib.Path.home()
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
PEERS={"gpt01":"60af123f162e3f10382092f65e4b6528eadf28fe","gpt02":"d71e51947dee5ac09775099d3359579d60549639","gpt03":"38fcdce54d38cc1ade0713d7cc6886b79b2efb5e","gpt04":"b308a639d4801f465cf25a0103a5738a742de4d3"}
def git(*a):return subprocess.check_output(["git",*a])
def sha(b):return hashlib.sha256(b).hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main():
    pins={}
    def load(name):
        b=(D/name).read_bytes();pins[name]=sha(b);return json.loads(b)
    def peer(k,p):
        b=git("show",PEERS[k]+":"+p);pins[k+"/"+p]=sha(b);return json.loads(b)
    h=load("STABLE4_T13_ANNUAL_ENTRY_HEADROOM_20261130.json")
    ha=load("STABLE4_T13_ANNUAL_ENTRY_HEADROOM_AUDIT_20261130.json")
    o=load("STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json")
    oa=load("STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_AUDIT_20261130.json")
    st=load("STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_20261130.json")
    q=peer("gpt03","docs/research/gpt03-data-infrastructure/q102-funding-raw-lineage-audit.json")
    sz=peer("gpt02","docs/research/gpt02-secondary-20261129/HYPE-sizing-lineage-audit.json")
    v=peer("gpt01","docs/research/stable4-dd30-gpt01/handoff/v4-p91-historical-loss-attribution.json")
    assert q["modeledEventMismatch"]==q["rateMismatch"]==0 and q["rawRateRowsVerified"]==51551
    assert not sz["exactH48ProductionSizingVerified"] and sz["nativeCoordinatorQuantitySuppliedExternally"] and not sz["signedMtmVerified"]
    assert not v["releaseRecommended"] and not o["overdueAdopted"] and not h["headroomAdopted"]
    assert all(z["finalEquity"] is None for z in st["results"])
    tapeRaw=(D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_TAPE_20261130.json.gz").read_bytes()
    assert sha(tapeRaw)==o["inputReceipt"]["candidateTapeSha256"]==h["inputReceipt"]["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(tapeRaw))["candidates"];pins["overdueCandidateTape"]=sha(tapeRaw);cs={x["id"]:x for x in tape}
    # Match latest independent M5 evidence against every modeled HYPE/IDLE entry.
    secondary={}
    for runner in ("HYPE","IDLE"):
        p="docs/research/gpt02-secondary-20261129/integration-tapes/M5-exits-v2-"+runner+"-m5-exits.jsonl.gz"
        b=git("show",PEERS["gpt02"]+":"+p);pins["gpt02/"+p]=sha(b)
        rr=list(map(json.loads,gzip.decompress(b).splitlines()));idx={(x["symbol"],x["entryTs"]):x for x in rr};assert len(idx)==len(rr)
        matched=0;reasons=0;markCount=0;reasonDetails=[]
        for c in tape:
            if c["runner"]!=runner or c["entryFilter"] is not None:continue
            m=idx[(c["symbol"],c["entryTs"])]["model"]
            assert all(c[k]==m[k] for k in ("entryPrice","exitPrice","exitTs"))
            reasons+=c["exitReason"]!=m["exitReason"];matched+=1;markCount+=len(m["marks"])
            if c["exitReason"]!=m["exitReason"]:reasonDetails.append({"id":c["id"],"jointLabel":c["exitReason"],"peerLabel":m["exitReason"]})
        secondary[runner]={"matchedEntryExitPriceTime":matched,"reasonLabelDifferences":reasons,"reasonDetails":reasonDetails,"peerHoldingMarks":markCount,"actualFillCertified":False}
    assert secondary["HYPE"]["matchedEntryExitPriceTime"]==27 and secondary["IDLE"]["matchedEntryExitPriceTime"]==174
    root=HOME/"disdex-t13-annual-entry-headroom-20261130";arms={};clockset=None
    for z in h["results"]:
        key=f'{z["variant"]}-{z["bps"]}-{z["mode"]}';d=root/key
        for f,hash0 in z["ledgerSha256"].items():assert sha((d/f).read_bytes())==hash0
        decisions=list(rows(d/"decisions.jsonl.gz"));ad={x["id"]:x for x in decisions if x["reason"]=="MODEL_ADMITTED"}
        entryclocks={x["atMs"] for x in ad.values()};drift=[];ep=[];current=None;last=None;sampleIndex={r:1. for r in z["runnerMaxDd"]};peak=sampleIndex.copy();pnl={r:0. for r in peak};previous=10000.;first=None;maxdd=0.;maxerr=0.;n=0
        for m in rows(d/"mtm.jsonl.gz"):
            t=m["atMs"];n+=1;eq=m["equity"]
            p=m["runnerMtm"];assert near(eq,10000+sum(p.values()))
            for r in peak:
                f=1+(p[r]-pnl[r])/previous;assert f>0
                sampleIndex[r]*=f;peak[r]=max(peak[r],sampleIndex[r])
            maxdd=max(maxdd,1-sampleIndex["Q102"]/peak["Q102"])
            if m["runnerMaxDd"]["Q102"]>.30+1e-12 and first is None:
                first={"ts":t,"eventDd":m["runnerMaxDd"]["Q102"],"sampledDd":maxdd,"activeQ102":[i for i in m["active"] if ad[i]["runner"]=="Q102"],"equity":eq}
            breached=m["cryptoGross"]>3+1e-9 or m["stockGross"]>4+1e-9 or m["gross"]>4.25+1e-9
            if breached:
                assert last and set(m["active"])==set(last["active"]) and t not in entryclocks
                assert m["stockGross"]==0 and m["cryptoGross"]>3 and m["gross"]==m["cryptoGross"]
                drift.append(t)
                if current is None:current=dict(start=t,end=t,rows=0,maxGross=0.,activeIdsAtPeak=[],peakTs=t)
                current["end"]=t;current["rows"]+=1
                if m["gross"]>current["maxGross"]:current.update(maxGross=m["gross"],activeIdsAtPeak=m["active"],peakTs=t)
            elif current is not None:ep.append(current);current=None
            previous=eq;pnl=p;last=m
        if current:ep.append(current)
        assert n==105121 and len(drift)==59 and len(set(drift))==59 and first
        assert abs(maxdd-z["runnerMaxDd"]["Q102"])<.001
        assert not any(x["runner"]=="Q102" and x["atMs"]>first["ts"] for x in ad.values())
        assert not any(t in entryclocks for t in drift)
        if clockset is None:clockset=drift
        else:assert clockset==drift
        arms[key]={"mtmRows":n,"grossDriftRows":len(drift),"entriesAtDriftClocks":0,"grossEpisodes":ep,"maxGross":max(e["maxGross"] for e in ep),"firstQ102DD30":first,"sampledQ102MaxDd":maxdd,"eventQ102MaxDd":z["runnerMaxDd"]["Q102"],"q102EntriesAfterObservedDD30":0,"finalEquity":z["finalEquity"],"accountMaxDd":z["maxDd"]}
    assert len(arms)==4 and len(clockset)==59
    # Compare already completed artificial-market matrix; never reuse as approval.
    synthetics={}
    for name in ("STABLE4_T15_COMMON_SIX_MATRIX_20261130.json","STABLE4_T15_SEVEN_BASIS_MATRIX_20261130.json"):
        x=load(name);synthetics[name]={"schema":x.get("schema"),"orderAuthority":x.get("orderAuthority"),"fullNativeSevenRunnerBt":x.get("fullNativeSevenRunnerBt"),"summaryFields":{k:v for k,v in x.items() if not isinstance(v,(list,dict))}}
    rec={"schema":"stable4-gpt04-final-offline-closure/v1","status":"OFFLINE_RESEARCH_DELIVERABLES_COMPLETE_NATIVE_CERTIFICATION_BLOCKED","base":BASE,"peerCommits":PEERS,"evidencePins":pins,"orderAuthority":False,"productionChanged":False,"releaseRecommended":False,"nativeAnnualCertified":False,"nativeSyntheticCertified":False,"officialMtmCertified":False,"strictAnnualReturnAvailable":False,"sensitivityAdopted":False,"latestSecondaryM5Parity":secondary,"headroom":{"arms":arms,"uniqueDriftClocks":clockset,"uniqueDriftClockCount":len(clockset),"totalDriftRows":sum(x["grossDriftRows"] for x in arms.values()),"mtmRows":sum(x["mtmRows"] for x in arms.values()),"noNewEntriesAtBreachClocks":True},"q102PublicFunding":{"rawRows":q["rawRateRowsVerified"],"modeledEvents":sum(q["modeledEventCounts"].values()),"mismatches":0,"officialAccountCertified":False},"syntheticReceipts":synthetics,"blockers":[{"id":"Q102_STRICT_EXIT","status":"UNRESOLVED","required":"Actual executable decision/exit evidence, or separately approved overdue lifecycle. Strict 8 arms lack annual terminal equity."},{"id":"H48_SIZING","status":"EXTERNAL_PROVENANCE_REQUIRED","required":"Source-bound approved quantity formula and signed matching equity/quote/notional. Cap-only 1.5x does not determine quantity."},{"id":"V52_L2","status":"DATA_UNAVAILABLE","required":"Historical synchronized ASTER/reference L2 with snapshots and gap-free incremental sequence; Yahoo proxy insufficient."},{"id":"OFFICIAL_MTM","status":"PRIVATE_ORIGINAL_UNAVAILABLE","required":"Exact protected raw capture path or independently authorized export; 193 trades / 560 income original records; lossless IDs and owner mapping. No new signed request performed."},{"id":"RISK_OUTCOME","status":"NOT_PASSED","required":"Headroom 59 unique clocks, Q102 cumulative DD >30 in all 4, account DD >30 in all 4; artificial-market risk outcomes fail. No forced liquidation or optimized threshold claimed."}],"decision":"Freeze evidence. No repeated parameter sweep on the same annual period. Separate genuinely new data/approved contract from already completed model research."}
    p=D/"STABLE4_GPT04_FINAL_OFFLINE_CLOSURE_20261130.json";p.write_bytes((json.dumps(rec,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("CLOSURE",json.dumps({"status":rec["status"],"secondary":secondary,"headroom":{k:{'episodes':len(x['grossEpisodes']),'maxGross':x['maxGross'],'firstQ102DD30':x['firstQ102DD30'],'eventQ102MaxDd':x['eventQ102MaxDd']} for k,x in arms.items()},"uniqueClocks":len(clockset),"blockers":len(rec["blockers"])},separators=(",",":")),flush=True)
if __name__=="__main__":main()
