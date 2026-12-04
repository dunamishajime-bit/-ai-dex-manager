"""Independent FET/PENGU STOP and IDLE candidate review, local private exports only."""
import argparse
from collections import Counter,defaultdict
from pathlib import Path
import hashlib,json,runpy,subprocess
h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
BASE="docs/research/h48-gpt01-official-mtm-20261202/"
def pinned(pin,name):
    return parse(subprocess.check_output(["git","show",pin+":"+BASE+name]))
def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()
def idle_id(action,symbol,ts):
    return ("idle-"+action.lower()+"-"+sha(f"IDLE_PRIORITY_SHORT|{action}|{symbol.upper()}|{ts}")[:22])[:36]
def recovery_id(symbol,ts):
    return ("recv8-"+sha(f"PENGU_RECOVERY_V8|{symbol.upper()}|{ts}|full-hard"))[:36]
def key(x):
    return (x["symbol"],ident(x["orderId"]))
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private source in repo")
    s=pinned("a16aa536fd935df43af610be023a5e07ba9a8420","aster-remaining-runner-review.json")
    j=pinned("d0bb4a576d7e798a36edc684102aec9380b2082b","aster-idle-deterministic-review.json")
    require(all(x["formalDdAdmissible"] is False and x["ownerCertified"] is False for x in (s,j)),"unexpected authority")
    r=root/"aster-orders-recapture-20261204";sr=r/"remaining-runner-review";ir=r/"idle-deterministic-review"
    sa=read(sr,"aggregate-stop-expanded-review-v2.json",s["expandedStopReviewSha256"])
    sp=read(sr,"private-stop-expanded-review-v2.json",sa["privateEvidenceSha256"])
    ia=read(ir,"aggregate-idle-expanded-review-v3.json",j["expandedReviewSha256"])
    ip=read(ir,"private-idle-expanded-review-v3.json",ia["privateEvidenceSha256"])
    i0=read(ir,"aggregate-idle-review.json",j["initialReviewSha256"])
    rawi=read(ir,"private-idle-review.json",i0["privateEvidenceSha256"])
    rawstop=read(sr,"private-stop-state-review.json","749f8319127dbfa452cb4ed2d1dea10ae1877adaea8dfa86af7bfa7f021f3afb")
    prior=read(r/"v4-intent-review","private-expanded-funding-review-v2.json","7706d1249ea9ec63d74b9639a757c1f3b9a1de8c87af85ea893aa806fa799879")
    require(sa==s["expandedStopReview"] and ia==j["expandedReview"] and all(x["formalDdAdmissible"] is False for x in (sp,ip,rawi,rawstop,prior)),"evidence binding")
    om=read(r,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}; clients=defaultdict(list)
    for page in om["pages"]:
        for o in read(r,page["file"],page["sha256"]):
            k=key(o);ck=(o["symbol"],o["clientOrderId"])
            require(k not in orders,"order conflict")
            orders[k]=o;clients[ck].append(k)
    m=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades=defaultdict(list);byorder=defaultdict(list);ids=set();funding={};income=[]
    for page in m["responses"]:
        for t in read(root,page["path"],page["sha256"]):
            if page["kind"]=="userTrades":
                k=(t["symbol"],ident(t["id"]))
                require(k not in ids,"duplicate trade");ids.add(k);trades[k[0]].append(t);byorder[key(t)].append(t)
            else:
                income.append(t)
                if t["incomeType"]=="FUNDING_FEE":
                    k=ident(t["tranId"]);require(k not in funding,"duplicate funding");funding[k]=t
    require(len(ids)==193 and len(funding)==145 and len(income)==560,"source count")
    def ownermap(p):
        d={key(x):x["candidateOwner"] for x in p["owners"]}
        require(len(d)==len(p["owners"]) and set(d)<=set(byorder),"owner map")
        return d
    def extension(old,new,p,expected):
        added=set(new)-set(old)
        require(all(new.get(k)==v for k,v in old.items()) and added=={key(x) for x in p["accepted"]} and sum(len(byorder[k]) for k in added)==expected,"candidate extension")
        return added
    old=ownermap(prior);stop=ownermap(sp);final=ownermap(ip)
    stopkeys=extension(old,stop,sp,4);idlekeys=extension(stop,final,ip,5)
    require(len(stopkeys)==len(idlekeys)==2,"added orders")
    matches=Counter()
    for x in rawstop["source"]["matches"]:
        found=[k for k in stopkeys if orders[k]["clientOrderId"]==x["cid"]]
        require(len(found)==1,"stop identity");k=found[0];o=orders[k]
        require(o["type"]=="MARKET" and o["origType"]=="STOP_MARKET" and o["status"]=="FILLED" and o["side"]=="SELL" and o["reduceOnly"] is True,"activated stop contract")
        require(sum(qty(t["qty"]) for t in byorder[k])==qty(o["executedQty"]),"stop fill sum")
        if x["kind"]=="FET_COMPLETED_KEY":
            require(x["hasPending"] is False and x["hasPosition"] is False and x["lastExitTs"]==o["updateTime"],"FET state/exit timestamp")
        else:
            require(x["kind"]=="PENGU_FULL_HARD_STOP" and x["cid"]==recovery_id(k[0],x["entryTs"]) and qty(x["originalQuantity"])==qty(o["executedQty"]),"PENGU full-hard identity/quantity")
        matches[x["kind"]]+=1
    require(matches=={"FET_COMPLETED_KEY":72,"PENGU_FULL_HARD_STOP":1},"stop records")
    seen=set();inversions=0
    for x in rawi["source"]["matches"]:
        k=key(x);rec=x["record"];o=orders[k];ts=rec["signalTs"]
        require(k in idlekeys and x["action"]=="ENTRY" and ts==x["signalTs"] and x["clientOrderId"]==o["clientOrderId"]==idle_id("ENTRY",k[0],ts),"IDLE entry ID")
        require(rec["symbol"]==k[0] and rec["side"]=="SHORT" and o["side"]=="SELL" and o["reduceOnly"] is False,"IDLE side")
        fills=byorder[k];require(sum(qty(t["qty"]) for t in fills)==qty(rec["quantity"])==qty(o["executedQty"]),"IDLE quantity")
        require(ts<=min(t["time"] for t in fills) and max(t["time"] for t in fills)<=rec["exitTs"],"IDLE fill chronology")
        for role,field in (("STOP","stopClientOrderId"),("TP","takeProfitClientOrderId")):
            cid=rec[field];require(cid==idle_id(role,k[0],ts) and (k[0],cid) in clients,"IDLE protection ID")
            require(len(clients[(k[0],cid)])==1,"ambiguous protection ID")
            guard=orders[clients[(k[0],cid)][0]]
            require(guard["side"]=="BUY" and guard["reduceOnly"] is True,"IDLE protection side")
        inversions+=int(o["time"]>o["updateTime"]);seen.add(k)
    require(len(rawi["source"]["matches"])==32 and seen==idlekeys and inversions==32,"IDLE record/inversion coverage")
    def check_intervals(p,owners,expected_count,expected_funding):
        intervals=defaultdict(list);used=set()
        for iv in p["intervals"]:
            s=iv["symbol"];lo=iv["start"];hi=iv["end"]
            require(lo<hi,"interval bounds")
            ts=sorted((t for t in trades[s] if lo<=t["time"]<=hi),key=lambda t:(t["time"],int(ident(t["id"]))))
            require(ts and ts[0]["time"]==lo and ts[-1]["time"]==hi and [ident(t["id"]) for t in ts]==[ident(i) for i in iv["tradeIds"]],"interval fill coverage")
            bal=0
            for n,t in enumerate(ts):
                k=(s,ident(t["id"]));ok=key(t);o=orders[ok]
                require(k not in used and owners.get(ok)==iv["owner"] and t["positionSide"]==o["positionSide"]=="BOTH" and t["side"]==o["side"] and t["side"] in ("BUY","SELL"),"interval owner/side")
                used.add(k);c=qty(t["qty"])*(1 if t["side"]=="BUY" else -1)
                require(c!=0,"zero fill")
                if bal==0:require(n==0 and o["reduceOnly"] is False,"opening")
                elif bal*c<0:require(o["reduceOnly"] is True and abs(c)<=abs(bal),"reduction")
                else:require(o["reduceOnly"] is False,"addition")
                bal+=c;require(bal!=0 or n==len(ts)-1,"premature flat")
            require(bal==0,"not closed");intervals[s].append(iv)
        require(sum(map(len,intervals.values()))==expected_count,"interval count")
        for rows in intervals.values():
            rows.sort(key=lambda x:x["start"]);require(all(a["end"]<b["start"] for a,b in zip(rows,rows[1:])),"interval overlap")
        expected={}
        for i,x in funding.items():
            at=x["time"];rows=intervals[x["symbol"]]
            ms=[v for v in rows if v["start"]<at<v["end"]]
            if len(ms)==1 and not any(at in (v["start"],v["end"]) for v in rows):expected[i]=ms[0]
        actual={}
        for x in p["fundingCandidates"]:
            i=ident(x["transactionId"]);require(i not in actual and i in expected and x["interval"]==expected[i] and x["candidateOwner"]==expected[i]["owner"],"funding join");actual[i]=x["interval"]
        require(actual==expected and len(actual)==expected_funding,"funding coverage")
    check_intervals(sp,stop,64,80);check_intervals(ip,final,66,86)
    count=sum(len(byorder[k]) for k in final)
    require(len(final)==146 and count==173,"final candidate count")
    return {"stopRecordsVerified":73,"stopAdditionalFills":4,"idleRecordsVerified":32,"idleAdditionalFills":5,"timestampInversionsPreserved":32,"candidateFills":count,"unresolvedFills":193-count,"intervalsValidated":66,"fundingCandidates":86,"fundingUnmatched":59,"sourceStateFilesIndependentlyRead":False,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
