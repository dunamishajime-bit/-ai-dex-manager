"""Add only restored QAON7 observations to existing offline seven-runner reference.
No policy switch, no new orders; existing Q102 native candidates unchanged.
"""
import pathlib,json,gzip,math,collections,sys
import numpy as np
import dd30_updated_annual_reference as u
import dd30_shared_daily_replay as risk
import dd30_daily_risk_annual as daily
from stable4_t16_annual_handoff_audit import sha,START,END,M
DOC=daily.DOC
def run(out,parity):
    out.mkdir(exist_ok=False)
    b=parity.read_bytes();native=json.loads(b)
    assert native["btcInputScope"]=="ASTER_FIRST_BINANCE" and not native["orderAuthority"] and native["matchedPrediction"]==2438 and native["selected"]==54 and not native["errors"] and not native["differences"]
    assert sha(pathlib.Path("lib/disdex-q102-qaon7-observation.ts").read_bytes())==native["sourceModuleSha256"]
    root=DOC/"p91-source-gross/annual";raw=(root/"candidate-tape.json.gz").read_bytes()
    assert sha(raw)==json.loads((root/"summary.json").read_bytes())["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(raw))
    shared,p,a,r,vol,ages,overlay,pins=u.joint.inputs()
    tmp=out/"market-input";tmp.mkdir()
    base,bars,receipt=u.overdue.prepare(shared,tmp)
    delta=DOC/"updated-annual/v4-supplemental-exits.json.gz"
    if not delta.exists():delta=pathlib.Path.home()/"disdex-dd30-v4-updated-union-20261130/exits/T03-independent-model-exits.json.gz"
    base,bars,rec=u.update(base,bars,shared,delta,receipt,tmp)
    assert {c["id"] for c in base["candidates"]}=={c["id"] for c in tape["candidates"]}
    fmraw=(shared/"public-funding-reference/reference-manifest.json").read_bytes()
    fm={x["path"]:x for x in json.loads(fmraw)["fundingSeries"]}
    rel="ASTER/AVAXUSDT/funding.jsonl.gz";fb=(shared/"public-funding-reference"/rel).read_bytes()
    assert sha(fb)==fm[rel]["sha256"]
    rates=[(int(z[0]),float(z[1])) for z in map(json.loads,gzip.decompress(fb).splitlines())]
    arr=bars[("ASTER","AVAXUSDT")]
    def ix(t):return (t-START)//M+1
    def build(z):
        t,xt=z["entryTs"],z["exitTs"];ep,xp=z["entryPrice"],z["exitPrice"];sg=1 if z["side"]=="LONG" else -1
        assert START<=t<xt<END and z["status"]=="MODELED_EXIT_NOT_FILL"
        assert math.isclose(ep,arr[ix(t),1],rel_tol=1e-10),(t,ep,arr[ix(t),1])
        assert np.all(np.isfinite(arr[ix(t):ix(xt-M)+1,4]))
        ev=[]
        for ft,rate in rates:
            if t<ft<xt:
                mark=float(arr[ix(ft//M*M-M),4]);assert math.isfinite(mark) and mark>0
                ev.append(dict(atMs=((ft+M-1)//M)*M,sourceTs=ft,venue="ASTER",rate=rate,markProxy=mark,markTs=ft//M*M-M,cashflowPerUnit=-sg*rate*mark))
        route=native["policy"]["route"]
        return dict(id=f"Q102:AVAXUSDT:{route}:{t}",runner="Q102",symbol="AVAXUSDT",route=route,family="ONLINE_KNN",rank=999,side=z["side"],entryTs=t,requestedGross=.75,entryFilter=None,entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason="QAON7_"+z["exitReason"],fundingEvents=ev,partialExits=[],cooldownUntilTs=0,hardStop=z["exitReason"]=="STOP5",referenceVenue="ASTER",unknownFrom=None,peerStatus=z["status"])
    extra=[build(z) for z in native["selectedRows"]]
    assert len(extra)==54 and len({x["id"] for x in extra})==54
    assert not {x["id"] for x in extra}&{x["id"] for x in tape["candidates"]}
    tape["candidates"]+=extra
    ob=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    (out/"candidate-tape.json.gz").write_bytes(ob)
    ns=dict(vars(u.joint.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])};ns["SharedDaily"]=risk.SharedDaily
    exec(compile(risk.patch_source(u.strict.source()),"<qaon7_joint_offline>","exec"),ns);Stock=daily.stock_class(True)
    ctl=json.loads((DOC/"daily-risk-source-replay/annual/summary.json").read_bytes())
    report=dict(schema="dd30-qaon7-addition-annual-sensitivity/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,priorTapeSha256=sha(raw),candidateTapeSha256=sha(ob),nativeParitySha256=sha(b),fundingSha256=sha(fb),counts=dict(collections.Counter(c["runner"] for c in tape["candidates"])),results=[],limitations=["Restored causal standalone QAON7 24h spacing selection appended without changing existing Q102 route priorities. Shared one-slot admission may block QAON7 or later native Q102. This is an archive-derived reference arm, not adopted portfolio policy. Entry at H1 open follows archive, not the separate existing Q102 first-M5 confirmation. All existing Q102 unknown-exit public-trade proxy, V52 Yahoo and HYPE sizing assumptions remain. No native live switch."])
    for bps in (30,10):
        for mode in ("CURRENT_EQUITY","FIXED_INITIAL"):
            methods,rr,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,rr,yahoo);stock.priorVolume=None
            dest=out/f"{bps}-{mode}"
            z=ns["replay"](tape,bars,bps,mode,dest,stock)
            old=next(v for v in ctl["results"] if v["variant"]=="BOTH" and v["bps"]==bps and v["mode"]==mode)
            with gzip.open(dest/"decisions.jsonl.gz","rt",encoding="utf8") as f:dec=[json.loads(line) for line in f]
            with gzip.open(dest/"trades.jsonl.gz","rt",encoding="utf8") as f:tr=[json.loads(line) for line in f]
            ids={x["id"] for x in extra};qa=[x for x in tr if x["id"] in ids];qdec=[x for x in dec if x["id"] in ids]
            z.update(controlFinalEquity=old["finalEquity"],controlMaxDd=old["maxDd"],qaon7Admissions=dict(collections.Counter(x["reason"] for x in qdec)),qaon7Closed=len(qa),qaon7Wins=sum(x["netPnl"]>0 for x in qa),qaon7NetPnl=sum(x["netPnl"] for x in qa))
            report["results"].append(z)
            print(bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["qaon7Closed"],z["qaon7Admissions"],flush=True)
            (out/"summary.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(*map(pathlib.Path,sys.argv[1:]))
