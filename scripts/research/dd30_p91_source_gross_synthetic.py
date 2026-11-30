"""Separate source-gross sensitivity for all six aligned synthetic regimes."""
import pathlib,json,gzip,sys,collections
import numpy as np
import dd30_p91_source_gross_annual as restore
import stable4_t15_seven_basis_stress as seven
from stable4_t16_annual_handoff_audit import sha,START,END,M
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE")
DOC=restore.DOC
def run(out):
    out.mkdir(exist_ok=False)
    p,peerhash=seven.peer()
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
    mb=(shared/"aligned-manifest.json").read_bytes();manifest=json.loads(mb)
    report=dict(schema="dd30-p91-source-gross-synthetic/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,commonManifestSha256=sha(mb),regimes={},results=[],limitations=["Source gross only versus frozen strict 1x control. Same aligned seed, synthetic V52 proxy, no actual venue execution, no preemption or pending."])
    expected=dict(BULL=5,BEAR=11,BULL_PULLBACK=11,RANGE=11,REVERSAL=13,SQUEEZE=4)
    matrix=json.loads((DOC/"updated-synthetic/matrix.json").read_bytes())
    for reg in REGIMES:
        target=out/reg;target.mkdir()
        original=DOC/"updated-synthetic"/reg/"joint"
        raw=(original/"updated-candidate-tape.json.gz").read_bytes()
        receipt=json.loads((original/"updated-receipt.json").read_bytes())
        assert sha(raw)==receipt["updatedTapeSha256"]
        tape=json.loads(gzip.decompress(raw))
        source=(shared.parent/"p91-common-replay-v1"/reg/"T04-candidates-and-exits.json.gz").read_bytes()
        pa=json.loads((pathlib.Path("docs/research/gpt03-data-infrastructure")/f"p91-common-{reg}-audit.json").read_bytes())
        assert sha(source)==next(f["sha256"] for f in pa["files"] if f["name"]=="T04-candidates-and-exits.json.gz")
        changes=restore.correct(tape,source,True);assert len(changes)==expected[reg]
        b=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0)
        (target/"candidate-tape.json.gz").write_bytes(b)
        prior=json.loads(pathlib.Path(f"docs/research/STABLE4_T15_COMMON_SIX_{reg}_WALLET_20261130.json").read_bytes())
        assert sha(mb)==prior["inputPins"]["gpt03/docs/research/gpt03-data-infrastructure/synthetic-gpt01-gpt02-aligned-manifest.json"]
        bars={}
        for f,h in {**prior["marketPins"],**receipt["marketPins"]}.items():
            path=shared/f;assert sha(path.read_bytes())==h
            bars[f.split("/")[-2]]=np.load(path,allow_pickle=False)
        a,r,ip=p.load_case(shared,manifest,reg);overlay=p.make_overlay(a,reg)
        ns=dict(vars(seven.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
        exec(compile(seven.source(),"<p91_source_gross_synthetic>","exec"),ns)
        report["regimes"][reg]=dict(changes=changes,sourceSha256=sha(source),controlTapeSha256=sha(raw),candidateTapeSha256=sha(b))
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                methods,risk,yahoo=p.load_methods();stock=seven.Stock(p,a,r,overlay,methods,risk,yahoo)
                z=ns["replay"](tape,bars,bps,mode,target/f"{reg}-{bps}-{mode}",stock)
                ctl=next(w for w in matrix["results"] if w["regime"]==reg and w["bps"]==bps and w["mode"]==mode)
                z["controlFinalEquity"]=ctl["finalEquity"];z["controlMaxDd"]=ctl["maxDd"]
                report["results"].append(z)
                print(reg,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(pathlib.Path(sys.argv[1]))
