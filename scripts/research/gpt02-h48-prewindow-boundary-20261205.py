"""Audit prewindow fills, income and conditional boundary; never certify historical opening."""
import argparse,json,runpy
from collections import Counter,defaultdict
from fractions import Fraction as F
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational,apply=(H[k] for k in ("req","git","read","rational","apply"))
PIN="430b7b48bdf0b526df7da7c43b30585ba0b0d6b0"
def audit(root):
    root=root.resolve();req(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private root inside repo")
    j=git("aster-prewindow-boundary-review.json",PIN);v=j["review"]
    req(all(x[k] is False for x in (j,v) for k in ("formalDdAdmissible","ownerCertified","orderAuthority")),"authority")
    lo=v["priorWindowStart"];hi=v["boundaryExclusive"]
    a=root/"prewindow-orders-review-20261205";b=root/"prewindow-trades-review-20261205"
    req(read(b,"aggregate-boundary-review.json",j["reviewSha256"])==v,"aggregate binding")
    private=read(b,"private-boundary-review.json",v["privateEvidenceSha256"])
    req(private["formalDdAdmissible"] is False and v["historicalOpeningStateVerified"] is False,"opening authority")
    def capture(folder,kind,n):
        m=read(folder,"recapture-manifest.json",v["sourceManifestSha256"][kind])
        req(m["exit"]==m["invalidFrames"]==0 and m["expectedQueries"]==len(m["pages"])==n and m["formalDdAdmissible"] is False,"manifest")
        req(m["safeStatus"]==['GPT01_DONE {"captures":'+str(n)+',"errors":0,"mutationCalls":0}'],"capture status")
        return m
    om=capture(a,"orders",15);tm=capture(b,"trades",18)
    orders={};windows={};needed=set();fills={};byorder=defaultdict(list)
    end=lo
    for n,p in enumerate(om["pages"]):
        q=p["params"];req(p["window"]==n and p["endpoint"]=="/fapi/v3/allOrders" and p["status"]==200 and q["startTime"]==end and q["limit"]==1000,"order query")
        end=q["endTime"]+1;req(end<=hi,"order end");windows[n]=(q["startTime"],end)
        req((a/p["file"]).stat().st_size==p["bytes"],"order bytes")
        rows=read(a,p["file"],p["sha256"]);req(len(rows)==p["rows"]<1000,"order page")
        for t in rows:
            k=t["symbol"],str(t["orderId"]);req(k not in orders and q["startTime"]<=t["time"]<end,"order identity")
            orders[k]=t
            if rational(t["executedQty"])>0:needed.add((n,t["symbol"]))
    req(end==hi and len(orders)==335,"order range/count")
    queried=set()
    for p in tm["pages"]:
        q=p["params"];k=p["window"],q["symbol"];req(k not in queried and p["endpoint"]=="/fapi/v3/userTrades" and p["status"]==200 and q["limit"]==1000,"trade query")
        queried.add(k);req(windows[k[0]]==(q["startTime"],q["endTime"]+1),"trade window")
        req((b/p["file"]).stat().st_size==p["bytes"],"trade bytes")
        rows=read(b,p["file"],p["sha256"]);req(len(rows)==p["rows"]<1000,"trade page")
        for t in rows:
            k=t["symbol"],str(t["id"]);req(k not in fills and t["symbol"]==q["symbol"] and q["startTime"]<=t["time"]<=q["endTime"],"trade identity")
            fills[k]=t;byorder[t["symbol"],str(t["orderId"])].append(t)
    req(queried==needed and len(fills)==336,"trade coverage")
    executed={k:t for k,t in orders.items() if rational(t["executedQty"])>0}
    req(set(executed)==set(byorder) and len(executed)==312,"order coverage")
    counts=Counter()
    for k,t in executed.items():
        ts=byorder[k];q=sum(rational(x["qty"]) for x in ts);quote=sum(rational(x["quoteQty"]) for x in ts)
        req(t["status"]=="FILLED" and q==rational(t["executedQty"]) and quote==rational(t["cumQuote"]) and all(x["side"]==t["side"] and x["positionSide"]==t["positionSide"] for x in ts),"order economics")
        counts.update(("quantity_exact","direction_exact","quote_exact"))
        if quote/q==rational(t["avgPrice"]):counts["avg_exact"]+=1
    req(dict(counts)==v["orderChecks"],"quote diagnostics")
    inc=read(root,"official-window-coverage-review-20261205/income-before.json","d63f6413b5995371c700b3e25ea559e3f972a675fbd7807f04a225c751de5044")["rows"]
    req(len(inc)==582,"prior income count")
    linked=defaultdict(list)
    for t in inc:
        if t["incomeType"] in ("COMMISSION","REALIZED_PNL"):
            k=t["symbol"],str(t["tradeId"]);req(k in fills,"orphan income");linked[k,t["incomeType"]].append(t)
    ic=Counter()
    for k,t in fills.items():
        for kind,amount,asset in (("COMMISSION",-rational(t["commission"]),t["commissionAsset"]),("REALIZED_PNL",rational(t["realizedPnl"]),t["marginAsset"])):
            rows=linked.get((k,kind),[])
            req(all(x["asset"]==asset for x in rows) and sum(rational(x["income"]) for x in rows)==amount,"income economics")
            ic[kind+"_exact_rows"]+=len(rows)
    req(ic["COMMISSION_exact_rows"]==336 and ic["REALIZED_PNL_exact_rows"]==98,"income link coverage")
    pos=defaultdict(lambda:(F(0),F(0)));pnl=Counter()
    for t in sorted(fills.values(),key=lambda t:(t["time"],t["symbol"],int(t["id"]))):
        s=t["symbol"];req(t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"direction")
        q,c,p=apply(*pos[s],rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]));pos[s]=q,c
        d=abs(p-rational(t["realizedPnl"]));pnl["exact" if not d else "difference"]+=1
        pnl["nonzero_gt_1e-8"]+=int(d>F(1,10**8));pnl["positionSideBOTH"]+=1
    req(dict(pnl)==v["conditionalForwardPnl"] and len(pos)==10,"conditional pnl")
    req({s:q for s,(q,c) in pos.items()}=={s:rational(q) for s,q in private["conditionalBoundaryQuantities"].items()} and not any(q or c for q,c in pos.values()),"conditional forward boundary")
    groups=Counter((t["symbol"],t["time"]) for t in fills.values());req(sum(n>1 for n in groups.values())==19,"same-ms groups")
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    net=defaultdict(F);target=set()
    for p in raw["responses"]:
        if p["kind"]!="userTrades":continue
        for t in read(root,p["path"],p["sha256"]):
            k=t["symbol"],str(t["id"]);req(k not in target and k not in fills and hi<=t["time"] and t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"target fill")
            target.add(k);net[t["symbol"]]+=rational(t["qty"])*(1 if t["side"]=="BUY" else -1)
    req(len(target)==193 and not any(net.values()),"conditional backward boundary")
    req(j["combinedCapturedFillRows"]==len(fills)+len(target)==529,"combined fills")
    return {"capturePages":33,"priorOrders":335,"priorExecutedOrders":312,"priorFills":336,"priorIncomeCommissionExact":336,"priorIncomePnlExact":98,"conditionalPriorPnl":dict(pnl),"conditionalForwardBoundaryFlat":True,"conditionalBackwardBoundaryFlat":True,"combinedFills":529,"historicalOpeningStateVerified":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);print(json.dumps(audit(ap.parse_args().root),sort_keys=True))
