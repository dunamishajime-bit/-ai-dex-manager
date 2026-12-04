"""GPT02 audit archived V4 candidate intents and expanded funding, offline only."""
import argparse
from collections import defaultdict,Counter
import json
from pathlib import Path
import runpy
import subprocess
h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
PIN="045fa5169c08d6e2ff9b8f623b92acbc418c81d0"
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private input inside repo")
    j=parse(subprocess.check_output(["git","show",PIN+":docs/research/h48-gpt01-official-mtm-20261202/aster-v4-intent-review.json"]))
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"unexpected authority")
    r=root/"aster-orders-recapture-20261204"; q=j["intentReview"]; f=j["expandedFundingReview"]; v=r/"v4-intent-review"
    a=read(v,"aggregate-intent-review.json",j["intentReviewSha256"])
    p=read(v,"private-intent-candidates.json",q["privateEvidenceSha256"])
    fa=read(v,"aggregate-expanded-funding-review-v2.json",j["expandedFundingReviewSha256"])
    fp=read(v,"private-expanded-funding-review-v2.json",f["privateEvidenceSha256"])
    require(a==q and fa==f and fp["formalDdAdmissible"] is False,"evidence binding")
    l=read(r,"historical-lineage-review/private-lineage-candidates.json","c756f510c52febf484d6dcc048c0908a3b7754810b994021db41d944dd1cb7a9")
    prior={(x["symbol"],ident(x["orderId"])):x["candidateOwners"][0] for x in l["rows"]}
    om=read(r,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}
    for page in om["pages"]:
        for o in read(r,page["file"],page["sha256"]):
            k=(o["symbol"],ident(o["orderId"]))
            require(k not in orders,"duplicate order");orders[k]=o
    m=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades=defaultdict(list); counts=Counter(); funding={}; ids=set()
    for page in m["responses"]:
        for t in read(root,page["path"],page["sha256"]):
            if page["kind"]=="userTrades":
                k=(t["symbol"],ident(t["id"]))
                require(k not in ids,"duplicate fill");ids.add(k);trades[k[0]].append(t)
                counts[(k[0],ident(t["orderId"]))]+=1
            elif t["incomeType"]=="FUNDING_FEE":
                k=ident(t["tranId"]);require(k not in funding,"duplicate funding");funding[k]=t
    require(len(ids)==193 and len(funding)==145,"source totals")
    accepted=set(); action_counts=Counter()
    for x in p["matches"]:
        i=x["intent"];c=i["command"];k=(x["symbol"],ident(x["orderId"]))
        require(k in counts and k not in prior and k in orders,"unexpected order")
        o=orders[k];action=c["action"];side=c["positionSide"]
        require(action in ("ENTRY","EXIT","STOP","TP") and side in ("LONG","SHORT"),"intent action")
        expected="BUY" if (side=="LONG")== (action=="ENTRY") else "SELL"
        require(x["stage"]==i["stage"]=="TERMINAL" and x["action"]==i["action"]==action and x["legSymbol"]==c["symbol"]==k[0],"intent binding")
        require(i["legId"]==c["legId"] and i["sequence"]==c["sequence"],"leg binding")
        require(ident(i["venueOrderId"])==k[1] and x["clientOrderId"]==i["clientOrderId"]==o["clientOrderId"],"exact triple")
        require(o["positionSide"]=="BOTH" and o["side"]==expected and o["reduceOnly"] is (action!="ENTRY"),"side/reduceOnly")
        require(qty(o["executedQty"])<=qty(c["quantity"]),"quantity bound")
        require(x["evidenceClass"]=="V4_EXECUTION_INTENT_EXACT_ORDER_CANDIDATE_NOT_ATTESTED","authority escalation")
        accepted.add(k);action_counts[action]+=1
    require(len(p["matches"])==52 and len(accepted)==27 and sum(counts[k] for k in accepted)==30,"intent coverage")
    owners={}
    for x in fp["owners"]:
        k=(x["symbol"],ident(x["orderId"]))
        require(k not in owners and k in counts,"candidate conflict");owners[k]=x["candidateOwner"]
    require(set(owners)==set(prior)|accepted and all(owners[k]==v for k,v in prior.items()) and len({owners[k] for k in accepted})==1,"owner candidate extension")
    require(sum(counts[k] for k in owners)==164,"candidate fill coverage")
    intervals=defaultdict(list);used=set()
    for iv in fp["intervals"]:
        s=iv["symbol"];lo=iv["start"];hi=iv["end"]
        require(lo<hi,"interval bounds")
        ts=sorted((t for t in trades[s] if lo<=t["time"]<=hi),key=lambda t:(t["time"],int(ident(t["id"]))))
        require(ts and ts[0]["time"]==lo and ts[-1]["time"]==hi and [ident(t["id"]) for t in ts]==[ident(x) for x in iv["tradeIds"]],"interval coverage")
        bal=0
        for n,t in enumerate(ts):
            k=(s,ident(t["id"]));ok=(s,ident(t["orderId"]))
            require(k not in used and owners.get(ok)==iv["owner"],"fill reuse or owner mismatch");used.add(k)
            o=orders[ok];require(t["positionSide"]==o["positionSide"]=="BOTH" and t["side"]==o["side"],"side mismatch")
            change=qty(t["qty"])*(1 if t["side"]=="BUY" else -1)
            require(change!=0,"zero fill")
            if bal==0:require(n==0 and o["reduceOnly"] is False,"opening")
            elif bal*change<0:require(o["reduceOnly"] is True and abs(change)<=abs(bal),"reduction")
            else:require(o["reduceOnly"] is False,"addition")
            bal+=change
            require(bal!=0 or n==len(ts)-1,"premature flat")
        require(bal==0,"not closed");intervals[s].append(iv)
    require(sum(map(len,intervals.values()))==64,"interval count")
    expected={}
    for i,t in funding.items():
        rows=intervals[t["symbol"]];at=t["time"]
        matches=[v for v in rows if v["start"]<at<v["end"]]
        if len(matches)==1 and not any(at in (v["start"],v["end"]) for v in rows):expected[i]=matches[0]
    actual={}
    for x in fp["fundingCandidates"]:
        i=ident(x["transactionId"])
        require(i not in actual and i in expected and x["interval"]==expected[i] and x["candidateOwner"]==expected[i]["owner"],"funding join")
        actual[i]=x["interval"]
    require(actual==expected and len(actual)==80,"funding coverage")
    return {"intentRecordsVerified":52,"newOrders":27,"newFills":30,"candidateFills":164,"unresolvedFills":29,"closedIntervalsValidated":64,"fundingCandidates":80,"fundingUnmatched":65,"archivedSourceFilesIndependentlyRead":False,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
