"""Independent available-income boundary verification, not account inception proof."""
import argparse,json,hashlib,runpy
from collections import Counter,defaultdict
from fractions import Fraction as F
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational=(H[k] for k in ("req","git","read","rational"))
PIN="ec8f60e7525182d09fe236cbab2bd410b033a4ec"
def audit(root):
    root=root.resolve()
    req(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private source inside repo")
    j=git("aster-earliest-boundary-review.json",PIN)
    req(j["formalDdAdmissible"] is j["ownerCertified"] is j["orderAuthority"] is False,"authority")
    d=root/"earliest-boundary-review-20261205"
    a=read(d,"aggregate-income-boundary-review.json",j["incomeAggregateSha256"])
    req(a==j["incomeBoundary"] and a["earliestHistoricalZeroStateVerified"] is False,"boundary binding")
    m=read(d,"income-boundary-manifest.json",a["manifestSha256"])
    req(m["expectedQueries"]==len(m["pages"])==4 and m["exit"]==m["invalidFrames"]==0 and m["formalDdAdmissible"] is False,"manifest")
    first=1780675771000;end=a["fixedEndTime"]
    expected=[("income-before-earliest",first-1,1,0,0,False),("income-first-at-boundary",first,1,1,1,False),("income-full-page1",end,1,1142,1000,True),("income-full-page2",end,2,1142,142,False)]
    results={}
    for p,ex in zip(m["pages"],expected):
        kind,cut,page,total,n,more=ex
        req(p["kind"]==kind and p["endpoint"]=="/fapi/v3/incomePage" and p["params"]=={"endTime":cut,"page":page,"limit":1000} and p["status"]==200,"query identity")
        req((d/p["file"]).stat().st_size==p["bytes"],"response bytes")
        x=read(d,p["file"],p["sha256"])
        req(x["total"]==total and x["page"]==page and x["limit"]==1000 and x["hasMore"] is more and len(x["rows"])==p["rows"]==n,"page contract")
        req(all(type(t["time"]) is int and first<=t["time"]<=cut for t in x["rows"]),"row boundary")
        results[kind]=x["rows"]
    allrows=results["income-full-page1"]+results["income-full-page2"]
    req(allrows[:1]==results["income-first-at-boundary"] and allrows[0]["time"]==first and allrows[0]["incomeType"]=="DEPOSIT" and rational(allrows[0]["income"])>0,"earliest deposit")
    req(all(x["time"]<=y["time"] for x,y in zip(allrows,allrows[1:])),"ascending income")
    def rowmap(rows):
        ids={}
        for x in rows:
            req(set(x)=={"asset","income","incomeType","info","symbol","time","tradeId","tranId"},"eight fields")
            k=x["incomeType"],str(x["tranId"]);req(k not in ids,"duplicate income ID");ids[k]=x
        return ids
    now=rowmap(allrows)
    prior=root/"official-window-coverage-review-20261205"
    pre=read(prior,"income-before.json","d63f6413b5995371c700b3e25ea559e3f972a675fbd7807f04a225c751de5044")["rows"]
    target=read(prior,"income-window.json","b281d328027115e337c008a4bb1dc450e89f198a1f396eb71750ffd3a53c4f7d")["rows"]
    req(len(pre)==582 and len(target)==560 and rowmap(pre+target)==now and len(now)==1142,"previous exact rows")
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    captured=[]
    for pg in raw["responses"]:
        if pg["kind"]=="income":captured.extend(read(root,pg["path"],pg["sha256"]))
    req(rowmap(captured)==rowmap(target),"target official raw linkage")
    anchor=read(root,"anchor-bridge-review-20261204/private-conditional-backward-review.json","540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0")
    req(anchor["formalDdAdmissible"] is False and anchor["notOfficialOpeningState"] is True,"conditional anchor")
    prior_net=sum((rational(x["income"]) for x in pre if x["asset"]=="USDT"),F(0))
    req(prior_net==rational(anchor["conditionalOpeningUSDT"]),"conditional opening cash equality")
    # Equality is conditional on retained history and a zero initial state, not proof of either.
    v=d/"pre-earliest-orders";o=read(v,"manifest.json",j["precedingOrderReview"]["manifestSha256"])
    req(o["formalDdAdmissible"] is False and o["expectedQueries"]==len(o["pages"])==8 and o["exit"]==o["invalidFrames"]==0,"order manifest")
    step=7*86400000;start=first-8*step
    req(o["start"]==start and o["endExclusive"]==first,"preceding boundary")
    for i,p in enumerate(o["pages"]):
        lo=start+i*step;hi=lo+step-1
        req(p["endpoint"]=="/fapi/v3/allOrders" and p["params"]=={"startTime":lo,"endTime":hi,"limit":1000} and p["status"]==200 and p["rows"]==0,"preceding order window")
        req((v/p["file"]).stat().st_size==p["bytes"] and read(v,p["file"],p["sha256"])==[],"empty orders response")
    return {"retainedIncomeRows":len(now),"priorIncomeRows":len(pre),"targetIncomeRows":len(target),"exactEightFieldMatches":len(now),"preEarliestIncomeRows":0,"firstDepositRows":1,"precedingOrderDays":56,"precedingOrderRows":0,"responseHashesVerified":12,"conditionalOpeningCashMatches":True,"earliestHistoricalZeroStateVerified":False,"formalOwnerVerified":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True);print(json.dumps(audit(a.parse_args().root),sort_keys=True))
