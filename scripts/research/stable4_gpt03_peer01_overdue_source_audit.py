"""Independent check of GPT01 strict/overdue Q102 candidate tapes against audited market rows.
Not a wallet replay and not proof of executable fills.
"""
import argparse,collections,gzip,hashlib,json,math,subprocess
from pathlib import Path
from stable4_gpt03_peer01_mixed_source_audit import load,valid,H,M,START,END
STRICT="d7c2170807c292f9fd0dd0aa6490f50990971b4d"
OVERDUE="a555e507d5c09441daf35c976a90181775cbf07f"
JOINT="82d8a6f23a84565b8a81549d66682e356570c8a7"
P="docs/research/stable4-dd30-gpt01/"
def sha(b):return hashlib.sha256(b).hexdigest()
def git(ref,path):return subprocess.check_output(["git","show",ref+":"+path])
def check(b,digest):
    if sha(b)!=digest:raise ValueError("source hash")
    return b
def near(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-10)
def verify_delay(old,new,rows):
    x,y=old["exit"],new["exit"];sig=new["signal"]
    assert x["status"]=="TIME_EXIT_PRICE_UNAVAILABLE" and y["status"]=="MODELED_EXIT_NOT_FILL"
    assert y["reason"]=="TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE"
    assert set(k for k in old.keys()|new.keys() if old.get(k)!=new.get(k))<= {"exit","exitVenue","fundingEvents"}
    t=y["modelEntryTs"];deadline=t+sig["maxHoldHours"]*H;end=y["exitTs"]
    assert x["observedThrough"]==deadline and deadline<end<=deadline+24*H
    assert near(x["entryPrice"],y["entryPrice"])
    wait=[rows[k] for k in range(deadline-M,end,M)]
    assert all(r[5]==0 for r in wait[:-1]) and wait[-1][5]>0 and near(wait[-1][4],y["exitPrice"])
    assert len({r[-1] for r in wait})==1 and wait[-1][-1]==new["exitVenue"]
    hard=y["entryPrice"]*(1-sig["side"]*sig["hardStop"])
    assert all(r[3]>hard if sig["side"]==1 else r[2]<hard for r in wait)
    return {"decisionTs":new["decisionTs"],"symbol":sig["symbol"],"route":sig.get("variant",sig["family"]),"deadline":deadline,"exitTs":end,"delayMinutes":(end-deadline)//60000,"deadlineVolume":wait[0][5],"exitVolume":wait[-1][5],"entryPrice":y["entryPrice"],"exitPrice":y["exitPrice"],"venue":new["exitVenue"],"newFundingEvents":len(new["fundingEvents"])-len(old["fundingEvents"])}
def main():
    p=argparse.ArgumentParser()
    for k in ("peer","input-audit","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();ib=a.input_audit.read_bytes();i=json.loads(ib)
    sm=git(STRICT,P+"q102-aster-first-exits/T05-independent-exit-summary.json");s=json.loads(sm)
    om=git(OVERDUE,P+"q102-aster-first-overdue-exits/T05-independent-exit-summary.json");o=json.loads(om)
    assert s["inputManifestSha256"]==o["inputManifestSha256"]==i["peerReceiptSha256"]
    assert s["selectorSha256"]==o["selectorSha256"]
    sb=check(git(STRICT,P+"q102-aster-first-exits/T05-independent-exits.json.gz"),s["tapeSha256"])
    ob=check(git(OVERDUE,P+"q102-aster-first-overdue-exits/T05-independent-exits.json.gz"),o["tapeSha256"])
    st=json.loads(gzip.decompress(sb))["rows"];ot=json.loads(gzip.decompress(ob))["rows"]
    assert len(st)==len(ot)==459 and len({r["decisionTs"] for r in st})==459
    series={x["symbol"]:x["sha256"] for x in i["series"] if x["interval"]=="5m"}
    statuses=collections.Counter();entry=collections.Counter();changes=[];fund=0;held=0;entry_zero=0
    for sym in sorted({x["signal"]["symbol"] for x in ot}):
        bars=load(a.peer/"gpt01-aster-first-q102-inputs"/(sym+"-5m.jsonl.gz"),series[sym])
        for old,new in zip(st,ot):
            if new["signal"]["symbol"]!=sym:continue
            assert old["decisionTs"]==new["decisionTs"] and old["signal"]==new["signal"]
            sig=new["signal"];t=new["decisionTs"];x=new["exit"];statuses[x["status"]]+=1
            assert START<=t<END and t%H==0 and sig["dataCutoffTs"]==t-H
            first=bars[t];following=bars[t+M]
            assert first[-1]==new["confirmationVenue"]
            if x["status"]=="FIRST_CONFIRMED_M5_ZERO_VOLUME":
                assert first[5]==0 and "entryPrice" not in x
                continue
            assert first[5]>0 and x["modelEntryTs"]==t+M and near(x["entryPrice"],following[1])
            assert following[-1]==new["entryVenue"]
            entry[following[-1]]+=1;entry_zero+=following[5]==0
            end=x.get("exitTs",x.get("observedThrough"))
            assert t+M<end<=END
            last=bars[end-M]
            if x["status"]=="MODELED_EXIT_NOT_FILL":assert last[-1]==new["exitVenue"] and last[5]>0
            rr=[bars[k] for k in range(t+M,end,M)]
            assert all(valid(r[:-1],r[0],M) for r in rr)
            assert sorted({r[-1] for r in rr})==new["holdingVenues"] and sum(l[-1]!=r[-1] for l,r in zip(rr,rr[1:]))==new["holdingSourceSwitches"]
            held+=len(rr)
            for f in new["fundingEvents"]:
                ft=f["sourceTs"];at=f["atMs"];mt=f["markTs"];m=bars[mt]
                assert t+M<ft<end and at==(ft+M-1)//M*M and mt==ft//M*M-M and mt+M<=ft
                assert m[-1]==f["venue"] and near(m[4],f["markProxy"]) and near(-sig["side"]*f["rate"]*m[4],f["cashflowPerUnit"])
                fund+=1
            if old!=new:changes.append(verify_delay(old,new,bars))
    assert len(changes)==34 and sum(statuses.values())==459
    assert dict(statuses)==o["counts"]["status"] and fund==o["counts"]["fundingEvents"]
    assert dict(entry)=={"ASTER":272,"BINANCE":55}
    jr=git(JOINT,"docs/research/STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_20261130.json");j=json.loads(jr)
    blocker={x["unresolved"]["firstUnknownTs"] for x in j["results"]}
    assert len(blocker)==1 and all(x["finalEquity"] is None for x in j["results"])
    first=next(x for x in changes if x["decisionTs"]==1760072400000)
    assert first["exitTs"]==next(iter(blocker))
    out={"schema":"gpt03-peer01-overdue-independent-source-audit/v1","strictCommit":STRICT,"overdueCommit":OVERDUE,"jointStrictCommit":JOINT,"inputAuditSha256":sha(ib),"strictTapeSha256":sha(sb),"overdueTapeSha256":sha(ob),"jointStrictReportSha256":sha(jr),"candidateIdentitiesChecked":459,"statuses":dict(statuses),"entryVenueCounts":dict(entry),"entryBarZeroVolumeExPost":entry_zero,"holdingM5RowsChecked":held,"fundingMarkCashflowEventsChecked":fund,"changedCandidates":len(changes),"unchangedCandidates":459-len(changes),"delayMinutesHistogram":dict(sorted(collections.Counter(x["delayMinutes"] for x in changes).items())),"firstJointStrictBlocker":first,"changes":sorted(changes,key=lambda x:x["decisionTs"]),"orderAuthority":False,"actualVenueFillCertified":False,"fullNativeSevenRunnerBt":False,"limits":["Independent exact price, volume, source, clock, hard-stop touch and funding-mark arithmetic check; not a fresh native selector or full exit replay, not independent funding-rate completeness proof.","The overdue sensitivity changes modeled exit time, not adopted logic or actual exchange execution. No future zero-volume information used to deny entry. Joint annual results must be computed by GPT04; strict branch remains incomplete."]}
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,sort_keys=True,indent=2);f.write("\n")
    print(json.dumps({k:v for k,v in out.items() if k not in ("changes","limits")}),flush=True)
if __name__=="__main__":main()
