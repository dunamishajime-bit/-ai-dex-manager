"""GPT03 T11: immutable receipt audit + private offline reconciliation (no venue I/O)."""
import argparse,hashlib,json
from decimal import Decimal
from pathlib import Path
from collections import Counter,defaultdict
DOC=Path(__file__).resolve().parents[2]/"docs/research"
PREFIX="STABLE4_MTM_"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes(),parse_float=Decimal)
def exact_id(v):
    if isinstance(v,bool) or not isinstance(v,(str,int)) or not str(v).isdigit():raise ValueError("lossless numeric ID required")
    return str(v)
def amount(v):
    d=Decimal(str(v))
    if not d.is_finite():raise ValueError("nonfinite amount")
    return d
def receipts():
    files=sorted(DOC.glob(PREFIX+"*.json"))
    d={p.name:json.loads(p.read_bytes()) for p in files}
    def get(name):return d[PREFIX+name+"_20261128.json"]
    full=get("FULL_WINDOW_OWNER_REVIEW");f=get("FINAL_TRADE_ORIGIN_CANDIDATE_REVIEW");fund=get("EXPANDED_FUNDING_OWNER_REVIEW");reb=get("COMMISSION_REBATE_OFFLINE_VALIDATION")
    c=full["capture"]
    assert sum(c["incomeTypes"].values())==c["incomeRows"]
    assert f["officialTradeRows"]==c["officialTradeRows"]==193
    assert f["runnerMatchesAndCandidates"]+f["manualCloseCandidateRows"]+f["manualRoundTripCandidateRows"]+f["mixedRunnerManualCandidateRows"]==193
    assert fund["fundingNewCandidates"]+fund["fundingUnresolved"]==fund["fundingRows"]==145
    assert reb["fundingUnresolved"]==fund["fundingUnresolved"] and reb["rebateRowsUnresolved"]==c["incomeTypes"]["APOLLOX_DEX_REBATE_RECOMMENDED"]
    return {"schema":"gpt03-official-receipt-audit/v1","status":"BLOCKED_RAW_PRIVATE_EVIDENCE_NOT_REACQUIRED","orderAuthority":False,"actualRowsReprocessed":0,"newSignedGet":False,"receipts":[{"path":p.name,"sha256":sha(p)} for p in files],"historicalCapture":{"windows":c["completedWindows"],"trades":193,"income":c["incomeRows"],"incomeTypes":c["incomeTypes"]},"tradeReview":{"classifiedCandidates":193,"runnerMatchesAndCandidates":f["runnerMatchesAndCandidates"],"manualCloseCandidates":f["manualCloseCandidateRows"],"manualRoundTripCandidates":f["manualRoundTripCandidateRows"],"mixedCandidates":f["mixedRunnerManualCandidateRows"],"verifiedOwnerAttestation":False},"funding":{"previousCandidates":fund["fundingPreviousCandidates"],"latestCandidates":fund["fundingNewCandidates"],"unresolved":fund["fundingUnresolved"]},"rebateUnresolved":reb["rebateRowsUnresolved"],"mixedCommissionVerified":f["ethMixedCommissionAllocationVerified"],"fullHistoryProven":full["completeHistoryProven"],"mtmCertified":False,"blockers":["Raw restricted archive path not verified; no new signed GET in GPT03","Exact order/fill/owner evidence, STOP/TP and partial fills not newly reconciled","Starting balances and positions, external flows, full historical marks, mixed fees and rebates missing","No owner attribution from prefix or price/time alone; legacy V12 distinct from V4"]}
def reconcile(data):
    """Input is a private, explicitly normalized export. Never infer ownership."""
    if data.get("sourceClass")!="OFFICIAL_SIGNED_GET_PRIVATE_EXPORT":raise ValueError("official input required")
    trades=data["trades"];orders=data["orders"];owners=data["ownerEvidence"];income=data["income"]
    oi={};conflicts=set();owned=defaultdict(set)
    for r in orders:
        k=(r["accountScope"],r["symbol"],exact_id(r["orderId"]))
        c=r["clientOrderId"]
        if not isinstance(c,str) or not c:raise ValueError("missing client ID")
        if k in oi and oi[k]!=c:conflicts.add(k)
        oi[k]=c
    for r in owners:
        if r.get("evidenceClass")!="EXACT_ORDER_OWNER_ATTESTED":continue
        k=(r["accountScope"],r["symbol"],exact_id(r["orderId"]))
        if k in oi and oi[k]==r["clientOrderId"] and k not in conflicts:owned[k].add(r["owner"])
    keys=set();rows=[];duplicate=0;totals=defaultdict(Decimal)
    for r in trades:
        key=(r["accountScope"],r["symbol"],exact_id(r["tradeId"]))
        if key in keys:duplicate+=1;continue
        keys.add(key);k=(r["accountScope"],r["symbol"],exact_id(r["orderId"]))
        matches=owned[k]
        owner=next(iter(matches)) if len(matches)==1 else None
        status="EXACT_OWNER" if owner else "AMBIGUOUS_OWNER" if len(matches)>1 or k in conflicts else "UNRESOLVED_OWNER"
        for f in ("quantity","price","realizedPnl","commission"):amount(r[f])
        if amount(r["quantity"])<=0 or amount(r["price"])<=0 or amount(r["commission"])<0:raise ValueError("invalid fill economics")
        rows.append({"tradeKey":key,"orderKey":k,"owner":owner,"status":status})
    ikeys=set();dup_income=0
    for r in income:
        k=(r["accountScope"],r["incomeType"],exact_id(r["transactionId"]))
        if k in ikeys:dup_income+=1;continue
        ikeys.add(k);totals[(r["accountScope"],r["asset"],r["incomeType"])]+=amount(r["income"])
    # No summing fill PnL with income PnL: these can be the same economic event.
    return {"schema":"gpt03-private-reconciliation/v1","status":"REVIEW_ONLY_NOT_MTM_CERTIFIED","orderAuthority":False,"tradeRows":rows,"ownerCounts":dict(Counter(r["status"] for r in rows)),"duplicateTradeKeys":duplicate,"duplicateIncomeKeys":dup_income,"conflictingOrderKeys":len(conflicts),"incomeTotals":[{"accountScope":k[0],"asset":k[1],"type":k[2],"value":str(v)} for k,v in sorted(totals.items())],"mtmCertified":False,"mtmMissing":["verified starting positions/equity","complete positions and external cash flows","time-aligned marks","income to fills and owner interval evidence"]}
def main():
    p=argparse.ArgumentParser();p.add_argument("--receipt",type=Path);p.add_argument("--private-input",type=Path);p.add_argument("--private-output",type=Path);a=p.parse_args()
    if a.receipt:
        a.receipt.write_text(json.dumps(receipts(),sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
    elif a.private_input and a.private_output:
        root=Path(__file__).resolve().parents[2]
        dest=a.private_output.resolve()
        if dest.is_relative_to(root) or dest==a.private_input.resolve():raise ValueError("private output must be outside repo and distinct")
        with dest.open("x",encoding="utf8") as f:json.dump(reconcile(read(a.private_input)),f,indent=2)
    else:raise ValueError("receipt or private input/output required")
if __name__=="__main__":main()
