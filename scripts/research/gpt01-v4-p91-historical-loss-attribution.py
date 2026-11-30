"""Descriptive attribution of pinned V4 and P91 reference ledgers; no new strategy or execution."""
import collections,gzip,hashlib,json,math,subprocess
from pathlib import Path
CORE="17919534d2ab72cb9afbdfba45ffe7a109b31940"
P="docs/research/stable4-dd30-gpt01/"
def sha(b):return hashlib.sha256(b).hexdigest()
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main():
    pins={};results=[]
    def get(p):
        b=subprocess.check_output(["git","show",CORE+":"+P+p]);pins[p]=sha(b)
        return json.loads(gzip.decompress(b) if p.endswith(".gz") else b)
    for runner,folder,prefix in [("V4","v4-r21-m5-parity","T03"),("PENGU","p91-strict","T04")]:
      for bps in (10,30):
       for sizing in ("FIXED_INITIAL","CURRENT_EQUITY"):
        d=get(f"{folder}/{prefix}-{bps}-{sizing}.json.gz")
        s=d["summary"];marks=d["marks"];rows=d["ledger"]
        assert len(rows)==s["closed"] and len(marks)==105121
        partial=collections.defaultdict(list)
        for r in d.get("partialEvents",[]):partial[r["id"]].append(r)
        fund=collections.defaultdict(list)
        for f in d["fundEvents"]:fund[f["key" if runner=="V4" else "id"]].append(f)
        enriched=[]
        for r in rows:
            key=r["key" if runner=="V4" else "id"]
            if runner=="V4":
                sign=1 if r["side"]=="LONG" else -1
                price=sign*r["qty"]*(r["exitPrice"]-r["entryPrice"])
                events=[{"ts":r["exitTs"],"pnl":price,"fee":r["exitFee"]}]
                sym=r["symbol"]
            else:
                sign=r["side"];events=partial[key];sym="PENGUUSDT"
                assert events and events[-1]["ts"]==r["exitTs"]
                assert near(sum(e["fee"] for e in events),r["exitFee"])
                for e in events:assert near(e["pnl"],sign*e["quantity"]*(e["price"]-r["entryPrice"]))
                price=sum(e["pnl"] for e in events)
            assert near(sum(f["amount"] for f in fund[key]),r["funding"])
            fees=r["entryFee"]+r["exitFee"];assert near(price-fees+r["funding"],r["netPnl"])
            enriched.append({**r,"identity":key,"symbol":sym,"sideName":"LONG" if sign==1 else "SHORT","pricePnl":price,"fees":fees,"exitEvents":len(events),"positivePriceButNetLoss":price>0 and r["netPnl"]<0})
        def agg(a):
            return {"closed":len(a),"wins":sum(r["netPnl"]>0 for r in a),"losses":sum(r["netPnl"]<0 for r in a),"netPnl":sum(r["netPnl"] for r in a),"grossProfit":sum(max(0,r["netPnl"]) for r in a),"grossLoss":sum(min(0,r["netPnl"]) for r in a),"pricePnl":sum(r["pricePnl"] for r in a),"fees":sum(r["fees"] for r in a),"funding":sum(r["funding"] for r in a),"positivePriceButNetLoss":sum(r["positivePriceButNetLoss"] for r in a)}
        total=agg(enriched);assert total["wins"]==s["wins"]
        groups={}
        for label,key in [("route",lambda r:r["route"]),("symbol",lambda r:r["symbol"]),("side",lambda r:r["sideName"]),("reason",lambda r:r["reason"]),("routeSide",lambda r:r["route"]+"/"+r["sideName"])]:
            g=collections.defaultdict(list)
            for r in enriched:g[key(r)].append(r)
            groups[label]={k:agg(v) for k,v in sorted(g.items())}
            assert sum(x["closed"] for x in groups[label].values())==len(rows) and near(sum(x["netPnl"] for x in groups[label].values()),total["netPnl"])
        trough=max(range(len(marks)),key=lambda i:marks[i]["dd"])
        peak=max(range(trough+1),key=lambda i:marks[i]["equity"])
        a,b=marks[peak],marks[trough];dd=100*(1-b["equity"]/a["equity"]);assert near(dd,s["maxObservedDdPct"])
        u0=a["equity"]-a["cash"];u1=b["equity"]-b["cash"];cashDelta=b["cash"]-a["cash"]
        assert near(b["equity"]-a["equity"],cashDelta+u1-u0)
        closedInside=[r for r in enriched if a["ts"]<r["exitTs"]<=b["ts"]]
        entryFees=sum(r["entryFee"] for r in enriched if a["ts"]<r["entryTs"]<=b["ts"])
        exitCash=0.
        for r in enriched:
            if runner=="V4":
                if a["ts"]<r["exitTs"]<=b["ts"]:exitCash+=r["pricePnl"]-r["exitFee"]
            else:exitCash+=sum(e["pnl"]-e["fee"] for e in partial[r["identity"]] if a["ts"]<e["ts"]<=b["ts"])
        funding=sum(f["amount"] for f in d["fundEvents"] if a["ts"]<f["ts"]<=b["ts"])
        # All selected historical wallets are flat at terminal; if not, require explicit residual.
        assert not s.get("openAtEnd") and not s.get("terminalOpen")
        assert near(cashDelta,exitCash-entryFees+funding),(runner,bps,sizing,cashDelta,exitCash-entryFees+funding)
        assert near(s["terminalMarkedEquity"],10000+total["netPnl"])
        bridge={"peakTs":a["ts"],"troughTs":b["ts"],"peakEquity":a["equity"],"troughEquity":b["equity"],"peakUnrealized":u0,"troughUnrealized":u1,"cashDelta":cashDelta,"entryFees":entryFees,"exitPricePnlLessExitFees":exitCash,"funding":funding,"closedInside":agg(closedInside),"maxDdPct":dd,"peakPositions":a.get("active",a.get("positionId")),"troughPositions":b.get("active",b.get("positionId"))}
        results.append({"runner":runner,"bps":bps,"sizing":sizing,"summary":s,"total":total,"groups":groups,"drawdownBridge":bridge,"worstTenClosed":sorted(enriched,key=lambda r:r["netPnl"])[:10]})
        print(runner,bps,sizing,json.dumps({"total":total,"route":groups["route"],"dd":bridge}))
    out={"schema":"gpt01-v4-p91-historical-loss-attribution/v1","sourceCommit":CORE,"inputPins":pins,"results":results,"orderAuthority":False,"releaseRecommended":False,"limits":["Standalone strict-rank V4 R21 M5 parity and P91 fixed gross historical price models; no actual fills or joint wallet attribution.","P91 realized partial exits are reconciled by quantity, price, fees and funding, not a fictitious single exit.","Descriptive groups not removal counterfactuals; peak/trough cash and unrealized changes are accounted independently.","No threshold search, changes to adopted logic, or release recommendation."]}
    Path(P+"handoff/v4-p91-historical-loss-attribution.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8",newline="\n")
if __name__=="__main__":main()
