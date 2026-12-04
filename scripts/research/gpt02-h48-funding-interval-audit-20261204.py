"""GPT02 independent audit of supplied closed candidate intervals and Funding joins.
No owner attestation, starting flatness or complete history is inferred.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import runpy
import subprocess

h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
PIN="79944f251a27fd58372b633763b44123efa05991"
BASE="docs/research/h48-gpt01-official-mtm-20261202/"
def pinned(path):
    return parse(subprocess.check_output(["git","show",PIN+":"+BASE+path]))
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private input in repository")
    j=pinned("aster-archive-funding-review.json")
    review=j["fundingReview"]
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"unexpected authority")
    r=root/"aster-orders-recapture-20261204"
    a=read(r,"funding-interval-review/aggregate-funding-review.json",j["fundingReviewSha256"])
    p=read(r,"funding-interval-review/private-funding-candidates.json",review["privateEvidenceSha256"])
    require(a==review and p["formalDdAdmissible"] is False and p["ownerCertified"] is False,"funding review binding")
    lineage=read(r,"historical-lineage-review/private-lineage-candidates.json","c756f510c52febf484d6dcc048c0908a3b7754810b994021db41d944dd1cb7a9")
    owners={}
    for row in lineage["rows"]:
        k=(row["symbol"],ident(row["orderId"]))
        require(k not in owners and len(row["candidateOwners"])==1,"owner candidate conflict")
        owners[k]=row["candidateOwners"][0]
    om=read(r,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}
    for f in om["pages"]:
        for o in read(r,f["file"],f["sha256"]):
            k=(o["symbol"],ident(o["orderId"]))
            require(k not in orders,"duplicate order");orders[k]=o
    m=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades=defaultdict(list); keys=set(); funding={}; rebates=0
    for f in m["responses"]:
        for t in read(root,f["path"],f["sha256"]):
            if f["kind"]=="userTrades":
                k=(t["symbol"],ident(t["id"]))
                require(k not in keys,"duplicate trade");keys.add(k);trades[k[0]].append(t)
            elif t["incomeType"]=="FUNDING_FEE":
                i=ident(t["tranId"]);require(i not in funding,"duplicate funding ID");funding[i]=t
            elif t["incomeType"]=="APOLLOX_DEX_REBATE_RECOMMENDED":
                rebates+=1
    require(len(keys)==193 and len(funding)==145 and rebates==132,"source counts")
    intervals=defaultdict(list); used=set()
    for iv in p["intervals"]:
        s=iv["symbol"]; lo=iv["start"]; hi=iv["end"]
        require(type(lo) is int and type(hi) is int and lo<hi,"interval bounds")
        ts=sorted((t for t in trades[s] if lo<=t["time"]<=hi),key=lambda t:(t["time"],int(ident(t["id"]))))
        require(bool(ts) and ts[0]["time"]==lo and ts[-1]["time"]==hi,"interval endpoints")
        require([ident(t["id"]) for t in ts]==[ident(i) for i in iv["tradeIds"]],"interval fill coverage/order")
        bal=0
        for index,t in enumerate(ts):
            k=(s,ident(t["id"])); ok=(s,ident(t["orderId"]))
            require(k not in used and ok in orders and owners.get(ok)==iv["owner"],"missing/conflicting candidate or reused fill")
            used.add(k);o=orders[ok]
            require(t["positionSide"]==o["positionSide"]=="BOTH" and t["side"]==o["side"] and t["side"] in ("BUY","SELL"),"side contract")
            require(type(o["reduceOnly"]) is bool,"reduce-only field")
            change=qty(t["qty"])*(1 if t["side"]=="BUY" else -1)
            require(change!=0,"zero fill")
            if bal==0:
                require(index==0 and not o["reduceOnly"],"invalid opening")
            elif bal*change<0:
                require(o["reduceOnly"] and abs(change)<=abs(bal),"unproven reduction/flip")
            else:
                require(not o["reduceOnly"],"invalid addition")
            bal+=change
            require(bal!=0 or index==len(ts)-1,"premature flat")
        require(bal==0,"not closed")
        intervals[s].append(iv)
    require(sum(map(len,intervals.values()))==52,"interval count")
    for rows in intervals.values():
        rows.sort(key=lambda x:x["start"])
        require(all(a["end"]<b["start"] for a,b in zip(rows,rows[1:])),"overlapping intervals")
    expected={}; boundary=ambiguous=0
    for i,x in funding.items():
        rows=intervals[x["symbol"]]
        at=x["time"]
        matches=[v for v in rows if v["start"]<at<v["end"]]
        if any(at in (v["start"],v["end"]) for v in rows):
            boundary+=1;continue
        if len(matches)>1:
            ambiguous+=1;continue
        if matches:expected[i]=matches[0]
    actual={}
    for x in p["fundingCandidates"]:
        i=ident(x["transactionId"])
        require(i not in actual and i in expected and x["interval"]==expected[i] and x["candidateOwner"]==expected[i]["owner"] and x["evidenceClass"]=="CLOSED_CANDIDATE_INTERVAL_NOT_ATTESTED","funding join mismatch")
        actual[i]=x["interval"]
    require(actual==expected and len(actual)==61 and boundary==ambiguous==0,"funding coverage mismatch")
    return {"suppliedClosedIntervalsValidated":52,"fundingExactCandidateJoins":len(actual),"fundingUnmatched":len(funding)-len(actual),"fundingBoundary":boundary,"fundingAmbiguous":ambiguous,"rebatesUnassigned":rebates,"openingFlatnessProven":False,"intervalExhaustivenessProven":False,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
