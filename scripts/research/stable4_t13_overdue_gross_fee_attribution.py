"""T13 attribution on sealed overdue joint ledgers. No replay or strategy changes."""
import collections,gzip,hashlib,json,math,pathlib
D=pathlib.Path("docs/research")
ROOT=pathlib.Path.home()/"disdex-t14-annual-q102-overdue-joint-20261130"
RUNNERS=("V52","PENGU","V4","Q102","FET","HYPE","IDLE")
M=300000
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main():
    sp=D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json"
    ap=D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_AUDIT_20261130.json"
    s=json.loads(sp.read_bytes());audit=json.loads(ap.read_bytes());assert audit["reportSha256"]==sha(sp) and not s["orderAuthority"] and not s["overdueAdopted"]
    result={"schema":"stable4-t13-overdue-gross-fee-attribution/v1","sourceReportSha256":sha(sp),"sourceAuditSha256":sha(ap),"orderAuthority":False,"adopted":False,"fullNativeSevenRunnerBt":False,"arms":{},"feePairs":{},"limits":["Attribution of sealed model outcomes only. Gross decomposition is exact arithmetic between completed M5 snapshots, not causal execution attribution. Active-set change may include simultaneous events; unchanged IDs may still include partial quantities.","10/30bps difference includes nonlinear admissions, not just direct fees. Common/unique trade IDs describe realized paths; no counterfactual causal attribution or new strategy. No margin or live order changes."]}
    ledgers={}
    caps={"cryptoGross":3.,"stockGross":4.,"gross":4.25}
    for z in s["results"]:
        k=f'{z["variant"]}-{z["bps"]}-{z["mode"]}';d=ROOT/k
        for f,h in z["ledgerSha256"].items():assert sha(d/f)==h
        decisions={x["id"]:x for x in rows(d/"decisions.jsonl.gz")};trades={x["id"]:x for x in rows(d/"trades.jsonl.gz")}
        admitted={i:x for i,x in decisions.items() if x["reason"]=="MODEL_ADMITTED"}
        assert len(admitted)==len(trades)+z["terminalOpen"]
        n=0;drift=0;bycap=collections.Counter();owners=collections.Counter();maxgross={c:0. for c in caps};episodes=[];episode=None;first={};firstAfter={};prev=None;same=0;different=0;crossing=[];peak=10000.;peakts=s["period"][0];worst=None;dd=0.;last=None
        for row in rows(d/"mtm.jsonl.gz"):
            t=row["atMs"];n+=1
            eq=row["equity"];assert eq>0
            if eq>peak:peak=eq;peakts=t
            curdd=1-eq/peak
            if curdd>dd:dd=curdd;worst={"peakTs":peakts,"troughTs":t,"peakEquity":peak,"troughEquity":eq,"sampledDd":dd}
            for runner,value in row["runnerMaxDd"].items():
                if value>.30+1e-12 and runner not in first:first[runner]={"ts":t,"dd":value,"accountEquity":eq,"activeIds":[i for i in row["active"] if admitted[i]["runner"]==runner]}
            breached=[c for c,cap in caps.items() if row[c]>cap+1e-9]
            for c in caps:maxgross[c]=max(maxgross[c],row[c])
            if breached:
                drift+=1;bycap.update(breached)
                if prev is not None:
                    unchanged=set(row["active"])==set(prev["active"])
                    same+=unchanged;different+=not unchanged
                    for c in breached:
                        if prev[c]<=caps[c]+1e-9:
                            exposureDelta=row[c]*eq-prev[c]*prev["equity"]
                            exposureTerm=exposureDelta/eq
                            equityTerm=prev[c]*prev["equity"]*(1/eq-1/prev["equity"])
                            assert near(row[c]-prev[c],exposureTerm+equityTerm)
                            crossing.append(dict(ts=t,cap=c,previousRatio=prev[c],ratio=row[c],exposureDelta=exposureDelta,equityDelta=eq-prev["equity"],exposureTerm=exposureTerm,equityTerm=equityTerm,unchangedActiveSet=unchanged,enteredIds=sorted(set(row["active"])-set(prev["active"])),removedIds=sorted(set(prev["active"])-set(row["active"]))))
                for rr in {admitted[i]["runner"] for i in row["active"]}:owners[rr]+=1
                if episode is None:episode={"start":t,"end":t,"rows":0,"maxRatios":dict.fromkeys(caps,0.),"caps":[]}
                episode["end"]=t;episode["rows"]+=1;episode["caps"]=sorted(set(episode["caps"])|set(breached))
                for c in caps:episode["maxRatios"][c]=max(episode["maxRatios"][c],row[c])
            elif episode is not None:episodes.append(episode);episode=None
            prev=row;last=row
        if episode:episodes.append(episode)
        assert n==105121 and drift==z["markGrossBreachRows"]==same+different and sum(e["rows"] for e in episodes)==drift
        assert near(maxgross["cryptoGross"],z["maxCryptoGross"]) and near(maxgross["stockGross"],z["maxStockGross"]) and near(maxgross["gross"],z["markGrossMax"])
        byrunner={}
        for rr in RUNNERS:
            tt=[x for x in trades.values() if x["runner"]==rr];aa=[x for x in admitted.values() if x["runner"]==rr]
            rejection=collections.Counter(x["reason"] for x in decisions.values() if x["runner"]==rr and x["reason"]!="MODEL_ADMITTED")
            byrunner[rr]=dict(closed=len(tt),admitted=len(aa),wins=sum(x["netPnl"]>0 for x in tt),netPnl=sum(x["netPnl"] for x in tt),fees=sum(x["entryFee"]+x["exitFee"] for x in tt),funding=sum(x["funding"] for x in tt),endMtm=last["runnerMtm"][rr],runnerMaxDd=z["runnerMaxDd"][rr],rejections=dict(rejection),firstDdCrossing=first.get(rr))
        assert near(10000+sum(x["endMtm"] for x in byrunner.values()),z["finalEquity"])
        assert not any(x["runner"] in first and x["atMs"]>first[x["runner"]]["ts"] for x in admitted.values())
        result["arms"][k]=dict(mtmRows=n,finalEquity=z["finalEquity"],closed=z["closed"],wins=z["wins"],fees=z["fees"],funding=z["funding"],maxDd=z["maxDd"],sampledWorst=worst,driftRows=drift,byCap=dict(bycap),sameActiveSetRows=same,changedActiveSetRows=different,maxGross=maxgross,activeRunnerPresenceOnDrift=dict(owners),episodes=episodes,firstCapCrossings=crossing,byRunner=byrunner)
        ledgers[k]=(decisions,trades)
        print(k,"dd",z["maxDd"],"drift",drift,"episodes",len(episodes),"caps",dict(bycap),"sameSet",same,"DD30",list(first),flush=True)
    for variant in ("PROXY","PRIOR_VOLUME"):
        for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
            k10=f"{variant}-10-{mode}";k30=f"{variant}-30-{mode}"
            a,b=result["arms"][k10],result["arms"][k30];d10,t10=ledgers[k10];d30,t30=ledgers[k30]
            common=set(t10)&set(t30);only10=set(t10)-set(t30);only30=set(t30)-set(t10)
            rr={}
            for r in RUNNERS:
                c={i for i in common if t10[i]["runner"]==r};x={i for i in only10 if t10[i]["runner"]==r};y={i for i in only30 if t30[i]["runner"]==r}
                for i in c:assert t10[i]["runner"]==t30[i]["runner"]
                paired=sum(t10[i]["netPnl"]-t30[i]["netPnl"] for i in c)
                u10=sum(t10[i]["netPnl"] for i in x);u30=sum(t30[i]["netPnl"] for i in y)
                residual=(a["byRunner"][r]["endMtm"]-a["byRunner"][r]["netPnl"])-(b["byRunner"][r]["endMtm"]-b["byRunner"][r]["netPnl"])
                delta=a["byRunner"][r]["endMtm"]-b["byRunner"][r]["endMtm"]
                assert near(delta,paired+u10-u30+residual)
                changes=[]
                for i in set(d10)&set(d30):
                    p,q=d10[i],d30[i]
                    if p["runner"]==r and (p["reason"]=="MODEL_ADMITTED")!=(q["reason"]=="MODEL_ADMITTED"):
                        changes.append(dict(id=i,atMs=min(p["atMs"],q["atMs"]),reason10=p["reason"],reason30=q["reason"]))
                changes.sort(key=lambda x:(x["atMs"],x["id"]))
                rr[r]=dict(commonClosed=len(c),only10Closed=len(x),only30Closed=len(y),commonNetPnlDelta=paired,only10NetPnl=u10,only30NetPnl=u30,terminalMtmDelta=residual,totalMtmDelta=delta,firstAdmissionDifference=changes[0] if changes else None,admissionDifferences=len(changes),closed10=a["byRunner"][r]["closed"],closed30=b["byRunner"][r]["closed"],firstDd10=a["byRunner"][r]["firstDdCrossing"],firstDd30=b["byRunner"][r]["firstDdCrossing"])
            delta=a["finalEquity"]-b["finalEquity"];assert near(delta,sum(x["totalMtmDelta"] for x in rr.values()))
            result["feePairs"][variant+"-"+mode]=dict(equity10=a["finalEquity"],equity30=b["finalEquity"],equityDelta=delta,fees10=a["fees"],fees30=b["fees"],closed10=a["closed"],closed30=b["closed"],byRunner=rr)
    result["totalDriftRows"]=sum(x["driftRows"] for x in result["arms"].values());assert result["totalDriftRows"]==921
    result["totalMtmRows"]=sum(x["mtmRows"] for x in result["arms"].values())
    result["totalEpisodes"]=sum(len(x["episodes"]) for x in result["arms"].values())
    result["sameActiveSetRows"]=sum(x["sameActiveSetRows"] for x in result["arms"].values())
    result["changedActiveSetRows"]=sum(x["changedActiveSetRows"] for x in result["arms"].values())
    result["byCap"]={c:sum(x["byCap"].get(c,0) for x in result["arms"].values()) for c in caps}
    p=D/"STABLE4_T13_OVERDUE_GROSS_FEE_ATTRIBUTION_20261130.json";p.write_bytes((json.dumps(result,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("TOTAL",result["totalDriftRows"],result["totalEpisodes"],result["sameActiveSetRows"],result["changedActiveSetRows"],result["byCap"],flush=True)
    for k,p in result["feePairs"].items():
        print("PAIR",k,p["equityDelta"],[(r,round(v["totalMtmDelta"],2),v["closed10"],v["closed30"],v["firstDd10"] and v["firstDd10"]["ts"],v["firstDd30"] and v["firstDd30"]["ts"]) for r,v in p["byRunner"].items()],flush=True)
if __name__=="__main__":main()
