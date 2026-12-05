"""Read-only review of historical operator evidence; never confers ownership.
Run on the authorized PC against the existing private GPT01 archive only.
No private trade IDs, quantities, prices, balances or raw records are printed.
"""
from pathlib import Path
from collections import Counter
from decimal import Decimal
import argparse, datetime, hashlib, json, subprocess

PARTITION_SHA = "fc29b40b79fb62dc2cde6d7d3e08816f060739203525e43a834b73335837f1b9"
TRADE_MANIFEST_SHA = "477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32"
ORDER_MANIFEST_SHA = "765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732"
# Identifier digest from the 2026-10-05 production report (not a raw identifier).
REPORT_STOP_DIGEST = "ddb2912988eb06985fcd9879376753359ee2412827ba0da2b366c0ad0138f80c"
HISTORICAL_REFS = ("324159d9fd86e1b3eec3dcea5ed8707ea996ed38",
                   "76ed1eed41765220393cc7b568b2e316aa5628bd",
                   "df7feca61b45351177dba9a577928589cc6b40c1")
def digest(b): return hashlib.sha256(b).hexdigest()
def require(v, message):
    if not v: raise ValueError(message)
def read(path, expected):
    b = path.read_bytes()
    require(digest(b) == expected, "source hash mismatch: " + path.name)
    return json.loads(b)
def key(t): return t["symbol"], str(t["orderId"])
def tid(t): return t["symbol"], str(t["id"])
def ms(t): return int(t["time"])
def utc(y,m,d,h,mi): return int(datetime.datetime(y,m,d,h,mi,tzinfo=datetime.timezone.utc).timestamp()*1000)
def audit(root, repo):
    root, repo = root.resolve(), repo.resolve()
    require(not root.is_relative_to(repo), "private archive must be outside repo")
    base=root/"aster-orders-recapture-20261204"
    p=read(base/"reverse-entry-manual-review/private-review.json",PARTITION_SHA)
    tm=read(root/"aster-joined-recapture-20261204/linked-raw-manifest.json",TRADE_MANIFEST_SHA)
    om=read(base/"recapture-manifest.json",ORDER_MANIFEST_SHA)
    trades={};orders={}
    for page in tm["responses"]:
        if page["kind"]!="userTrades": continue
        for t in read(root/page["path"],page["sha256"]):
            require(tid(t) not in trades,"duplicate fill")
            trades[tid(t)]=t
    for page in om["pages"]:
        for o in read(base/page["file"],page["sha256"]):
            require(key(o) not in orders,"duplicate order")
            orders[key(o)]=o
    require(len(trades)==193 and len(orders)==306,"archive counts")
    pairs=[]; unresolved=[]
    for x in p["unassignedRoundTrips"]:
        en=[trades[(x["symbol"],str(i))] for i in x["entryTradeIds"]]
        ex=[trades[(x["symbol"],str(i))] for i in x["exitTradeIds"]]
        require(len(en)==len(ex)==1,"single fill pair required")
        pairs.append((en[0],ex[0]));unresolved.extend(en+ex)
    mixed=[]
    for x in p["mixedReversalCloses"]:
        a,b=(trades[(x["symbol"],str(x[k]))] for k in ("mixedTradeId","closeTradeId"))
        mixed.append((a,b));unresolved.extend((a,b))
    require(len(unresolved)==8 and len({tid(t) for t in unresolved})==8,"unknown partition")
    # Match the historically reported protected FET position, not the later exit origin.
    stops=[o for o in orders.values() if digest(str(o.get("clientOrderId","")).encode())==REPORT_STOP_DIGEST]
    require(len(stops)==1,"reported stop identity")
    s=stops[0]
    require(s["symbol"]=="FETUSDT" and s["side"]=="SELL" and s["origType"]=="STOP_MARKET" and s["reduceOnly"] is True
            and s["status"]=="EXPIRED" and Decimal(str(s["executedQty"]))==0,"stop lifecycle")
    matches=[(en,ex) for en,ex in pairs if en["symbol"]==s["symbol"] and en["side"]=="BUY" and ex["side"]=="SELL"
            and Decimal(str(en["qty"]))==Decimal(str(ex["qty"]))==Decimal(str(s["origQty"]))
            and ms(en)<=int(s["time"])<=ms(ex)]
    require(len(matches)==1,"protected pair temporal/quantity match")
    en,ex=matches[0]
    require(Decimal(str(en["qty"]))==515 and Decimal(str(en["price"]))==Decimal("0.2407")
            and Decimal(str(s["stopPrice"]))==Decimal("0.2419"),"historical report position/price")
    require(orders[key(en)]["reduceOnly"] is False and orders[key(ex)]["reduceOnly"] is True
            and orders[key(ex)]["origType"]=="MARKET" and key(ex)!=key(s),"stop not exit")
    # Independently locate candidates compatible with past operator statements.
    # Times of statements are upper bounds only, not exact order IDs.
    fet=[(a,b) for a,b in pairs if a["symbol"]=="FETUSDT" and (a,b)!=(en,ex)
         and Decimal(str(b["realizedPnl"]))<0 and utc(2026,10,5,22,0)<=ms(a)<ms(b)<utc(2026,10,6,2,39)]
    eth=[(a,b) for a,b in mixed if a["symbol"]=="ETHUSDT" and utc(2026,10,10,22,0)<=ms(a)<ms(b)<utc(2026,10,10,22,29)]
    require(len(fet)==1 and len(eth)==1,"statement-window candidate")
    # 10 Oct 9 TSLA statement is deliberately not used for Oct 6 pair.
    tsla=[(a,b) for a,b in pairs if a["symbol"]=="TSLAUSDT"]
    require(len(tsla)==1 and ms(tsla[0][1])<utc(2026,10,9,0,0),"TSLA statement mismatch")
    # Bounded immutable Git search: exact raw ID strings kept only in local process.
    counts=[]
    for ref in HISTORICAL_REFS:
        args=[]
        for t in unresolved: args.extend(["-e",str(t["id"]),"-e",str(t["orderId"])])
        g=subprocess.run(["git","-C",str(repo),"grep","-l","-F",*args,ref,"--","docs","scripts","lib","config","data","tests"],capture_output=True,text=True,timeout=45)
        require(g.returncode in (0,1),"git search failed")
        counts.append({"sourceSha":ref,"matchingFiles":len(g.stdout.splitlines())})
    return {"schema":"h48-gpt04-operator-origin-audit/v1","partitionRows":len(unresolved),
      "symbolCounts":dict(Counter(t["symbol"] for t in unresolved)),
      "historicalReportStopExactMatches":len(stops),"protectedRoundTripCandidateRows":2,
      "reportedStopExecuted":False,"reportedStopExpired":True,"actualExitSeparateMarketOrder":True,
      "pastOperatorStatementCompatibleRoundTripRows":2,"pastOperatorStatementCompatibleMixedRows":2,
      "differentDateOperatorStatementExcludedRows":2,"gitSearch":counts,
      "formalOwnerAttested":0,"ownerCertified":False,"formalDdAdmissible":False,"orderAuthority":False,
      "limitations":["Protected position corroborated by historical report and exact stop identity; exit origin not proven by expired stop",
      "Historical user statements are compatible with FET loss and ETH close, not exact order-ID attestations; mixed fill remains split",
      "No exact evidence for October 6 TSLA pair; October 9 statement is different event",
      "No candidate owner reassignment or fee allocation performed; no raw private evidence committed"]}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);ap.add_argument("--repo",type=Path,default=Path(__file__).resolve().parents[2])
    a=ap.parse_args();print(json.dumps(audit(a.root,a.repo),ensure_ascii=True,sort_keys=True,indent=2))
