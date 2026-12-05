"""Join privately extracted delivered order notification fields to pinned venue history.
No Gmail access, orders, or production operations. Output aggregate evidence only.
"""
from pathlib import Path
from decimal import Decimal as D
import argparse, datetime, hashlib, json

TRADE_MANIFEST="477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32"
ORDER_MANIFEST="765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732"
PARTITION="fc29b40b79fb62dc2cde6d7d3e08816f060739203525e43a834b73335837f1b9"
def digest(b):return hashlib.sha256(b).hexdigest()
def require(v,m):
    if not v:raise ValueError(m)
def read(p,h):
    b=p.read_bytes();require(digest(b)==h,"source digest mismatch: "+p.name);return json.loads(b)
def ms(s):return int(datetime.datetime.fromisoformat(s+"+09:00").timestamp()*1000)
def audit(root,mail,mail_sha):
    root=root.resolve();mail=mail.resolve();repo=Path(__file__).resolve().parents[2]
    require(not root.is_relative_to(repo) and not mail.is_relative_to(repo),"private input outside repo required")
    records=read(mail,mail_sha)
    require(len(records)==3 and len({x["orderId"] for x in records})==3,"mail set")
    base=root/"aster-orders-recapture-20261204"
    m=read(root/"aster-joined-recapture-20261204/linked-raw-manifest.json",TRADE_MANIFEST)
    om=read(base/"recapture-manifest.json",ORDER_MANIFEST)
    p=read(base/"reverse-entry-manual-review/private-review.json",PARTITION)
    ts=[];orders={}
    for page in m["responses"]:
        if page["kind"]=="userTrades":ts+=read(root/page["path"],page["sha256"])
    for page in om["pages"]:
        for o in read(base/page["file"],page["sha256"]):
            k=o["symbol"],str(o["orderId"]);require(k not in orders,"duplicate order");orders[k]=o
    require(len(ts)==193 and len({(t["symbol"],str(t["id"])) for t in ts})==193 and len(orders)==306,"venue set")
    owners={(x["symbol"],str(x["orderId"])):x["candidateOwner"] for x in p["owners"]}
    out=[]
    for n in records:
        sym,oid=n["symbol"],n["orderId"];o=orders[sym,oid];fills=[t for t in ts if t["symbol"]==sym and str(t["orderId"])==oid]
        require(o["clientOrderId"]==n["clientOrderId"] and o["side"]==n["side"] and o["status"]=="FILLED","order identity")
        q=sum((D(t["qty"]) for t in fills),D(0));quote=sum((D(t["qty"])*D(t["price"]) for t in fills),D(0))
        require(q>0 and q==D(n["quantity"]) and quote/q==D(n["averagePrice"]),"quantity/price")
        require(all(t["side"]==n["side"] and ms(n["displayedAtJst"])<=t["time"]<ms(n["displayedAtJst"])+1000 for t in fills),"side/time")
        require(o["reduceOnly"]==n["reduceOnly"],"reduce-only")
        out.append({"fillCount":len(fills),"alreadyCandidate":(sym,oid) in owners,"candidateMatchesNotificationLogic":owners.get((sym,oid))==n["logic"],"timeToDisplayedSecondExact":True,"reduceOnly":o["reduceOnly"]})
    require(len(p["mixedReversalCloses"])==1,"mixed partition")
    mix=p["mixedReversalCloses"][0];seq=sorted((t for t in ts if t["symbol"]==mix["symbol"]),key=lambda t:(t["time"],int(t["id"])))
    mt=next(t for t in seq if str(t["id"])==str(mix["mixedTradeId"]));i=seq.index(mt)
    require(0<i<len(seq)-1,"mixed neighbors")
    prev,close=seq[i-1],seq[i+1]
    require(str(close["id"])==str(mix["closeTradeId"]),"residual close")
    return {"schema":"h48-gpt04-delivered-mail-origin-audit/v1","privateExtractSha256":mail_sha,"emailsMatched":len(out),
      "matches":out,"mixedPreviousEntryMatchesEmail":str(prev["orderId"]) in {n["orderId"] for n in records},
      "entryQtyEqualsClosingComponent":D(prev["qty"])==D(mt["qty"])-D(close["qty"]),
      "newUnassignedOwnerCount":0,"ownerCertified":False,"formalDdAdmissible":False,"orderAuthority":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True);a.add_argument("--mail-extract",type=Path,required=True);a.add_argument("--mail-sha",required=True)
    x=a.parse_args();print(json.dumps(audit(x.root,x.mail_extract,x.mail_sha),sort_keys=True,indent=2))
