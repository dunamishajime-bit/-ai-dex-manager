"""GPT02 independent read-only order/notification candidate audit; no attribution authority."""
import argparse
import base64
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess

PIN="e20253d22e546a39b829bab931c4abc829d4cb1f"
BASE="docs/research/h48-gpt01-official-mtm-20261202/"
def require(ok, reason):
    if not ok:
        raise ValueError(reason)
def sha(b):
    return hashlib.sha256(b).hexdigest()
def pairs(items):
    d={}
    for k,v in items:
        require(k not in d,"duplicate JSON key")
        d[k]=v
    return d
def parse(b):
    return json.loads(b,parse_float=Decimal,parse_int=int,object_pairs_hook=pairs)
def ident(v):
    require(type(v) in (int,str) and str(v).isascii() and str(v).isdigit(),"invalid ID")
    return str(v)
def qty(v):
    a=Decimal(str(v))
    require(a.is_finite() and a>=0,"invalid quantity")
    return a
def read(root,rel,expected):
    p=(root/rel).resolve()
    require(p.is_relative_to(root),"path escape")
    b=p.read_bytes()
    require(sha(b)==expected,"hash mismatch")
    return parse(b)
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private input in repo")
    j=parse(subprocess.check_output(["git","show",PIN+":"+BASE+"aster-order-notification-review.json"]))
    o=j["orderReview"]; n=j["notificationReview"]
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"unexpected approval")
    linked=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades=defaultdict(list); ids=set()
    for f in linked["responses"]:
        if f["kind"]!="userTrades":continue
        for t in read(root,f["path"],f["sha256"]):
            k=(t["symbol"],ident(t["id"]))
            require(k not in ids,"duplicate trade");ids.add(k)
            trades[(t["symbol"],ident(t["orderId"]))].append(t)
    require(len(ids)==193 and len(trades)==165,"trade totals")
    orderroot=root/"aster-orders-recapture-20261204"
    m=read(orderroot,"recapture-manifest.json",o["manifestSha256"])
    require(m["formalDdAdmissible"] is False and m["missingQueries"]==0,"order capture status")
    orders={}; pages=set(); spans=[]
    for f in m["pages"]:
        require(f["endpoint"]=="/fapi/v3/allOrders" and f["status"]==200 and f["file"] not in pages,"order page")
        pages.add(f["file"])
        p=f["params"];lo=p["startTime"];hi=p["endTime"]
        spans.append((lo,hi+1))
        rows=read(orderroot,f["file"],f["sha256"])
        require(len(rows)==f["rows"] and len(rows)<p["limit"],"page count/cap")
        for row in rows:
            k=(row["symbol"],ident(row["orderId"]))
            require(k not in orders and lo<=row["time"]<=hi,"duplicate or out-of-window order")
            orders[k]=row
    expected=sorted((w["startTime"],w["endTimeExclusive"]) for w in linked["windows"])
    require(sorted(spans)==expected and len(pages)==11 and len(orders)==306,"order coverage")
    for k,ts in trades.items():
        require(k in orders,"missing order")
        order=orders[k]
        require(isinstance(order["clientOrderId"],str) and bool(order["clientOrderId"]),"missing client ID")
        require(sum(qty(t["qty"]) for t in ts)==qty(order["executedQty"]),"quantity mismatch")
        require(all(t["side"]==order["side"] and t["positionSide"]==order["positionSide"] for t in ts),"side mismatch")
    p=read(orderroot,"notification-review/private-notification-candidates.json",n["privateEvidenceSha256"])
    raw=defaultdict(list)
    for item in p["raw"]:
        b=base64.b64decode(item["rawBase64"],validate=True)
        require(sha(b)==item["sha256"],"notification hash")
        raw[item["sha256"]].append(parse(b))
    candidates=defaultdict(set); strategies=defaultdict(set)
    for row in p["rows"]:
        h=row["notificationSha256"]
        require(raw[h],"missing notification")
        v=raw[h].pop()
        k=(v["symbol"],ident(v["orderId"]))
        require(k==(row["symbol"],ident(row["orderId"])) and k in trades,"notification identity")
        require(v["clientOrderId"]==row["clientOrderId"]==orders[k]["clientOrderId"],"client ID mismatch")
        require(row["evidenceClass"]=="EXACT_NOTIFICATION_CANDIDATE_NOT_OWNER_ATTESTATION","candidate scope")
        require(isinstance(v["strategyId"],str) and bool(v["strategyId"]) and bool(row["candidateOwner"]),"missing strategy")
        strategies[k].add(v["strategyId"]);candidates[k].add(row["candidateOwner"])
    require(not any(raw.values()) and all(len(v)==1 for v in candidates.values()) and all(len(v)==1 for v in strategies.values()),"notification conflicts")
    count=sum(len(trades[k]) for k in candidates)
    require(len(p["rows"])==106 and len(p["raw"])==106 and len(candidates)==105 and count==122,"candidate totals")
    return {"orderPages":len(pages),"orders":len(orders),"matchedOrders":len(trades),"quantityAndSideMatches":len(trades),"notificationHashes":len(p["raw"]),"candidateOrders":len(candidates),"candidateFills":count,"unmatchedFills":len(ids)-count,"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
