"""Strict shared annual mixed-reference Q102 replay; unknown exit terminates known ledger.
No venue execution proof and no ex-post rejection of unresolved entries."""
import collections,gzip,hashlib,inspect,json,math,pathlib,sys
import numpy as np
import stable4_t14_annual_yahoo_joint as joint
from stable4_t16_annual_handoff_audit import git,sha,START,END,H,M
D=joint.D
REF="d7c2170807c292f9fd0dd0aa6490f50990971b4d"
P="docs/research/stable4-dd30-gpt01/"
def prepare(shared,out):
    pins={}
    def blob(p):
        b=git("show",REF+":"+P+p);pins[p]=sha(b);return b
    mb=blob("q102/T05-aster-first-binance-gap-data.json");man=json.loads(mb)
    sb=blob("q102-aster-first-selector/T05-mixed-selector-progress.json");sel=json.loads(sb)
    es=blob("q102-aster-first-exits/T05-independent-exit-summary.json");summ=json.loads(es)
    eb=blob("q102-aster-first-exits/T05-independent-exits.json.gz");ee=json.loads(gzip.decompress(eb))
    assert sha(mb)==summ["inputManifestSha256"]==sel["pin"]["inputManifestSha256"] and sha(sb)==summ["selectorSha256"] and sha(eb)==summ["tapeSha256"]
    assert not ee["orderAuthority"] and not ee["venueFillCertified"]
    clocks=[]
    for x in sel["checkpoints"]:
        b=blob("q102-aster-first-selector/monthly/"+x["name"]);assert sha(b)==x["sha256"]
        z=json.loads(gzip.decompress(b));assert z["pin"]==sel["pin"] and len(z["records"])==x["rows"];clocks+=z["records"]
    assert [x["decisionTs"] for x in clocks]==list(range(START,END,H))
    positive={x["decisionTs"]:x["signal"] for x in clocks if x.get("signal") and x["signal"]["side"]}
    assert len(positive)==459 and positive=={x["decisionTs"]:x["signal"] for x in ee["rows"]}
    raw=(D/"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_TAPE_20261130.json.gz").read_bytes()
    gap=json.loads((D/"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json").read_bytes())
    assert sha(raw)==gap["cryptoTapeSha256"]
    tape=json.loads(gzip.decompress(raw));old=[c for c in tape["candidates"] if c["runner"]=="Q102"];assert len(old)==38
    tape["candidates"]=[c for c in tape["candidates"] if c["runner"]!="Q102"]
    bars={};marketpins={};venues={};stats=collections.Counter()
    orig=json.loads((D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json").read_bytes())
    mmraw=(shared/"public-v4/data-manifest.json").read_bytes();assert sha(mmraw)==man["marketManifestSha256"]==orig["marketManifestSha256"]
    mm={o["path"]:o for g in json.loads(mmraw)["groups"] for o in g["outputs"]}
    def load(venue,sym):
        key=(venue,sym)
        if key in bars:return bars[key]
        rel=f"{venue}/{sym}/5m.jsonl.gz";b=(shared/"public-v4"/rel).read_bytes()
        assert sha(b)==mm[rel]["sha256"]
        if sym in {z["symbol"] for z in man["rows"]}:
            meta=next(z for z in man["rows"] if z["symbol"]==sym and z["interval"]=="5m")
            assert sha(b)==meta["asterInputSha256" if venue=="ASTER" else "binanceInputSha256"],(venue,sym)
        marketpins["public-v4/"+rel]=sha(b)
        arr=np.full(((END-START)//M+1,6),np.nan)
        for z in map(json.loads,gzip.decompress(b).splitlines()):
            t=int(z[0])
            if START-M<=t<END:arr[(t-(START-M))//M]=z[:6]
        bars[key]=arr;return arr
    def at(t):return (t-START)//M+1
    for c in tape["candidates"]:
        if c["entryFilter"] is None:load("ASTER",c["symbol"])
    for row in ee["rows"]:
        sig=row["signal"];x=row["exit"];dt=row["decisionTs"];t=dt+M;sym=sig["symbol"];venue=row["entryVenue"];status=x["status"];sg=sig["side"]
        assert sig["referenceTs"]==dt and sig["dataCutoffTs"]==dt-H
        assert sg in (-1,1) and START<=t<END and t%M==0
        ep=x.get("entryPrice");xt=x.get("exitTs");xp=x.get("exitPrice");unknown=None;filt=None
        if status=="FIRST_CONFIRMED_M5_ZERO_VOLUME":assert ep is None;filt=status
        else:
            assert venue in ("ASTER","BINANCE") and row["holdingVenues"]==[venue] and row["holdingSourceSwitches"]==0 and x["modelEntryTs"]==t
            arr=load(venue,sym);assert math.isclose(ep,arr[at(t),1],rel_tol=1e-10)
            conf=load(row["confirmationVenue"],sym);assert conf[at(dt),5]>0
            if status=="MODELED_EXIT_NOT_FILL":assert xt is not None and t<xt<END and xp>0
            elif status=="TIME_EXIT_PRICE_UNAVAILABLE":unknown=x["observedThrough"]+M;assert t<unknown<=END and xt is None
            elif status=="STUDY_END_OPEN_POSITION":assert x["observedThrough"]==END and xt is None
            else:raise AssertionError(status)
            last=(xt or x.get("observedThrough",END))-M
            assert np.all(np.isfinite(arr[at(t):at(last)+1,4]))
        ev=row["fundingEvents"]
        for f in ev:
            assert f["venue"]==venue and t<f["sourceTs"]<(xt or x.get("observedThrough",END))
            assert f["atMs"]==((f["sourceTs"]+M-1)//M)*M and f["markTs"]==f["sourceTs"]//M*M-M
            assert math.isclose(f["markProxy"],arr[at(f["markTs"]),4],rel_tol=1e-10)
            assert math.isclose(f["cashflowPerUnit"],-sg*f["rate"]*f["markProxy"],rel_tol=1e-10,abs_tol=1e-12)
        route=sig["family"]+":"+str(sig.get("variant",""))
        c=dict(id=f"Q102:{sym}:{route}:{t}",runner="Q102",symbol=sym,route=route,family=sig["family"],rank=999,side="LONG" if sg==1 else "SHORT",entryTs=t,requestedGross=sig["requestedGross"],entryFilter=filt,entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason=x.get("reason",status),fundingEvents=ev,partialExits=[],cooldownUntilTs=0,hardStop=False,referenceVenue=venue,unknownFrom=unknown,peerStatus=status)
        tape["candidates"].append(c);stats[(status,venue or "NONE")]+=1
    assert len(tape["candidates"])==2886 and len({c["id"] for c in tape["candidates"]})==2886
    assert sum(stats.values())==459
    tp=out/"candidate-tape.json.gz";tp.write_bytes(gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0))
    return tape,bars,dict(peerRef=REF,peerPins=pins,cryptoBaseTapeSha256=sha(raw),candidateTapeSha256=sha(tp.read_bytes()),marketPins=marketpins,candidateStatus={a+"/"+b:n for (a,b),n in stats.items()},decisionClocks=len(clocks),oldQ102Removed=len(old),newQ102Candidates=459)
def source():
    s=joint.source()
    def patch(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    patch('bars[p["symbol"]]','bars[(p.get("referenceVenue") or "ASTER",p["symbol"])]')
    patch('    with gzip.open(out/"mtm.jsonl.gz"','    unknown=None;lastKnownTs=None\n    with gzip.open(out/"mtm.jsonl.gz"')
    patch('            stock.tick(t)','''            unresolved=[p for p in active.values() if p.get("unknownFrom") is not None and t>=p["unknownFrom"]]
            if unresolved:
                unknown={"firstUnknownTs":t,"positions":[{"id":p["id"],"symbol":p["symbol"],"status":p["peerStatus"],"entryTs":p["entryTs"]} for p in unresolved]}
                break
            stock.tick(t)
            lastKnownTs=t''')
    patch('    assert sum(counts.values())==len(x["candidates"])','    assert sum(counts.values())==sum(c["entryTs"]<=lastKnownTs for c in x["candidates"])')
    patch('"finalEquity":prev,','"finalEquity":prev if unknown is None else None,"lastKnownEquity":prev,"lastKnownTs":lastKnownTs,"unresolved":unknown,"notEvaluatedCandidates":sum(c["entryTs"]>lastKnownTs for c in x["candidates"]),')
    patch('"mtmRows":(end-start)//M+1','"mtmRows":(lastKnownTs-start)//M+1')
    return s
def main(out):
    out.mkdir(exist_ok=False)
    shared,p,a,r,vol,ages,overlay,pins=joint.inputs()
    tape,bars,receipt=prepare(shared,out)
    ns=dict(vars(joint.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(source(),"<strict_mixed_joint>","exec"),ns);Stock=joint.stock_type()
    report=dict(schema="stable4-t14-annual-q102-mixed-strict-joint/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,actualVenueFillCertified=False,period=[START,END],inputReceipt=receipt,stockPins=pins,results=[],limits=["ASTER-first source signals; 55 hypothetical Binance reference entries (never claimed ASTER execution). No mixing venue marks within held candidate. Replace native 38 Q102 rows with all 459 mixed-source rows. IDLE gap diagnostic retained; no strategy adoption.","If an unresolved exit is admitted, stop joint accounting before the first unknown clock. No later admissions or annual return asserted. Zero-volume first confirmed M5 blocked causally; future exit availability never used to gate admission.","V52 Yahoo proxy and modeled depth/spread, HYPE sizing ceiling assumption, modeled daily hold, no preemption/pending. Public funding only."])
    for variant in ("PROXY","PRIOR_VOLUME"):
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                methods,risk,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,risk,yahoo);stock.priorVolume=(lambda sym,t:(t-START)//M>0 and vol[sym][(t-START)//M-1]>0) if variant=="PRIOR_VOLUME" else None
                z=ns["replay"](tape,bars,bps,mode,out/f"{variant}-{bps}-{mode}",stock);z["variant"]=variant;report["results"].append(z)
                print(variant,bps,mode,z["finalEquity"],z["lastKnownEquity"],z["lastKnownTs"],z["closed"],z["unresolved"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
