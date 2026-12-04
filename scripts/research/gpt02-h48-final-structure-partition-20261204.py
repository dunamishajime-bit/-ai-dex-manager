"""Independent complete trade-structure partition; never certifies owner or DD."""
import argparse
from collections import defaultdict,Counter
from decimal import Decimal
from pathlib import Path
import json,runpy,subprocess
h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
PIN="084855ea5aa9a9b6d692ff1ed7c13bbe63aac7c8"
def key(x):return x["symbol"],ident(x["orderId"])
def tid(x):return x["symbol"],ident(x["id"])
def ordered(ts):return sorted(ts,key=lambda t:(t["time"],int(ident(t["id"]))))
def pnl(entry,exit,q):return (qty(exit["price"])-qty(entry["price"]))*q*(1 if entry["side"]=="BUY" else -1)
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private source in repo")
    j=parse(subprocess.check_output(["git","show",PIN+":docs/research/h48-gpt01-official-mtm-20261202/aster-reverse-entry-manual-review.json"]))
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"authority")
    r=root/"aster-orders-recapture-20261204";v=r/"reverse-entry-manual-review"
    a=read(v,"aggregate-review.json",j["reviewSha256"])
    p=read(v,"private-review.json",a["privateEvidenceSha256"])
    old=read(r/"grouped-close-review","private-expanded-review.json","11c51857d2b5c0bf1b4da1ec38231da07f35db5425601077ca0ef98c47ee84c4")
    require(a==j["review"] and p["formalDdAdmissible"] is False and old["formalDdAdmissible"] is False,"evidence binding")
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
                k=tid(t);require(k not in trades,"duplicate trade");trades[k]=t;byorder[key(t)].append(t);bysymbol[k[0]].append(t)
            else:
                income.append(t)
                if t["incomeType"]=="FUNDING_FEE":
                    i=ident(t["tranId"]);require(i not in funding,"duplicate funding");funding[i]=t
    require(len(trades)==193 and len(income)==560 and len(funding)==145,"source counts")
    prior={key(x):x["candidateOwner"] for x in old["owners"]}
    owners={key(x):x["candidateOwner"] for x in p["owners"]}
    require(len(prior)==155 and len(owners)==157 and all(owners.get(k)==o for k,o in prior.items()),"owner extension")
    added=set(owners)-set(prior);seen=set();unassigned=set()
    def pair(x):
        s=x["symbol"];ek=(s,ident(x["entryOrderId"]));ok=(s,ident(x["exitOrderId"]))
        es=byorder[ek];xs=byorder[ok]
        require(len(es)==len(xs)==1,"single fill pair");en=es[0];ex=xs[0]
        require([ident(en["id"])]==[ident(i) for i in x["entryTradeIds"]] and [ident(ex["id"])]==[ident(i) for i in x["exitTradeIds"]],"pair IDs")
        require(en["time"]==x["start"]<x["end"]==ex["time"] and ordered(t for t in bysymbol[s] if en["time"]<=t["time"]<=ex["time"])==[en,ex],"pair adjacency")
        require(en["side"]!=ex["side"] and all(t["positionSide"]=="BOTH" and t["side"]==orders[key(t)]["side"] for t in (en,ex)),"pair direction")
        require(orders[ek]["reduceOnly"] is False and orders[ok]["reduceOnly"] is True,"pair reduction")
        require(qty(en["qty"])==qty(ex["qty"]) and x["quantityExact"] is True and Decimal(str(en["realizedPnl"]))==0 and pnl(en,ex,qty(en["qty"]))==Decimal(str(ex["realizedPnl"])) and x["pnlExact"] is True,"pair quantity/PnL")
        return ek,ok,en,ex
    for x in p["reverseEntries"]:
        ek,ok,en,ex=pair(x)
        require(ek in added and ek not in seen and ok in prior and owners[ek]==prior[ok]==x["candidateOwner"],"reverse owner")
        require(orders[ok]["origType"]=="STOP_MARKET","known stop type");seen.add(ek)
    require(seen==added and len(seen)==2,"reverse coverage")
    for x in p["unassignedRoundTrips"]:
        ek,ok,en,ex=pair(x)
        require(ek not in owners and ok not in owners and tid(en) not in unassigned and tid(ex) not in unassigned,"round trip escalation");unassigned.update((tid(en),tid(ex)))
    require(len(unassigned)==6 and len(p["unassignedRoundTrips"])==3,"round trip coverage")
    require(len(p["mixedReversalCloses"])==len(old["mixedReversalCandidates"])==1,"mixed count")
    x=p["mixedReversalCloses"][0];z=old["mixedReversalCandidates"][0];s=x["symbol"]
    require(s==z["symbol"] and ident(x["mixedTradeId"])==ident(z["tradeId"]),"mixed identity")
    mt=trades[(s,ident(x["mixedTradeId"]))];cl=trades[(s,ident(x["closeTradeId"]))];seq=ordered(bysymbol[s]);i=seq.index(mt)
    require(i>0 and i+1<len(seq) and seq[i+1]==cl,"mixed adjacency");en=seq[i-1]
    require(key(en) in owners and owners[key(en)]==z["candidateClosingOwner"] and key(mt) not in owners and key(cl) not in owners,"mixed attribution")
    require(ident(cl["orderId"])==ident(x["closeOrderId"]) and en["side"]!=mt["side"] and mt["side"]!=cl["side"],"mixed direction")
    require(qty(en["qty"])==qty(z["closingQuantity"]) and qty(cl["qty"])==qty(z["newOpeningQuantity"]) and qty(en["qty"])+qty(cl["qty"])==qty(mt["qty"]),"mixed quantity")
    require(Decimal(str(en["realizedPnl"]))==0 and pnl(en,mt,qty(en["qty"]))==Decimal(str(mt["realizedPnl"])) and pnl(mt,cl,qty(cl["qty"]))==Decimal(str(cl["realizedPnl"])),"mixed PnL")
    require(x["feeAllocationVerified"] is False and x["manualOriginVerified"] is False and z["openingOwnerVerified"] is False,"mixed authority")
    mixed={tid(mt),tid(cl)};candidate={tid(t) for k in owners for t in byorder[k]}
    require(len(candidate)==185 and not(candidate&unassigned or candidate&mixed or unassigned&mixed) and candidate|unassigned|mixed==set(trades),"complete disjoint trade partition")
    intervals=defaultdict(list);used=set()
    for iv in p["intervals"]:
        s=iv["symbol"];lo=iv["start"];hi=iv["end"];ts=ordered(t for t in bysymbol[s] if lo<=t["time"]<=hi)
        require(lo<hi and ts and ts[0]["time"]==lo and ts[-1]["time"]==hi and [ident(t["id"]) for t in ts]==[ident(i) for i in iv["tradeIds"]],"interval coverage")
        bal=0
        for n,t in enumerate(ts):
            k=tid(t);ok=key(t);o=orders[ok]
            require(k not in used and owners.get(ok)==iv["owner"] and t["side"]==o["side"] and t["side"] in ("BUY","SELL") and t["positionSide"]==o["positionSide"]=="BOTH","interval identity")
            used.add(k);c=qty(t["qty"])*(1 if t["side"]=="BUY" else -1);require(c!=0,"zero fill")
            if bal==0:require(n==0 and o["reduceOnly"] is False,"opening")
            elif bal*c<0:require(o["reduceOnly"] is True and abs(c)<=abs(bal),"reduction")
            else:require(o["reduceOnly"] is False,"addition")
            bal+=c;require(bal!=0 or n==len(ts)-1,"premature flat")
        require(bal==0,"not closed");intervals[s].append(("candidate",iv))
    require(sum(map(len,intervals.values()))==77,"candidate intervals")
    for iv in p["unassignedRoundTrips"]:intervals[iv["symbol"]].append(("unknown",iv))
    for rows in intervals.values():
        rows.sort(key=lambda x:x[1]["start"]);require(all(a[1]["end"]<b[1]["start"] for a,b in zip(rows,rows[1:])),"overlap")
    expected={}
    for i,t in funding.items():
        at=t["time"];rows=intervals[t["symbol"]];ms=[(typ,v) for typ,v in rows if v["start"]<at<v["end"]]
        if len(ms)==1 and not any(at in (v["start"],v["end"]) for typ,v in rows):expected[i]=ms[0]
    actual={}
    for typ,rs in (("candidate",p["fundingCandidates"]),("unknown",p["unassignedFunding"])):
        for x in rs:
            i=ident(x["transactionId"]);require(i not in actual and i in expected and (typ,x["interval"])==expected[i],"funding identity")
            if typ=="candidate":require(x["candidateOwner"]==x["interval"]["owner"],"funding owner")
            actual[i]=(typ,x["interval"])
    require(actual==expected and set(actual)==set(funding) and Counter(t for t,v in actual.values())=={"candidate":141,"unknown":4},"complete funding partition")
    return {"tradeStructures":193,"candidateFills":185,"unassignedRoundTripFills":6,"mixedAndResidualFills":2,"mixedPnlRecomputed":True,"unclassifiedStructures":0,"fundingCandidate":141,"fundingUnassigned":4,"fundingUnclassified":0,"candidateIntervals":77,"openingFlatnessVerified":False,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
