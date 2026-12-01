"""Validate and pin all completed risk arms; no trading authority."""
import collections,gzip,hashlib,json,math,pathlib,shutil,subprocess,sys
D=pathlib.Path("docs/research/stable4-dd30-integration")
from dd30_crossing_attribution import audit_arm
def sha(b):return hashlib.sha256(b).hexdigest()
def lines(p):
    with gzip.open(p,"rt",encoding="utf8") as f:
        return [json.loads(x) for x in f]
def validate(p,z,shared):
    pins={f.name:sha(f.read_bytes()) for f in p.glob("*.jsonl.gz")}
    assert pins==z["ledgerSha256"],(p,"PIN_MISMATCH")
    assert z["entryGrossBreaches"]==0
    trades=lines(p/"trades.jsonl.gz")
    decisions=lines(p/"decisions.jsonl.gz")
    assert len(trades)==z["closed"] and sum(t["netPnl"]>0 for t in trades)==z["wins"]
    assert len({t["id"] for t in trades})==len(trades)
    assert all(t["exitTs"]>=t["entryTs"] and t["entryFee"]>=0 and t["exitFee"]>=0 for t in trades)
    assert sum(d["reason"]=="MODEL_ADMITTED" for d in decisions)==len(trades)+z["terminalOpen"]
    if z["terminalOpen"]==0:assert math.isclose(sum(t["netPnl"] for t in trades)+10000,z["terminalCash"],rel_tol=1e-9,abs_tol=1e-6)
    forced={t["id"]:t for t in trades if t["exitReason"]=="SHARED_RISK_FLATTEN"}
    trips={};same_stock=0
    if shared:
        events=lines(p/"sharedrisk.jsonl.gz");flats=[]
        for e in events:
            day=e["atMs"]//86400000;assert day==e["utcDay"] and e["reference"]>0
            assert math.isclose(e["loss"],max(0.,-(e["settled"]+e["unrealized"])/e["reference"]),abs_tol=1e-12)
            if e["event"]=="TRIP":
                assert day not in trips and e["loss"]>=.075;trips[day]=e["atMs"]
            else:
                assert e["event"]=="FLATTEN" and e["runner"] in ("PENGU","Q102") and trips[day]<=e["atMs"]
                t=forced[e["id"]];assert t["exitTs"]==e["atMs"] and t["exitPrice"]==e["price"] and t["runner"]==e["runner"] and t["netPnl"]==e["netPnl"];flats.append(e["id"])
        assert set(flats)==set(forced) and len(flats)==len(set(flats))==z["sharedRiskFlattens"] and len(trips)==z["sharedRiskTrips"]
        for d in decisions:
            if d["reason"]!="MODEL_ADMITTED":continue
            t=d["atMs"];trip=trips.get(t//86400000)
            if trip is not None:
                assert t<=trip,(p,d,"ENTRY_AFTER_TRIP")
                if t==trip:
                    assert d["runner"]=="V52",(p,d,"CRYPTO_ENTRY_ON_TRIP")
                    same_stock+=1 # stock phase can precede a post-stock trip on same clock
    else:assert not forced
    v52=lines(p/"v52daily.jsonl.gz");assert len(v52)==z["stockDailyTrips"]
    for e in v52:
        assert e["latch"]["tripped"] and e["latch"]["lossPct"]>=3.5
    stock_flat=[t for t in trades if t["exitReason"]=="V52_STRATEGY_DAILY_LOSS_3P5"]
    assert all(t["runner"]=="V52" for t in stock_flat)
    return dict(ledgerSha256=pins,tradeCount=len(trades),sharedTripCount=len(trips),sharedFlattenCount=len(forced),sameClockStockAdmissionBeforePostStockTrip=same_stock,v52TripCount=len(v52),v52FlattenCount=len(stock_flat),entryGrossBreaches=z["entryGrossBreaches"])
def main():
    out=D/"daily-risk-source-replay";out.mkdir(exist_ok=False)
    results=[]
    for tag,count in (("annual",12),("synthetic",24)):
        root=pathlib.Path.home()/f"disdex-dd30-daily-risk-{tag}-20261130";report=json.loads((root/"summary.json").read_bytes())
        assert len(report["results"])==count and not report["orderAuthority"]
        target=out/tag;target.mkdir();shutil.copyfile(root/"summary.json",target/"summary.json")
        records={}
        for z in report["results"]:
            key=(z["variant"] if tag=="annual" else z["regime"])+"-"+str(z["bps"])+"-"+z["mode"]
            p=root/key if tag=="annual" else root/z["regime"]/key
            records[key]=validate(p,z,tag=="synthetic" or z["variant"]!="V52_CAPITAL_ONLY")
            cross=audit_arm(p,z["ledgerSha256"],z)
            assert all(not v["postCrossAdmissions"] for v in cross["runners"].values())
            records[key]["ddCrossingAudit"]=cross
            print("PASS",tag,key,records[key]["sharedTripCount"],records[key]["sharedFlattenCount"],flush=True)
        (target/"audit.json").write_bytes((json.dumps(records,indent=2,allow_nan=False)+"\n").encode())
        results.extend(records.values())
    summary={k:sum(z[k] for z in results) for k in ("tradeCount","sharedTripCount","sharedFlattenCount","sameClockStockAdmissionBeforePostStockTrip","v52TripCount","v52FlattenCount","entryGrossBreaches")}
    summary.update(arms=len(results),orderAuthority=False,fullNativeSevenRunnerBt=False,mtmRows=sum(z["ddCrossingAudit"]["mtmRows"] for z in results),ddCrossings=sum(bool(v["firstCross"]) for z in results for v in z["ddCrossingAudit"]["runners"].values()),postCrossAdmissions=sum(len(v["postCrossAdmissions"]) for z in results for v in z["ddCrossingAudit"]["runners"].values()))
    (out/"audit-summary.json").write_bytes((json.dumps(summary,indent=2)+"\n").encode())
    print("AUDITED",summary,flush=True)
if __name__=="__main__":main()
