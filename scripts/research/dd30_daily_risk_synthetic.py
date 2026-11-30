"""Repeat six synthetic cases with restored SharedRisk and margin-capital proxy."""
import inspect,json,gzip,pathlib,sys
import numpy as np
import dd30_shared_daily_replay as risk
import stable4_t15_seven_basis_stress as seven
from stable4_t16_annual_handoff_audit import sha
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE")
def run(out):
    out.mkdir(exist_ok=False)
    root=DOC/"p91-source-gross/synthetic";ctl=json.loads((root/"summary.json").read_bytes())
    p,peerhash=seven.peer()
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
    mb=(shared/"aligned-manifest.json").read_bytes();manifest=json.loads(mb);assert sha(mb)==ctl["commonManifestSha256"]
    report=dict(schema="dd30-shared-risk-synthetic/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,commonManifestSha256=sha(mb),results=[],limitations=["Same synthetic seeds and source-gross tape. Shared crypto daily risk and PENGU/Q102 modeled flatten; V52 margin-capital proxy (not verified configuration), own daily flatten and shared entry hold; previous completed mark proxy. No H48 priority preemption. All other lifecycle limitations unchanged."])
    ns=dict(vars(seven.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])};ns["SharedDaily"]=risk.SharedDaily
    exec(compile(risk.patch_source(seven.source()),"<risk_synthetic>","exec"),ns)
    sn=dict(vars(seven));exec(compile(risk.stock_source(inspect.getsource(seven.Stock),True),"<risk_stock_synthetic>","exec"),sn);Stock=sn["Stock"]
    for reg in REGIMES:
        target=out/reg;target.mkdir()
        raw=(root/reg/"candidate-tape.json.gz").read_bytes();assert sha(raw)==ctl["regimes"][reg]["candidateTapeSha256"]
        tape=json.loads(gzip.decompress(raw))
        rec=json.loads((DOC/"updated-synthetic"/reg/"joint/updated-receipt.json").read_bytes())
        prior=json.loads(pathlib.Path(f"docs/research/STABLE4_T15_COMMON_SIX_{reg}_WALLET_20261130.json").read_bytes())
        assert sha(mb)==prior["inputPins"]["gpt03/docs/research/gpt03-data-infrastructure/synthetic-gpt01-gpt02-aligned-manifest.json"]
        bars={}
        for f,h in {**prior["marketPins"],**rec["marketPins"]}.items():
            path=shared/f;assert sha(path.read_bytes())==h;bars[f.split("/")[-2]]=np.load(path,allow_pickle=False)
        a,r,ip=p.load_case(shared,manifest,reg);overlay=p.make_overlay(a,reg)
        for bps in (30,10):
            for mode in ("CURRENT_EQUITY","FIXED_INITIAL"):
                methods,rr,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,rr,yahoo)
                z=ns["replay"](tape,bars,bps,mode,target/f"{reg}-{bps}-{mode}",stock)
                old=next(v for v in ctl["results"] if v["regime"]==reg and v["bps"]==bps and v["mode"]==mode)
                z.update(controlFinalEquity=old["finalEquity"],controlMaxDd=old["maxDd"],candidateTapeSha256=sha(raw))
                report["results"].append(z);print(reg,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["sharedRiskTrips"],z["sharedRiskFlattens"],z["stockDailyTrips"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(pathlib.Path(sys.argv[1]))
