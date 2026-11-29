"""Validate all six research strict-rank arms without changing adopted source."""
import collections,gzip,hashlib,json,math
from pathlib import Path
P=Path("docs/research/stable4-dd30-gpt01")
def read(p):
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix==".gz" else b)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    result=[]
    for folder in sorted((P/"v4-synthetic-strict-rank").iterdir()):
        if not folder.is_dir():continue
        base=P/"v4-synthetic"/folder.name/"exit"
        f="T03-independent-model-exits.json.gz"
        a=read(base/f)["models"];b=read(folder/f)["models"]
        aa={x["key"]:x for x in a};bb={x["key"]:x for x in b}
        assert len(aa)==len(a)==len(bb)==len(b) and aa.keys()==bb.keys()
        labels=collections.Counter()
        for k,x in aa.items():
            y=bb[k]
            if x["reason"]!=y["reason"]:
                assert x["candidate"]["route"] in ("R21_OLD24","R21_NEW48")
                assert x["reason"]=="TIME" and y["reason"] in ("R21_TIME24","R21_TIME48")
                labels[y["reason"]]+=1
            assert {k:v for k,v in x.items() if k!="reason"}=={k:v for k,v in y.items() if k!="reason"},k
        summary=read(folder/"T03-exit-summary.json")
        orig=read(base/"T03-exit-summary.json")
        assert summary["admissionMode"]=="NATIVE_RANK_HOLD_SENSITIVITY"
        assert summary["marketMode"]=="SYNTHETIC_NO_FUNDING"
        assert summary["candidates"]==len(a)
        assert not summary["orderAuthority"] and not summary["venueFillCertified"] and not summary["fullNativeBt"]
        arms=[]
        for r,o in zip(summary["results"],orig["results"]):
            assert (r["bps"],r["sizing"])==(o["bps"],o["sizing"])
            q=read(folder/f'T03-{r["bps"]}-{r["sizing"]}.json.gz')
            assert q["summary"]==r and len(q["marks"])==105121
            assert len(q["admission"])==len(a)==len({x["key"] for x in q["admission"]})
            assert len(q["ledger"])==r["closed"]
            assert sum(x["netPnl"]>0 for x in q["ledger"])==r["wins"]
            assert not q["fundEvents"]
            grouped=collections.defaultdict(list)
            for x in q["admission"]:grouped[x["ts"]].append(x)
            hold_clocks=0;multiple_entries=0
            for t,rows in grouped.items():
                held=False;entries=0
                for x in rows:
                    reason=x["reason"]
                    if held:assert reason=="HIGHER_RANK_ADMISSION_HOLD",(folder.name,t,x)
                    elif reason=="HIGHER_RANK_ADMISSION_HOLD":raise AssertionError("hold without higher block")
                    if reason=="MODEL_ENTER":entries+=1
                    if reason not in ("MODEL_ENTER","LATE_FIRST_OBSERVATION","HIGHER_RANK_ADMISSION_HOLD"):held=True
                hold_clocks+=held;multiple_entries+=entries>1
            for x in q["ledger"]:
                sign=1 if x["side"]=="LONG" else -1
                assert math.isclose(x["netPnl"],sign*x["qty"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"],abs_tol=1e-7)
                assert x["capitalLockMs"]==x["exitTs"]-x["entryTs"]
            arms.append({"bps":r["bps"],"sizing":r["sizing"],"strictEquity":r["terminalMarkedEquity"],"baselineEquity":o["terminalMarkedEquity"],"strictDdPct":r["maxObservedDdPct"],"baselineDdPct":o["maxObservedDdPct"],"strictClosed":r["closed"],"strictWins":r["wins"],"rankHoldClocks":hold_clocks,"higherRankHoldCandidates":r["admissionCounts"].get("HIGHER_RANK_ADMISSION_HOLD",0),"preemptCloseRequired":r["admissionCounts"].get("PREEMPT_CLOSE_FILL_REQUIRED",0),"oppositeActive":r["admissionCounts"].get("OPPOSITE_SYMBOL_ACTIVE",0),"sameClockMultipleModeledEntries":multiple_entries})
        result.append({"scenario":folder.name,"candidateCount":len(a),"allIndependentNumericModelsEqual":True,"r21ReasonLabelChanges":dict(labels),"baselineSha256":sha(base/f),"strictSha256":sha(folder/f),"arms":arms})
    assert len(result)==6 and sum(len(x["arms"]) for x in result)==24
    report={"schema":"gpt01-v4-six-strict-rank-audit/v1","sourceCommit":"41a7674285f6db85714d7030beac9c7c458655ff","orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"cases":result,"limitations":["Strict-rank model returns on a blocked higher candidate; accepted same-clock candidates can still be modeled together. Actual runner returns after the first submission and may revisit on a subsequent tick in the 15-minute window; exact polling and quote evidence unavailable.","Preemption requires reconciled close trades; no forced virtual close. Actual native certificate blocks new R21 release, excluded from research performance model.","Native planner uses current equity and venue min-notional/lot filters; fixed-initial model and fee-adjusted exposure are research conventions, not native entry parity.","All synthetic tapes lack funding by design. No live or order authority."]}
    (P/"v4-synthetic-strict-rank-audit.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    for c in result:
        print(c["scenario"],c["candidateCount"],"MODELS_EQUAL",c["allIndependentNumericModelsEqual"],"ARMS",len(c["arms"]))
if __name__=="__main__":main()
