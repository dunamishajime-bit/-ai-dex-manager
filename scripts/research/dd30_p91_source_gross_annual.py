"""Restore P91 source gross without changing candidate/exit or strict-1x control."""
import collections,gzip,json,pathlib,sys,math
import dd30_updated_annual_reference as u
from stable4_t16_annual_handoff_audit import git,sha,START,END,M
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
REF="2e15f95b0951748f0b1ae48c95c8be1303233014"
P="docs/research/stable4-dd30-gpt01/p91-single-gap/T04-candidates-and-exits.json.gz"
def correct(tape,raw,synthetic=False):
    source=json.loads(gzip.decompress(raw))
    assert not source["orderAuthority"]
    m={(z["review"]["symbol"],z["review"]["route"],z["entryTs"]):z for z in source["models"]}
    assert len(m)==len(source["models"])
    seen=set();changes=[]
    for c in tape["candidates"]:
        if c["runner"]!="PENGU":continue
        k=(c["symbol"],c["route"],c["entryTs"]);z=m[k];assert k not in seen;seen.add(k)
        assert c["requestedGross"]==1. and c["entryPrice"]==z["entryPrice"] and c["partialExits"]==z["exits"],k
        g=z["review"]["gross"]
        assert (c["route"]=="SHORT_V20" and g in (.5,.75)) or (c["route"]!="SHORT_V20" and g==1),k
        if g!=1:
            changes.append(dict(id=c["id"],before=1.,after=g))
            c["requestedGross"]=g
    assert seen==set(m)
    return changes
def run(out):
    out.mkdir(exist_ok=False)
    root=DOC/"q102-public-deadline-evidence/joint"
    raw=(root/"first-trade-tape.json.gz").read_bytes()
    old=json.loads((root/"summary.json").read_bytes());assert sha(raw)==old["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(raw));source=git("show",REF+":"+P)
    changes=correct(tape,source);assert len(changes)==4
    b=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    (out/"candidate-tape.json.gz").write_bytes(b)
    # Reconstruct only market inputs from pinned original preparation.
    shared,p,a,r,vol,ages,overlay,pins=u.joint.inputs()
    tmp=out/"market-input";tmp.mkdir()
    base,bars,receipt=u.overdue.prepare(shared,tmp)
    # All extra symbols already available in base or pinned V4/P91 public tape.
    delta=DOC/"updated-annual"/"v4-supplemental-exits.json.gz"
    if not delta.exists():
        delta=pathlib.Path.home()/"disdex-dd30-v4-updated-union-20261130/exits/T03-independent-model-exits.json.gz"
    base,bars,rec=u.update(base,bars,shared,delta,receipt,tmp)
    assert {c["id"] for c in base["candidates"]}=={c["id"] for c in tape["candidates"]}
    ns=dict(vars(u.joint.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(u.strict.source(),"<p91_source_gross_joint>","exec"),ns)
    Stock=u.joint.stock_type()
    report=dict(schema="dd30-p91-source-gross-annual/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,sourceRef=REF,sourceSha256=sha(source),controlTapeSha256=sha(raw),candidateTapeSha256=sha(b),changes=changes,results=[],limitations=["Source quantity restoration only; intentional strict 1x execution-contract diagnostic remains separate. Q102 first-public-trade proxy, Yahoo V52, HYPE 1.5x research allocation, IDLE gaps, no preemption/pending and modeled funding. Not venue fill proof."])
    for variant in ("PROXY","PRIOR_VOLUME"):
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                methods,risk,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,risk,yahoo)
                stock.priorVolume=(lambda sym,t:(t-START)//M>0 and vol[sym][(t-START)//M-1]>0) if variant=="PRIOR_VOLUME" else None
                z=ns["replay"](tape,bars,bps,mode,out/f"{variant}-{bps}-{mode}",stock);z["variant"]=variant
                ctl=next(w for w in old["results"] if w["variant"]==variant and w["bps"]==bps and w["mode"]==mode)
                z["controlFinalEquity"]=ctl["finalEquity"];z["controlMaxDd"]=ctl["maxDd"]
                report["results"].append(z)
                print(variant,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(pathlib.Path(sys.argv[1]))
