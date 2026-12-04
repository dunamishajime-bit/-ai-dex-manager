"""Verify exact external exit candidates and all supplied funding intervals offline."""
import argparse
from collections import defaultdict,Counter
from pathlib import Path
import json,runpy,subprocess
h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
PIN="9e7b476c2b035a57728409a02c610cf76ac3a200"
def key(x):return (x["symbol"],ident(x["orderId"]))
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private source inside repo")
    j=parse(subprocess.check_output(["git","show",PIN+":docs/research/h48-gpt01-official-mtm-20261202/aster-external-exit-review.json"]))
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"authority")
    r=root/"aster-orders-recapture-20261204";v=r/"external-exit-review"
    a=read(v,"aggregate-external-review.json",j["externalReviewSha256"])
    p=read(v,"private-external-review.json",a["privateEvidenceSha256"])
    b=read(v,"aggregate-expanded-review.json",j["expandedReviewSha256"])
    e=read(v,"private-expanded-review.json",b["privateEvidenceSha256"])
    old=read(r/"idle-deterministic-review","private-idle-expanded-review-v3.json","36d2cc93526ccc4e6b1f9d791535b23d458fba59c10b3d95ebf64977663e01fd")
    require(a==j["externalReview"] and b==j["expandedReview"] and all(x["formalDdAdmissible"] is False for x in (p,e,old)),"evidence binding")
    om=read(r,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}
    for page in om["pages"]:
        for o in read(r,page["file"],page["sha256"]):
            k=key(o);require(k not in orders,"duplicate order");orders[k]=o
    m=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades={};byorder=defaultdict(list);bysymbol=defaultdict(list);funding={};income=[]
    for page in m["responses"]:
        for t in read(root,page["path"],page["sha256"]):
            if page["kind"]=="userTrades":
                k=(t["symbol"],ident(t["id"]));require(k not in trades,"duplicate trade")
                trades[k]=t;byorder[key(t)].append(k);bysymbol[k[0]].append(t)
            else:
                income.append(t)
                if t["incomeType"]=="FUNDING_FEE":
                    i=ident(t["tranId"]);require(i not in funding,"duplicate funding");funding[i]=t
    require(len(trades)==193 and len(funding)==145 and len(income)==560,"source totals")
    prior={key(x):x["candidateOwner"] for x in old["owners"]}
    owners={key(x):x["candidateOwner"] for x in e["owners"]}
    require(len(prior)==146 and len(owners)==149 and all(owners.get(k)==v for k,v in prior.items()),"owner extension")
    added=set(owners)-set(prior);accepted={(x["symbol"],ident(x["tradeId"])):x["candidateOwner"] for x in p["accepted"]}
    require(len(added)==3 and len(accepted)==3 and set(accepted)=={k for o in added for k in byorder[o]},"full order coverage")
    checked=set()
    for x in p["source"]["matches"]:
        k=(x["symbol"],ident(x["tradeId"]));require(k in accepted and k in trades,"unknown exit")
        t=trades[k];ok=key(t);o=orders[ok];ev=x["event"];leg=x["leg"]
        require(ok in added and ident(x["orderId"])==ok[1] and owners[ok]==accepted[k],"order identity")
        require(ev["type"]=="EXIT_FILL" and ev["eventId"] in {f"{prefix}:{k[0]}:{k[1]}" for prefix in ("manual-settlement-venue","venue-exit")},"event ID")
        require(leg["symbol"]==k[0] and leg["effectiveSide"] in ("LONG","SHORT") and t["side"]==("SELL" if leg["effectiveSide"]=="LONG" else "BUY"),"leg direction")
        require(o["side"]==t["side"] and t["positionSide"]==o["positionSide"]=="BOTH" and o["reduceOnly"] is True,"exit side")
        require(qty(ev["qty"])==qty(t["qty"]) and qty(ev["price"])==qty(t["price"]) and qty(ev["feeUsd"])==qty(t["commission"]) and t["commissionAsset"]=="USDT","fill amount")
        require(ev["actualFillTs"]==t["time"] and leg["entryTs"]<=t["time"],"fill timestamp")
        require(len(x["entryIntents"])==len(x["exitRequests"])==1,"linked record count")
        ent=x["entryIntents"][0];req=x["exitRequests"][0];ek=(k[0],ident(ent["venueOrderId"]))
        require(ek in prior and ek in orders and prior[ek]==accepted[k] and ent["action"]=="ENTRY" and ent["stage"]=="TERMINAL" and ent["clientOrderId"]==orders[ek]["clientOrderId"],"linked entry")
        require(req["type"]=="EXIT_REQUEST" and req["id"]==ev["id"] and qty(req["qty"])>=qty(t["qty"]),"exit request")
        checked.add(k)
    require(len(p["source"]["matches"])==6 and checked==set(accepted),"exit evidence coverage")
    intervals=defaultdict(list);used=set()
    for iv in e["intervals"]:
        s=iv["symbol"];lo=iv["start"];hi=iv["end"]
        ts=sorted((t for t in bysymbol[s] if lo<=t["time"]<=hi),key=lambda t:(t["time"],int(ident(t["id"]))))
        require(lo<hi and ts and ts[0]["time"]==lo and ts[-1]["time"]==hi and [ident(t["id"]) for t in ts]==[ident(i) for i in iv["tradeIds"]],"interval coverage")
        bal=0
        for n,t in enumerate(ts):
            k=(s,ident(t["id"]));ok=key(t);o=orders[ok]
            require(k not in used and owners.get(ok)==iv["owner"] and t["side"]==o["side"] and t["side"] in ("BUY","SELL") and t["positionSide"]==o["positionSide"]=="BOTH","interval identity")
            used.add(k);c=qty(t["qty"])*(1 if t["side"]=="BUY" else -1);require(c!=0,"zero fill")
            if bal==0:require(n==0 and o["reduceOnly"] is False,"opening")
            elif bal*c<0:require(o["reduceOnly"] is True and abs(c)<=abs(bal),"reduction")
            else:require(o["reduceOnly"] is False,"addition")
            bal+=c;require(bal!=0 or n==len(ts)-1,"premature flat")
        require(bal==0,"not closed");intervals[s].append(iv)
    require(sum(map(len,intervals.values()))==69,"interval count")
    for rows in intervals.values():
        rows.sort(key=lambda x:x["start"]);require(all(a["end"]<b["start"] for a,b in zip(rows,rows[1:])),"overlap")
    expected={}
    for i,x in funding.items():
        at=x["time"];rows=intervals[x["symbol"]];ms=[v for v in rows if v["start"]<at<v["end"]]
        if len(ms)==1 and not any(at in (v["start"],v["end"]) for v in rows):expected[i]=ms[0]
    actual={}
    for x in e["fundingCandidates"]:
        i=ident(x["transactionId"]);require(i not in actual and i in expected and x["interval"]==expected[i] and x["candidateOwner"]==expected[i]["owner"],"funding join");actual[i]=x["interval"]
    require(actual==expected and len(actual)==113,"funding count")
    count=sum(len(byorder[k]) for k in owners);require(count==176,"fill count")
    return {"externalRecordsVerified":6,"newFills":3,"candidateFills":count,"unresolvedFills":193-count,"intervalsValidated":69,"fundingCandidates":113,"fundingUnmatched":32,"sourceJournalsIndependentlyRead":False,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
