"""Audit conditional adjacent-close candidates and funding intervals; no owner certification."""
import argparse
from collections import defaultdict,Counter
from decimal import Decimal
from pathlib import Path
import json,runpy,subprocess
h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
PIN="1515abd02fa015a36ad5142c57b6b3271f786afb"
def key(x):return x["symbol"],ident(x["orderId"])
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private source inside repo")
    j=parse(subprocess.check_output(["git","show",PIN+":docs/research/h48-gpt01-official-mtm-20261202/aster-adjacent-close-mixed-review.json"]))
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"authority")
    r=root/"aster-orders-recapture-20261204";v=r/"grouped-close-review"
    a=read(v,"aggregate-adjacent-close-review.json",j["adjacentReviewSha256"])
    p=read(v,"private-adjacent-close-review.json",a["privateEvidenceSha256"])
    b=read(v,"aggregate-expanded-review.json",j["expandedReviewSha256"])
    e=read(v,"private-expanded-review.json",b["privateEvidenceSha256"])
    g=read(v,"aggregate-grouped-review.json",j["groupedReviewSha256"])
    gp=read(v,"private-grouped-review.json",g["privateEvidenceSha256"])
    old=read(r/"external-exit-review","private-expanded-review.json","69609dafb1d412bb5e52cf839e295a8dcfaaeb37290134b78a98120c24ffd9b4")
    require(a==j["adjacentReview"] and b==j["expandedReview"] and g==j["groupedReview"] and not gp["groups"] and gp["owners"]==e["owners"] and all(x["formalDdAdmissible"] is False for x in (p,e,gp,old)),"evidence binding")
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
                k=(t["symbol"],ident(t["id"]));require(k not in trades,"duplicate trade");trades[k]=t;byorder[key(t)].append(t);bysymbol[k[0]].append(t)
            else:
                income.append(t)
                if t["incomeType"]=="FUNDING_FEE":
                    i=ident(t["tranId"]);require(i not in funding,"duplicate funding");funding[i]=t
    require(len(trades)==193 and len(income)==560 and len(funding)==145,"source totals")
    prior={key(x):x["candidateOwner"] for x in old["owners"]}
    owners={key(x):x["candidateOwner"] for x in e["owners"]}
    require(len(prior)==149 and len(owners)==155 and all(owners.get(k)==o for k,o in prior.items()),"owner extension")
    added=set(owners)-set(prior);seen=set()
    def ordered(ts):return sorted(ts,key=lambda t:(t["time"],int(ident(t["id"]))))
    def signed_pnl(ts):return sum(Decimal(str(t["realizedPnl"])) for t in ts)
    def quantity(ts):return sum(qty(t["qty"]) for t in ts)
    for x in p["groups"]:
        k=key(x);ek=(k[0],ident(x["entryOrderId"]));require(k in added and k not in seen and ek in prior and prior[ek]==owners[k]==x["candidateOwner"],"owner candidate");seen.add(k)
        ent=ordered(byorder[ek]);ext=ordered(byorder[k]);require(ent and ext,"empty order")
        require([ident(t["id"]) for t in ent]==[ident(i) for i in x["entryTradeIds"]] and [ident(t["id"]) for t in ext]==[ident(i) for i in x["exitTradeIds"]],"complete order fills")
        require(orders[ek]["reduceOnly"] is False and orders[k]["reduceOnly"] is True and orders[ek]["side"]!=orders[k]["side"],"reduce/side")
        require(all(t["positionSide"]=="BOTH" and t["side"]==orders[key(t)]["side"] for t in ent+ext),"position side")
        seq=ordered(bysymbol[k[0]]);block=[t for t in seq if ent[0]["time"]<=t["time"]<=ext[-1]["time"]]
        require(block==ent+ext and quantity(ent)==quantity(ext) and x["quantityExact"] is True,"adjacent quantity")
        require(signed_pnl(ent)==0,"entry realized pnl")
        expected=(sum(qty(t["qty"])*qty(t["price"]) for t in ext)-sum(qty(t["qty"])*qty(t["price"]) for t in ent))*(1 if orders[ek]["side"]=="BUY" else -1)
        require(expected==signed_pnl(ext)==Decimal(str(x["expectedPnl"]))==Decimal(str(x["officialPnl"])) and x["pnlExact"] is True,"exact pnl")
    require(seen==added and len(seen)==6 and sum(len(byorder[k]) for k in seen)==7,"new fill coverage")
    mixed=e["mixedReversalCandidates"];require(len(mixed)==1 and b["mixedFeeAllocationVerified"] is False,"mixed scope")
    z=mixed[0];t=trades[(z["symbol"],ident(z["tradeId"]))]
    require(key(t) not in owners and z["openingOwnerVerified"] is False and z["feeAllocationVerified"] is False and qty(z["closingQuantity"])>0 and qty(z["newOpeningQuantity"])>0 and qty(z["closingQuantity"])+qty(z["newOpeningQuantity"])==qty(t["qty"]),"mixed exclusion/quantity")
    intervals=defaultdict(list);used=set()
    for iv in e["intervals"]:
        s=iv["symbol"];lo=iv["start"];hi=iv["end"]
        ts=ordered(t for t in bysymbol[s] if lo<=t["time"]<=hi)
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
    require(sum(map(len,intervals.values()))==75,"interval count")
    for rows in intervals.values():
        rows.sort(key=lambda x:x["start"]);require(all(a["end"]<b["start"] for a,b in zip(rows,rows[1:])),"overlap")
    expected={}
    for i,x in funding.items():
        at=x["time"];rows=intervals[x["symbol"]];ms=[v for v in rows if v["start"]<at<v["end"]]
        if len(ms)==1 and not any(at in (v["start"],v["end"]) for v in rows):expected[i]=ms[0]
    actual={}
    for x in e["fundingCandidates"]:
        i=ident(x["transactionId"]);require(i not in actual and i in expected and x["interval"]==expected[i] and x["candidateOwner"]==expected[i]["owner"],"funding join");actual[i]=x["interval"]
    require(actual==expected and len(actual)==139,"funding count")
    count=sum(len(byorder[k]) for k in owners);require(count==183,"fill count")
    return {"conditionalAdjacentOrders":6,"newFills":7,"candidateFills":count,"unresolvedFills":193-count,"intervalsValidated":75,"fundingCandidates":139,"fundingUnmatched":6,"mixedReversalExcluded":1,"mixedFeeAllocationVerified":False,"openingFlatnessVerified":False,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
