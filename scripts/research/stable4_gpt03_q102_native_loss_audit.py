"""Offline Q102 loss audit: all 38 selected real-price candidates, causal direction diagnostics.
No threshold search, strategy adoption, fill certification or account access.
"""
import argparse,collections,datetime,gzip,hashlib,json,math,subprocess
from pathlib import Path
H=3600000;M=300000
PIN="816c36e09a160b70815b2f570de4a63aae1f1123"
TAPE="docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"
TAPE_SHA="e984a0e387f9d8dfbcde062b05c7583cb939dfbb0d848acf2ff6b84174906670"
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
def sha(b):return hashlib.sha256(b).hexdigest()
def iso(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-8)
def return_pct(rows,a,b):
    # H1 open timestamps of prior confirmed close and current confirmed close.
    if a not in rows or b not in rows:return None
    if any(t not in rows for t in range(a,b+H,H)):return None
    return 100*(rows[b][4]/rows[a][4]-1)
def features(rows,t):
    # At the decision clock, only bars with open+H <= t are allowed.
    rolling={str(n):return_pct(rows,t-(n+1)*H,t-H) for n in (1,4,6,12,24,168)}
    closed={}
    for n in (6,12,24):
        boundary=t//(n*H)*(n*H)
        closed[str(n)]=return_pct(rows,boundary-(n+1)*H,boundary-H)
    return {"rollingReturnPct":rolling,"closedAlignedReturnPct":closed,"lastAllowedH1Open":t-H}
def direction(feature,side):
    vals=list(feature["closedAlignedReturnPct"].values())
    if any(x is None for x in vals):return "UNKNOWN"
    sign=1 if side=="LONG" else -1
    return "ALIGNED" if all(sign*x>0 for x in vals) else "NOT_ALIGNED"
def excursion(rows,c,signal):
    t=c["entryTs"];u=c["exitTs"];ep=c["entryPrice"];sg=1 if c["side"]=="LONG" else -1
    if ep is None or u is None:return None
    assert t-M in rows and rows[t-M][5]>0 and t in rows and near(rows[t][1],ep)
    rr=[rows[k] for k in range(t,u,M) if k in rows]
    assert len(rr)==(u-t)//M
    best=0.;worst=0.;early=None;hard=None;before_exit=0.
    for r in rr:
        end=r[0]+M;stop=ep*(1-sg*signal["hardStop"])
        if hard is None and (r[3]<=stop if sg==1 else r[2]>=stop):
            hard={"at":end,"positiveVolume":r[5]>0,"modelPrice":min(r[1],stop) if sg==1 else max(r[1],stop)}
        if r[5]>0:
            best=max(best,sg*(r[4]/ep-1));worst=min(worst,sg*(r[4]/ep-1))
            if early is None and signal["family"]=="PB" and sg==1 and end-t>=3*H and best<.005-1e-12 and r[4]<=ep*.985+1e-12:early={"at":end,"price":r[4],"mfePct":100*best}
        if end<u:before_exit=best
    reason=c["exitReason"]
    # Native checks hard stop before close-based exits. For a stop candle
    # its close is ex-post, excluded from pre-exit observed MFE.
    if reason=="HARD_STOP":
        assert hard and hard["at"]==u and hard["positiveVolume"] and near(hard["modelPrice"],c["exitPrice"])
    if reason=="Q102_PB_LONG_INITIAL_ADVERSE_1P5":
        assert early and early["at"]==u and near(early["price"],c["exitPrice"])
    return {"heldHours":(u-t)/H,"bars":len(rr),"zeroVolumeBars":sum(r[5]==0 for r in rr),"firstM5Volume":rows[t-M][5],"entryBarVolumeExPost":rows[t][5],"observedCloseMfeBeforeExitBarPct":100*before_exit,"wholeHoldingCloseMfeExPostPct":100*best,"wholeHoldingCloseMaeExPostPct":100*worst,"firstHardStopTouch":hard,"firstPbInitialAdverseClose":early,"exitReason":reason,"signedPriceReturnPct":100*sg*(c["exitPrice"]/ep-1)}
def main():
    p=argparse.ArgumentParser()
    for n in ("root","docs","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();doc=a.docs;data=a.root
    raw=subprocess.check_output(["git","show",PIN+":"+TAPE]);assert sha(raw)==TAPE_SHA
    cs=[c for c in json.loads(gzip.decompress(raw))["candidates"] if c["runner"]=="Q102"];assert len(cs)==38
    native=(doc.parent/"STABLE4_Q102_942_READY_SOURCE_NATIVE_GRID_DECISIONS_20261128.json").read_bytes()
    grid=json.loads(native);signals={r["decisionTs"]:r["nativeFullSelectorSignal"] for r in grid["decisions"] if r["category"] in ("FULL_NATIVE_SELECTED_S34_SOURCE_ONLY","FULL_NATIVE_SELECTED_HIGH_VOL_SOURCE_ONLY")};assert len(signals)==38
    manifest=(doc/"data-manifest-final.json").read_bytes();m=json.loads(manifest)
    index={(g["venue"],g["symbol"],g["sourceInterval"]):g["outputs"][0] for g in m["groups"]}
    gp=subprocess.check_output(["git","show",BASE+":config/q102FamilySideGross.json"]);gross=json.loads(gp)
    ep=subprocess.check_output(["git","show",BASE+":lib/disdex-quality102-adopted-exit-policy.ts"])
    assert b"input.now - input.entryTs < 3 * HOUR_MS" in ep and b"0.005 - EPSILON" in ep and b"1 - 0.015" in ep
    report=(doc/"annual-seven-yahoo-proxy-audit.json").read_bytes();j=json.loads(report)
    joint=data/"annual-seven-yahoo-proxy-v1";assert (joint/"summary.json").read_bytes()==report
    arm=next(x for x in j["results"] if x["bps"]==30 and x["mode"]=="CURRENT_EQUITY" and not x["priorVolumeDiagnostic"])
    folder=joint/"BASE-30-CURRENT_EQUITY";ledgers={}
    for name in ("trades","decisions"):
        f=folder/(name+".jsonl.gz");b=f.read_bytes();assert sha(b)==arm["ledgerSha256"][f.name]
        ledgers[name]={x["id"]:x for x in map(json.loads,gzip.decompress(b).splitlines()) if x["runner"]=="Q102"}
    pins={};cache={}
    def load(v,s,i):
        k=(v,s,i)
        if k not in cache:
            x=index[k];b=(data/"public-v4"/x["path"]).read_bytes();assert sha(b)==x["sha256"]
            rows=[json.loads(l) for l in gzip.decompress(b).splitlines()];by={r[0]:r for r in rows};assert len(by)==len(rows)
            cache[k]=by;pins[x["path"]]=x["sha256"]
        return cache[k]
    result=[]
    for c in sorted(cs,key=lambda c:c["entryTs"]):
        t=c["entryTs"]-M;s=c["symbol"];side=c["side"];sig=signals[t]
        assert sig["symbol"]==s and sig.get("variant",sig["family"])==c["route"] and sig["dataCutoffTs"]==t-H 
        override=(sig["side"]==1)!=(side=="LONG")
        if override:assert sig["family"]=="HIGH_VOL" and sig["side"]==-1 and side=="LONG" and s in ("SUIUSDT","ONDOUSDT")
        expected=gross[sig["family"]].get("default",gross[sig["family"]].get(side))
        assert sig["requestedGross"]==c["requestedGross"]
        if sig["family"]!="HIGH_VOL":assert expected==c["requestedGross"]
        feat={v:features(load(v,s,"1h"),t) for v in ("ASTER","BINANCE")}
        mark={v:direction(f,side) for v,f in feat.items()}
        if c["entryFilter"] is None and c["exitTs"] is not None:
            ex=excursion(load("ASTER",s,"5m"),c,sig)
        else:ex=None
        tr=ledgers["trades"].get(c["id"]);de=ledgers["decisions"][c["id"]]
        if tr:
            assert near(tr["entryPrice"],c["entryPrice"]) and near(tr["exitPrice"],c["exitPrice"])
            sign=1 if side=="LONG" else -1
            assert near(tr["netPnl"],sign*tr["qty"]*(tr["exitPrice"]-tr["entryPrice"])-tr["entryFee"]-tr["exitFee"]+tr["funding"])
            cash={"netPnl":tr["netPnl"],"fees":tr["entryFee"]+tr["exitFee"],"funding":tr["funding"],"entryNotional":tr["qty"]*tr["entryPrice"],"netPnlPctNotional":100*tr["netPnl"]/(tr["qty"]*tr["entryPrice"])}
        else:cash=None
        result.append({"id":c["id"],"symbol":s,"route":c["route"],"family":sig["family"],"side":side,"decisionUtc":iso(t),"entryUtc":iso(c["entryTs"]),"sourceSignal":sig,"effectiveSideDiffersFromGrid":override,"familySideTableGross":expected,"entryFilter":c["entryFilter"],"jointAdmission":de["reason"],"causalFeatures":feat,"directionDiagnostic":mark,"priceModelExcursion":ex,"jointClosed":cash})
    closed=[x for x in result if x["jointClosed"]];assert len(closed)==8
    assert near(sum(x["jointClosed"]["netPnl"] for x in closed),arm["audit"]["byRunner"]["Q102"]["pnl"])
    diag={}
    for v in ("ASTER","BINANCE"):
        diag[v]={}
        for status in ("ALIGNED","NOT_ALIGNED","UNKNOWN"):
            r=[x for x in closed if x["directionDiagnostic"][v]==status];diag[v][status]={"closed":len(r),"wins":sum(x["jointClosed"]["netPnl"]>0 for x in r),"netPnl":sum(x["jointClosed"]["netPnl"] for x in r)}
    fet=[x for x in closed if x["symbol"]=="FETUSDT" and x["family"]=="PB" and x["side"]=="LONG"]
    assert len(fet)==3
    out={"schema":"gpt03-q102-native-selected-loss-audit/v1","orderAuthority":False,"fullNativeAnnualReplay":False,"tapeSha256":sha(raw),"gridSha256":sha(native),"marketManifestSha256":sha(manifest),"walletReportSha256":sha(report),"sourcePins":{"familyGross":sha(gp),"adoptedExit":sha(ep)},"marketPins":pins,"candidateCount":len(result),"nativeReadyHours":942,"nativeBlockedHours":7818,"closedTradeCount":len(closed),"fetPbLongClosedCount":len(fet),"fetPbLongNetPnl":sum(x["jointClosed"]["netPnl"] for x in fet),"directionDiagnosticClosedTradeGroups":diag,"candidates":result,"limits":["Selected 38 native candidates only, not all annual opportunities. Only 8 closed joint positions; no inference of robust predictive power.","D/12H/6H diagnostic uses last fully closed aligned UTC periods, close-to-close returns; no threshold search, no new gate adoption. Binance independent comparison only. Grouped realized PnL is attribution, not counterfactual shared-wallet replay.","Positive-volume M5 close path for observed favorable/adverse moves. Stop touch uses OHLC, model prices not fill proof. Whole holding close includes exit candle ex-post, not available at entry. No user account data."]}
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2,sort_keys=True,allow_nan=False);f.write("\n")
    print("FET PB LONG",out["fetPbLongNetPnl"],"DIRECTION",json.dumps(diag),flush=True)
    for x in fet:print(x["decisionUtc"],x["jointClosed"],x["directionDiagnostic"],{v:f["closedAlignedReturnPct"] for v,f in x["causalFeatures"].items()},x["priceModelExcursion"],flush=True)
if __name__=="__main__":main()
