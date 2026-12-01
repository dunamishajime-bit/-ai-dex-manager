"""QAON7 synthetic addition sensitivity on six immutable common scenarios."""
import inspect,json,gzip,pathlib,sys,collections,math
import numpy as np
import dd30_shared_daily_replay as risk
import stable4_t15_seven_basis_stress as seven
from stable4_t16_annual_handoff_audit import sha
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE")
def run(out,observations,regimes=REGIMES):
    out.mkdir(exist_ok=False)
    root=DOC/"p91-source-gross/synthetic";ctl=json.loads((root/"summary.json").read_bytes())
    baseline=json.loads((DOC/"daily-risk-source-replay/synthetic/summary.json").read_bytes())
    p,peerhash=seven.peer()
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
    mb=(shared/"aligned-manifest.json").read_bytes();manifest=json.loads(mb);assert sha(mb)==ctl["commonManifestSha256"]
    report=dict(schema="dd30-qaon7-synthetic-joint/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,commonManifestSha256=sha(mb),results=[],regimes={},limitations=["QAON7 uses identical six synthetic seeds; expanding model restarts independently in each case, with only the original 10-day warmup, no real-market pretraining or cross-case training. Original 40 mature label minimum is preserved, so early clocks are unavailable. 24h spacing is applied to standalone signals before common-account admission, as in annual addition sensitivity. Native Q102 priority otherwise unchanged; no formal conflict arbitration or live connection. Terminal open trades are marked, not forcibly closed. Synthetic funding zero by design; V52 price/depth and HYPE sizing remain modeled."])
    ns=dict(vars(seven.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])};ns["SharedDaily"]=risk.SharedDaily
    exec(compile(risk.patch_source(seven.source()),"<qaon7_synthetic>","exec"),ns)
    sn=dict(vars(seven));exec(compile(risk.stock_source(inspect.getsource(seven.Stock),True),"<risk_stock_synthetic>","exec"),sn);Stock=sn["Stock"]
    for reg in regimes:
        target=out/reg;target.mkdir()
        raw=(root/reg/"candidate-tape.json.gz").read_bytes();assert sha(raw)==ctl["regimes"][reg]["candidateTapeSha256"]
        tape=json.loads(gzip.decompress(raw));start,last,end=tape["period"]
        ob=(observations/reg/"observations.json").read_bytes();qa=json.loads(ob)
        assert not qa["orderAuthority"] and qa["manifestSha256"]==sha(mb) and qa["period"]==[start,end]
        assert qa["sourceModuleSha256"]==sha(pathlib.Path("lib/disdex-q102-qaon7-observation.ts").read_bytes())
        assert qa["inputSha256"]==sha((observations/reg/"input.json.gz").read_bytes())
        for rel,h in qa["inputPins"].items():assert sha((shared/rel).read_bytes())==h
        rec=json.loads((DOC/"updated-synthetic"/reg/"joint/updated-receipt.json").read_bytes())
        prior=json.loads(pathlib.Path(f"docs/research/STABLE4_T15_COMMON_SIX_{reg}_WALLET_20261130.json").read_bytes())
        assert sha(mb)==prior["inputPins"]["gpt03/docs/research/gpt03-data-infrastructure/synthetic-gpt01-gpt02-aligned-manifest.json"]
        bars={}
        for f,h in {**prior["marketPins"],**rec["marketPins"]}.items():
            path=shared/f;assert sha(path.read_bytes())==h;bars[f.split("/")[-2]]=np.load(path,allow_pickle=False)
        ar=bars["AVAXUSDT"];route=qa["policy"]["route"];extra=[]
        for z in qa["rows"]:
            t,xt=z["entryTs"],z["exitTs"];assert start<=t<last
            assert math.isclose(z["entryPrice"],ar[(t-qa["dataStart"])//300000,1],rel_tol=1e-12)
            xp=z["exitPrice"];reason=z["exitReason"]
            if xt==end:xt=xp=None;reason="PERIOD_END_OPEN"
            assert xt is None or t<xt<end
            extra.append(dict(id=f"Q102:AVAXUSDT:{route}:{t}",runner="Q102",symbol="AVAXUSDT",route=route,family="ONLINE_KNN",rank=999,side=z["side"],entryTs=t,requestedGross=.75,entryFilter=None,entryPrice=z["entryPrice"],exitTs=xt,exitPrice=xp,exitReason="QAON7_"+reason,fundingEvents=[],partialExits=[],cooldownUntilTs=0,hardStop=reason=="STOP5"))
        assert len(extra)==qa["selected"];ids={c["id"] for c in extra};assert not ids&{c["id"] for c in tape["candidates"]}
        tape["candidates"]+=extra
        raw2=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0);(target/"candidate-tape.json.gz").write_bytes(raw2)
        report["regimes"][reg]=dict(controlTapeSha256=sha(raw),candidateTapeSha256=sha(raw2),observationsSha256=sha(ob),rawSignals=qa["rawSignals"],selected=qa["selected"],ready=qa["ready"],firstReady=qa["firstReady"],terminalOpen=qa["terminalOpen"])
        a,r,ip=p.load_case(shared,manifest,reg);overlay=p.make_overlay(a,reg)
        for bps in (30,10):
            for mode in ("CURRENT_EQUITY","FIXED_INITIAL"):
                methods,rr,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,rr,yahoo)
                dest=target/f"{reg}-{bps}-{mode}";z=ns["replay"](tape,bars,bps,mode,dest,stock)
                old=next(v for v in baseline["results"] if v["regime"]==reg and v["bps"]==bps and v["mode"]==mode)
                with gzip.open(dest/"decisions.jsonl.gz","rt",encoding="utf8") as f:dec=[json.loads(l) for l in f if l.strip()]
                with gzip.open(dest/"trades.jsonl.gz","rt",encoding="utf8") as f:tr=[json.loads(l) for l in f if l.strip()]
                qa_tr=[x for x in tr if x["id"] in ids];qa_dec=[x for x in dec if x["id"] in ids]
                z.update(controlFinalEquity=old["finalEquity"],controlMaxDd=old["maxDd"],qaon7Closed=len(qa_tr),qaon7Wins=sum(x["netPnl"]>0 for x in qa_tr),qaon7NetPnl=sum(x["netPnl"] for x in qa_tr),qaon7Admissions=dict(collections.Counter(x["reason"] for x in qa_dec)),candidateTapeSha256=sha(raw2))
                report["results"].append(z);print(reg,bps,mode,z["finalEquity"],z["maxDd"],z["qaon7Closed"],z["qaon7Wins"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]),tuple(sys.argv[3:]) or REGIMES)
