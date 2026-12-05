"""Independent official window coverage and returned lifetime cash audit, not a DD certificate."""
import argparse,json,runpy
from collections import Counter,defaultdict
from fractions import Fraction as F
from pathlib import Path
from datetime import datetime,timezone
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational=(H[k] for k in ("req","git","read","rational"))
PIN="78e93d6c0a77f4bdba689288460ecde05085dcfc"
def audit(root):
    root=root.resolve();req(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private root inside repo")
    j=git("aster-official-window-coverage-review.json",PIN)
    req(all(j[k] is False for k in ("formalDdAdmissible","ownerCertified","orderAuthority")),"authority")
    a=root/"official-window-coverage-review-20261205"
    for name,key in (("aggregate-window-coverage.json","orderCoverage"),("aggregate-income-page-review.json","incomePageReview"),("aggregate-lifetime-cash-review.json","lifetimeCashReview")):
        req(read(a,name,j["aggregateSha256"][name])==j[key] and j[key]["formalDdAdmissible"] is False,"aggregate binding")
    o=j["orderCoverage"];ip=j["incomePageReview"];lc=j["lifetimeCashReview"];lo=o["windowStart"];hi=o["windowEndExclusive"]
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};inc={};byorder=defaultdict(list)
    def iid(t):return t["incomeType"],str(t["tranId"])
    for pg in raw["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            req(lo<=t["time"]<hi,"target time")
            if pg["kind"]=="userTrades":
                k=t["symbol"],str(t["id"]);req(k not in fills,"duplicate fill");fills[k]=t;byorder[t["symbol"],str(t["orderId"])].append(t)
            else:
                k=iid(t);req(k not in inc,"duplicate income");inc[k]=t
    req(len(fills)==193 and len(inc)==560,"target rows")
    b=root/"aster-orders-recapture-20261204"
    m=read(b,"recapture-manifest.json",o["orderManifestSha256"]);req(m["exit"]==m["invalidFrames"]==0 and not m["missingQueries"] and len(m["pages"])==11,"order manifest")
    orders={};end=lo
    for n,pg in enumerate(m["pages"]):
        p=pg["params"];req(pg["window"]==n and pg["status"]==200 and pg["endpoint"]=="/fapi/v3/allOrders" and p["startTime"]==end and p["limit"]==1000,"order query continuity")
        end=p["endTime"]+1;req(end<=hi,"order end")
        req((b/pg["file"]).stat().st_size==pg["bytes"],"order bytes")
        rows=read(b,pg["file"],pg["sha256"]);req(len(rows)==pg["rows"]<p["limit"],"order count")
        for t in rows:
            k=t["symbol"],str(t["orderId"]);req(k not in orders and p["startTime"]<=t["time"]<end,"order identity/time");orders[k]=t
    req(end==hi and len(orders)==306 and Counter(t["status"] for t in orders.values())==o["orderStatusCounts"],"order status")
    executed={k:t for k,t in orders.items() if rational(t["executedQty"])>0}
    req(set(executed)==set(byorder) and len(executed)==165,"executed order coverage")
    quotes=Counter()
    for k,t in executed.items():
        ts=byorder[k];q=sum(rational(x["qty"]) for x in ts);quote=sum(rational(x["quoteQty"]) for x in ts)
        req(t["status"]=="FILLED" and q==rational(t["executedQty"]) and all(x["side"]==t["side"] and x["positionSide"]==t["positionSide"] for x in ts),"fill reconciliation")
        req(quote==rational(t["cumQuote"]),"quote sum")
        quotes["quote_exact"]+=1;quotes["avg_exact" if quote/q==rational(t["avgPrice"]) else "avg_different"]+=1
    req(dict(quotes)==o["quoteDiagnostics"],"quote precision diagnostics")
    m=read(a,"income-page-manifest.json",ip["incomePageManifestSha256"])
    req(m["exit"]==m["invalidFrames"]==0 and m["expectedQueries"]==len(m["pages"])==2,"income capture")
    pages={}
    for pg in m["pages"]:
        k=pg["kind"];req(k not in pages and k in ("income-window","income-before"),"income page kind")
        expected={"endTime":hi-1 if k=="income-window" else lo-1,"page":1,"limit":1000}
        if k=="income-window":expected["startTime"]=lo
        req(pg["params"]==expected and pg["status"]==200 and pg["endpoint"]=="/fapi/v3/incomePage","income query")
        req((a/pg["file"]).stat().st_size==pg["bytes"],"income bytes")
        x=read(a,pg["file"],pg["sha256"]);req(x["page"]==1 and x["limit"]==1000 and x["hasMore"] is False and x["total"]==len(x["rows"])==pg["rows"]<=1000,"server pagination")
        pages[k]={iid(t):t for t in x["rows"]};req(len(pages[k])==len(x["rows"]),"income duplicate")
    win=pages["income-window"];prior=pages["income-before"]
    def canonical(t):
        return (t["incomeType"],str(t["tranId"]),t["symbol"],t["asset"],rational(t["income"]),t["time"],str(t["tradeId"]),t["info"])
    req(set(win)==set(inc) and all(canonical(win[k])==canonical(inc[k]) for k in win),"old weekly vs incomePage")
    req(len(prior)==582 and not (set(prior)&set(win)) and all(t["time"]<lo for t in prior.values()),"prior coverage")
    req(Counter(t["incomeType"] for t in prior.values())==ip["preWindowIncomeTypes"] and Counter(t["asset"] for t in prior.values())==ip["preWindowAssets"],"prior counts")
    first=min(prior.values(),key=lambda t:t["time"]);req(first["incomeType"]=="DEPOSIT" and rational(first["income"])>0,"first returned event")
    req(datetime.fromtimestamp(first["time"]/1000,timezone.utc).isoformat()==ip["preWindowEarliestUtc"],"first event date")
    req(not any(t["incomeType"] in ("DEPOSIT","WITHDRAW","TRANSFER","INTERNAL_TRANSFER") for t in win.values()),"target external flow")
    def net(rows):
        out=defaultdict(F)
        for t in rows:out[t["asset"]]+=rational(t["income"])
        return dict(out)
    priornet=net(prior.values());fullnet=net(list(prior.values())+list(win.values()))
    anchor=read(root,"anchor-bridge-review-20261204/private-conditional-backward-review.json","540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0")
    req(priornet["USDT"]==rational(anchor["conditionalOpeningUSDT"]),"conditional opening cash")
    c=root/"current-account-anchor-review-20261204";cm=read(c,"recapture-manifest.json","81c2fa94e1f6e71b83dbe6e7f6b1e816d0383404fd7daec78bec6603b6aee875")
    observed={}
    for pg in cm["pages"]:
        if pg["kind"] in ("balances-before","balances-after"):
            rows=read(c,pg["file"],pg["sha256"]);d={t["asset"]:rational(t["balance"]) for t in rows}
            req(len(d)==len(rows)==35 and (not observed or d==observed),"observed wallets");observed=d
    req(set(fullnet)<=set(observed) and all(fullnet.get(k,F(0))==v for k,v in observed.items()),"returned lifetime cash reconciliation")
    ev=read(a,"private-lifetime-cash-review.json",lc["privateEvidenceSha256"])
    # Explicit observed zero-balance assets with no returned income have an empty-sum zero, not an inferred historical opening balance.
    full_observed_scope={k:fullnet.get(k,F(0)) for k in observed}
    req(ev["formalDdAdmissible"] is False and all({k:rational(v) for k,v in ev[n].items()}==actual for n,actual in (("priorNet",priornet),("fullNet",full_observed_scope),("observed",observed))),"private totals")
    req(lc["historicalOpeningStateVerified"] is False and lc["noInitialZeroAssumptionCertified"] is True,"historical authority")
    return {"orders":306,"executedOrdersReconciled":165,"fills":193,"incomeTargetExact":560,"priorIncome":582,"totalReturnedIncome":1142,"walletAssetsReconciled":35,"conditionalOpeningCashMatches":True,"quoteDiagnostics":dict(quotes),"historicalOpeningStateVerified":False,"venueRetentionProven":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);print(json.dumps(audit(ap.parse_args().root),sort_keys=True))
