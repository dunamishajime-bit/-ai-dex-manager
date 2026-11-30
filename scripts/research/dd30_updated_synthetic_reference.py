"""Re-run the aligned seven-runner synthetic matrix with only the recovered V4 delta."""
import gzip,hashlib,inspect,json,math,pathlib,sys,collections
import numpy as np
import stable4_t15_seven_basis_stress as seven
from stable4_t16_annual_handoff_audit import START,END,M,sha
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE")
def update(reg,x,bars,shared,m,out):
    case=pathlib.Path.home()/"disdex-dd30-updated-synthetic-20261130"/reg
    raw=(case/"exits/T03-independent-model-exits.json.gz").read_bytes()
    models=json.loads(gzip.decompress(raw))["models"]
    rec=json.loads((case/"receipt.json").read_bytes())
    assert len(models)==rec["deltaCount"]==rec["newCount"] and rec["remainingErrors"]==0
    old={z["id"]:z for z in x["candidates"]}
    assert len(old)==len(x["candidates"])
    bysym={r["path"].split("/")[-1].removesuffix(".json.gz")+"USDT":r for r in m["results"] if r["case"]==reg}
    pins={}
    for model in models:
        c=model["candidate"];sym=c["symbol"];t=model["entryTs"];ep=model["entryPrice"];xt=model["exitTs"];xp=model["exitPrice"]
        assert model["key"] not in old and not model["funding"]
        p=next(z for z in bysym[sym]["series"] if z["venue"]=="ASTER" and z["interval"]=="5m")
        f=shared/p["path"];assert sha(f.read_bytes())==p["sha256"];pins[p["path"]]=p["sha256"]
        if sym not in bars:bars[sym]=np.load(f,allow_pickle=False)
        d=bars[sym];base=m["dataStart"]
        assert d.shape==(108000,10) and int(d[0,0])==base
        assert START<=t<END
        if ep is not None:assert math.isclose(ep,float(d[(t-base)//M,1]),rel_tol=1e-12)
        assert ep is None or (xt is not None and t<xt<END and xp>0) or model["reason"]=="PERIOD_END_OPEN"
        z=dict(id=model["key"],runner="V4",symbol=sym,side=c["effectiveSide"],route=c["route"],family=c["family"],rank=c["rank"],entryTs=t,requestedGross=c["requestedGross"],entryFilter=None if ep is not None else model["reason"],entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason=model["reason"],fundingEvents=[])
        x["candidates"].append(z)
    assert len({z["id"] for z in x["candidates"]})==len(old)+len(models)
    assert all(z==old[z["id"]] for z in x["candidates"] if z["id"] in old)
    b=gzip.compress(json.dumps(x,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    (out/"updated-candidate-tape.json.gz").write_bytes(b)
    result=dict(regime=reg,deltaCount=len(models),priorCount=len(old),updatedCount=len(x["candidates"]),counts=dict(collections.Counter(z["runner"] for z in x["candidates"])),modelSha256=sha(raw),updatedTapeSha256=sha(b),marketPins=pins,orderAuthority=False)
    (out/"updated-receipt.json").write_text(json.dumps(result,indent=2)+"\n")
    print("UPDATED_SYNTHETIC",reg,result["counts"],flush=True)
    return result
def main(reg,out):
    s=inspect.getsource(seven.run)
    a='    a,r,ip=p.load_case(shared,m,reg);overlay=p.make_overlay(a,reg)'
    assert s.count(a)==1
    s=s.replace(a,'    delta=update(reg,x,bars,shared,m,out)\n'+a)
    a='summary["results"].append(result);print('
    assert s.count(a)==1
    s=s.replace(a,'summary["updatedCandidateReceipt"]=delta;summary["results"].append(result);print(')
    a='    (out/"summary.json").write_bytes('
    # preserve original report; final write after all four arms
    ns=dict(vars(seven));ns["update"]=update
    exec(compile(s,"<updated_synthetic>","exec"),ns);ns["run"](reg,out)
if __name__=="__main__":main(sys.argv[1],pathlib.Path(sys.argv[2]))
