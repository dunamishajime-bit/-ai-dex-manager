"""Descriptive attribution of already completed historical reference records.
No parameter search, new signals, orders, or strategy changes."""
import collections,gzip,hashlib,json,math,subprocess
from pathlib import Path
CORE="a555e507d5c09441daf35c976a90181775cbf07f"
P="docs/research/stable4-dd30-gpt01/"
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    pins={}
    def get(p):
        b=subprocess.check_output(["git","show",CORE+":"+P+p]);pins[p]=sha(b)
        return json.loads(gzip.decompress(b) if p.endswith(".gz") else b)
    exits=get("q102-aster-first-overdue-exits/T05-independent-exits.json.gz")["rows"]
    by={r["decisionTs"]:r for r in exits};assert len(by)==459
    out=[]
    for bps in (10,30):
      for sizing in ("FIXED_INITIAL","CURRENT_EQUITY"):
        d=get(f"q102-aster-first-overdue-wallet/T05-{bps}-{sizing}.json.gz")
        s=d["summary"];marks=d["marks"];rows=d["ledger"]
        assert len(rows)==170 and len(marks)==105121
        enriched=[]
        for r in rows:
            ref=by[r["decisionTs"]];x=ref["exit"];sig=ref["signal"]
            assert r["entryPrice"]==x["entryPrice"] and r["exitPrice"]==x["exitPrice"] and r["exitTs"]==x["exitTs"]
            price=r["side"]*r["quantity"]*(r["exitPrice"]-r["entryPrice"])
            fees=r["entryFee"]+r["exitFee"]
            assert math.isclose(price-fees+r["funding"],r["netPnl"],abs_tol=1e-8)
            enriched.append({**r,"route":sig.get("variant") or sig["family"],"pricePnl":price,"fees":fees,"priceReturnPct":100*r["side"]*(r["exitPrice"]/r["entryPrice"]-1),"fallbackHistory":ref["sourceFallbackHours"]>0,"positivePriceButNetLoss":price>0 and r["netPnl"]<=0})
        def agg(a):
            return {"closed":len(a),"wins":sum(r["netPnl"]>0 for r in a),"losses":sum(r["netPnl"]<0 for r in a),"flat":sum(r["netPnl"]==0 for r in a),"netPnl":sum(r["netPnl"] for r in a),"grossProfit":sum(max(0,r["netPnl"]) for r in a),"grossLoss":sum(min(0,r["netPnl"]) for r in a),"pricePnl":sum(r["pricePnl"] for r in a),"fees":sum(r["fees"] for r in a),"funding":sum(r["funding"] for r in a),"positivePriceButNetLoss":sum(r["positivePriceButNetLoss"] for r in a)}
        groups={}
        for label,key in [("symbol",lambda r:r["symbol"]),("family",lambda r:r["family"]),("side",lambda r:"LONG" if r["side"]==1 else "SHORT"),("exitReason",lambda r:r["reason"]),("venue",lambda r:r["entryVenue"]),("trainingFallback",lambda r:str(r["fallbackHistory"])),("familySide",lambda r:r["family"]+"/"+("LONG" if r["side"]==1 else "SHORT")),("familySymbol",lambda r:r["family"]+"/"+r["symbol"])]:
            g=collections.defaultdict(list)
            for r in enriched:g[key(r)].append(r)
            groups[label]={k:agg(v) for k,v in sorted(g.items())}
            assert sum(x["closed"] for x in groups[label].values())==len(rows)
            assert math.isclose(sum(x["netPnl"] for x in groups[label].values()),s["closedNetPnl"],abs_tol=1e-7)
        trough=max(range(len(marks)),key=lambda i:marks[i]["dd"])
        peak=max(range(trough+1),key=lambda i:marks[i]["equity"])
        a,b=marks[peak],marks[trough]
        assert math.isclose(100*(1-b["equity"]/a["equity"]),s["maxObservedDdPct"],abs_tol=1e-8)
        # Cash and unrealized bridge at both endpoints; do not assign all losses
        # to trades closed within the interval when open positions cross endpoints.
        closedInside=[r for r in enriched if a["ts"]<r["exitTs"]<=b["ts"]]
        cashDelta=b["cash"]-a["cash"];u0=a["equity"]-a["cash"];u1=b["equity"]-b["cash"]
        entryFees=sum(r["entryFee"] for r in enriched if a["ts"]<r["entryTs"]<=b["ts"])
        exitsInside=[r for r in enriched if a["ts"]<r["exitTs"]<=b["ts"]]
        exitCash=sum(r["pricePnl"]-r["exitFee"] for r in exitsInside)
        funding=sum(r["amount"] for r in d["fundEvents"] if a["ts"]<r["atMs"]<=b["ts"])
        # Terminal open may contribute an entry fee; recover only if its actual
        # recorded entry mark shows a cash change, never fabricate a trade.
        openEntryFee=0.
        if s["terminalOpen"] is not None:
            t=s["terminalOpen"]+300000
            if a["ts"]<t<=b["ts"]:
                i=(t-marks[0]["ts"])//300000
                openEntryFee=marks[i-1]["cash"]-marks[i]["cash"]
        assert math.isclose(cashDelta,exitCash-entryFees-openEntryFee+funding,abs_tol=1e-6),(bps,sizing,cashDelta,exitCash-entryFees-openEntryFee+funding)
        assert math.isclose(b["equity"]-a["equity"],cashDelta+u1-u0,abs_tol=1e-7)
        dd={"peakTs":a["ts"],"troughTs":b["ts"],"peakEquity":a["equity"],"troughEquity":b["equity"],"peakPosition":a["position"],"troughPosition":b["position"],"peakUnrealized":u0,"troughUnrealized":u1,"cashDelta":cashDelta,"entryFees":entryFees,"terminalOpenEntryFee":openEntryFee,"exitPricePnlLessExitFees":exitCash,"funding":funding,"closedInside":agg(closedInside),"closedDecisionTs":[r["decisionTs"] for r in closedInside],"maxDdPct":s["maxObservedDdPct"],"firstDDCrossing":s["firstDDCrossing"]}
        out.append({"bps":bps,"sizing":sizing,"summary":s,"total":agg(enriched),"groups":groups,"drawdownBridge":dd,"worstTenClosed":sorted(enriched,key=lambda r:r["netPnl"])[:10]})
    report={"schema":"gpt01-q102-mixed-historical-loss-attribution/v1","sourceCommit":CORE,"inputPins":pins,"candidateCount":459,"results":out,"orderAuthority":False,"releaseRecommended":False,"limits":["Descriptive attribution of fixed historical modeled trades only, not independent evidence of predictive power or a new backtest.","Realized groups reflect path-dependent admissions and sizes; not counterfactual removal results. Open-position endpoint effects reconciled separately.","ASTER-first mixed-source and overdue exit sensitivity, not actual fills. No strategy changes or threshold selection."]}
    Path(P+"handoff/q102-mixed-loss-attribution.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    for a in out:
        print(a["bps"],a["sizing"],json.dumps({"total":a["total"],"family":a["groups"]["family"],"dd":a["drawdownBridge"]}))
if __name__=="__main__":main()
