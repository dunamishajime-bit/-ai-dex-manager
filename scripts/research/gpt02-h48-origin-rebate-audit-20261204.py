"""Read-only GPT02 audit: missing rebate identifiers and unresolved origin coverage.
Never infer position owner from client ID, or assign rebates by time or amount.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import runpy
import subprocess
h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident=(h[k] for k in ("require","read","parse","ident"))
PIN="2ccf28aa4aebcf104453f75418d1bf4ce0185e1f"
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private input inside repo")
    j=parse(subprocess.check_output(["git","show",PIN+":docs/research/h48-gpt01-official-mtm-20261202/aster-snapshot-origin-rebate-review.json"]))
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"unexpected approval")
    r=root/"aster-orders-recapture-20261204"; q=j["originRebateReview"]; s=j["snapshotReview"]
    a=read(r,"origin-rebate-review/aggregate-origin-rebate-review.json",j["originRebateReviewSha256"])
    p=read(r,"origin-rebate-review/private-origin-review.json",q["privateEvidenceSha256"])
    require(a==q and p["formalDdAdmissible"] is False,"origin evidence binding")
    sa=read(r,"snapshot-archive-review/aggregate-snapshot-review.json",j["snapshotReviewSha256"])
    sp=read(r,"snapshot-archive-review/private-snapshot-candidates.json",s["privateEvidenceSha256"])
    require(sa==s and sp["stats"]==s["scannedRoots"] and not sp["matches"] and not sp["near"],"snapshot receipt binding")
    require(sum(x["files"] for x in sp["stats"])==822,"snapshot receipt count")
    l=read(r,"historical-lineage-review/private-lineage-candidates.json","c756f510c52febf484d6dcc048c0908a3b7754810b994021db41d944dd1cb7a9")
    candidates={(x["symbol"],ident(x["orderId"])) for x in l["rows"]}
    require(len(candidates)==115,"candidate count")
    om=read(r,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}
    for f in om["pages"]:
        for o in read(r,f["file"],f["sha256"]):
            k=(o["symbol"],ident(o["orderId"]))
            require(k not in orders,"duplicate order");orders[k]=o
    m=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades={};income_ids=set();counts=Counter();empty=Counter();funding_symbol=0
    for f in m["responses"]:
        for t in read(root,f["path"],f["sha256"]):
            if f["kind"]=="userTrades":
                k=(t["symbol"],ident(t["id"]));o=(t["symbol"],ident(t["orderId"]))
                require(k not in trades and o in orders,"trade identity");trades[k]=o
                continue
            require(f["kind"]=="income","unexpected response")
            typ=t["incomeType"];key=(typ,ident(t["tranId"]))
            require(key not in income_ids,"duplicate Income");income_ids.add(key);counts[typ]+=1
            if typ in ("FUNDING_FEE","APOLLOX_DEX_REBATE_RECOMMENDED"):
                require("tradeId" in t and t["tradeId"]=="","unexpected direct trade ID")
                empty[typ]+=1
                if typ=="APOLLOX_DEX_REBATE_RECOMMENDED":
                    require("symbol" in t and t["symbol"]=="","unexpected rebate symbol")
                else:
                    require(isinstance(t["symbol"],str) and bool(t["symbol"]),"funding symbol")
                    funding_symbol+=1
    require(len(trades)==193 and len(income_ids)==560 and empty=={"FUNDING_FEE":145,"APOLLOX_DEX_REBATE_RECOMMENDED":132},"source counts")
    unresolved={k:o for k,o in trades.items() if o not in candidates}
    require(len(unresolved)==59 and len(set(unresolved.values()))==50,"unresolved set")
    seen=set();labels=Counter();order_labels={}
    for x in p["origins"]:
        k=(x["symbol"],ident(x["tradeId"]));o=(x["symbol"],ident(x["orderId"]))
        require(k in unresolved and k not in seen and unresolved[k]==o,"origin linkage")
        require(x["evidenceClass"]=="CLIENT_ID_ORIGIN_ONLY_NOT_POSITION_OWNER","owner escalation")
        require(isinstance(orders[o]["clientOrderId"],str) and bool(orders[o]["clientOrderId"]),"missing official client ID")
        seen.add(k);labels[x["origin"]]+=1
        require(o not in order_labels or order_labels[o]==x["origin"],"origin label conflict")
        order_labels[o]=x["origin"]
    require(seen==set(unresolved) and dict(labels)==q["tradeOriginCounts"] and dict(Counter(order_labels.values()))==q["orderOriginCounts"],"origin coverage")
    return {"unresolvedFillsVerified":len(seen),"unresolvedOrdersVerified":len(order_labels),"reportedOriginLabelsConsistent":True,"originClassifierIndependentlyReproduced":False,"rebateEmptyTradeIdAndSymbol":empty["APOLLOX_DEX_REBATE_RECOMMENDED"],"fundingEmptyTradeId":empty["FUNDING_FEE"],"fundingSymbolPresent":funding_symbol,"snapshotReceiptFiles":822,"snapshotSearchIndependentlyReexecuted":False,"newOwnerCandidates":0,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
