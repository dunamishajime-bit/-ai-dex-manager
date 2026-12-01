"""Updated annual joint reference replay. No strategy adoption or venue authority."""
import pathlib,json,gzip,math,collections,sys,subprocess
import numpy as np
import stable4_t14_annual_q102_mixed_strict as strict
import stable4_t14_annual_q102_overdue_joint as overdue
from stable4_t16_annual_handoff_audit import git,sha,START,END,M
joint=strict.joint
REF="2e15f95b0951748f0b1ae48c95c8be1303233014"
P="docs/research/stable4-dd30-gpt01/"
def update(tape,bars,shared,delta,receipt,out):
    original=list(tape["candidates"])
    old={c["id"]:c for c in original}
    assert len(old)==2886
    raw=git("show",REF+":"+P+"p91-single-gap/T04-candidates-and-exits.json.gz")
    p91=json.loads(gzip.decompress(raw))
    assert len(p91["models"])==80 and not p91["orderAuthority"]
    vm=json.loads(gzip.decompress(delta.read_bytes()))
    assert len(vm["models"])==18 and not vm["orderAuthority"]
    mraw=(shared/"public-v4/data-manifest.json").read_bytes()
    mm={o["path"]:o for g in json.loads(mraw)["groups"] for o in g["outputs"]}
    fraw=(shared/"public-funding-reference/reference-manifest.json").read_bytes()
    fm={o["path"]:o for o in json.loads(fraw)["fundingSeries"]}
    orig=json.loads((strict.D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json").read_bytes())
    assert sha(mraw)==orig["marketManifestSha256"] and sha(fraw)==orig["fundingManifestSha256"]
    fp={};mp={};rates={}
    def at(t):return (t-START)//M+1
    def load(sym):
        key=("ASTER",sym);rel=f"ASTER/{sym}/5m.jsonl.gz"
        b=(shared/"public-v4"/rel).read_bytes();assert sha(b)==mm[rel]["sha256"]
        mp[rel]=sha(b)
        if key not in bars:
            a=np.full(((END-START)//M+1,6),np.nan)
            for z in map(json.loads,gzip.decompress(b).splitlines()):
                t=int(z[0])
                if START-M<=t<END:a[at(t)]=z[:6]
            bars[key]=a
        if sym not in rates:
            rel=f"ASTER/{sym}/funding.jsonl.gz"
            b=(shared/"public-funding-reference"/rel).read_bytes()
            assert sha(b)==fm[rel]["sha256"] and fm[rel]["rows"]>0
            fp[rel]=sha(b)
            rates[sym]=[(int(z[0]),float(z[1])) for z in map(json.loads,gzip.decompress(b).splitlines())]
        return bars[key]
    def events(sym,t,xt,sg):
        a=load(sym)
        assert t<xt<END
        assert np.all(np.isfinite(a[at(t):at(xt-M)+1,4]))
        ev=[]
        for ft,rate in rates[sym]:
            if t<ft<xt:
                mark=float(a[at(ft//M*M-M),4])
                assert math.isfinite(mark) and mark>0
                ev.append(dict(atMs=((ft+M-1)//M)*M,sourceTs=ft,rate=rate,markProxy=mark,cashflowPerUnit=-sg*rate*mark))
        return ev
    vnew={};pnew={}
    for m in vm["models"]:
        c=m["candidate"];t=m["entryTs"];sym=c["symbol"];route=c["route"];side=c["effectiveSide"];sg=1 if side=="LONG" else -1
        ep,xt,xp=m["entryPrice"],m["exitTs"],m["exitPrice"];assert ep>0 and xp>0
        a=load(sym);assert math.isclose(ep,a[at(t),1],rel_tol=1e-10)
        k=f"V4:{sym}:{route}:{t}"
        vnew[k]=dict(id=k,runner="V4",symbol=sym,side=side,route=route,rank=c["rank"],family=c["family"],entryTs=t,requestedGross=c["requestedGross"],entryFilter=None,entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason=m["reason"],fundingEvents=events(sym,t,xt,sg),partialExits=[],cooldownUntilTs=0,hardStop=False)
    overlap=set(vnew)&set(old)
    assert len(overlap)==1 and all(old[k]["entryFilter"]=="LATE_OBSERVATION_BLOCK" for k in overlap)
    for m in p91["models"]:
        c=m["review"];t=m["entryTs"];sym=c["symbol"];route=c["route"];sg=c["side"];side="LONG" if sg==1 else "SHORT"
        assert m["status"]=="MODELED_EXIT_NOT_FILL"
        ep=m["entryPrice"];parts=m["exits"];xt=parts[-1]["ts"];xp=parts[-1]["price"]
        k=f"PENGU:{sym}:{route}:{t}"
        if k in old:
            prev=old[k]
            assert prev["entryPrice"]==ep and prev["exitTs"]==xt and prev["exitPrice"]==xp and prev["partialExits"]==parts and prev["cooldownUntilTs"]==m["cooldownUntilTs"] and prev["hardStop"]==m["hardStop"],k
            pnew[k]=prev
            continue
        a=load(sym);assert math.isclose(ep,a[at(t),1],rel_tol=1e-10)
        pnew[k]=dict(id=k,runner="PENGU",symbol=sym,side=side,route=route,rank=999,family="PENGU",entryTs=t,requestedGross=1.,entryFilter=None,entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason=parts[-1]["reason"],fundingEvents=events(sym,t,xt,sg),partialExits=parts,cooldownUntilTs=m["cooldownUntilTs"],hardStop=m["hardStop"])
    assert len(pnew)==80 and len(set(pnew)&set(old))==76
    new={k:v for k,v in old.items() if k not in overlap and v["runner"]!="PENGU"}
    new.update(vnew);new.update(pnew)
    assert len(new)==2907 and collections.Counter(c["runner"] for c in new.values())==dict(V4=1481,PENGU=80,Q102=459,IDLE=849,HYPE=27,FET=11)
    assert all(new[k]==v for k,v in old.items() if k not in overlap)
    tape["candidates"]=list(new.values())
    b=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    (out/"updated-candidate-tape.json.gz").write_bytes(b)
    rec=dict(schema="dd30-updated-annual-union/v1",baseReceipt=receipt,deltaSha256=sha(delta.read_bytes()),p91Sha256=sha(raw),updatedTapeSha256=sha(b),counts=dict(collections.Counter(c["runner"] for c in new.values())),oldCount=2886,newCount=2907,replacedLateV4=list(overlap),newV4=sorted(set(vnew)-set(old)),newP91=sorted(set(pnew)-set(old)),marketPins=mp,fundingPins=fp,orderAuthority=False)
    (out/"updated-receipt.json").write_text(json.dumps(rec,indent=2)+"\n",encoding="utf-8")
    print("UPDATED",rec["counts"],flush=True)
    return tape,bars,rec
def main(out,delta):
    out.mkdir(exist_ok=False)
    shared,p,a,r,vol,ages,overlay,pins=joint.inputs()
    report=dict(schema="dd30-updated-annual-reference/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,period=[START,END],stockPins=pins,results=[],limits=["V52 Yahoo reference proxy; HYPE fixed 1.5x cap sensitivity, not approved allocation; Q102 strict and overdue separately; IDLE history gaps; modeled public funding and fills only. No production deployment."])
    for label,prepare in [("STRICT",strict.prepare),("OVERDUE_SENSITIVITY",overdue.prepare)]:
        case=out/label;case.mkdir()
        tape,bars,receipt=prepare(shared,case)
        tape,bars,rec=update(tape,bars,shared,delta,receipt,case)
        ns=dict(vars(joint.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
        exec(compile(strict.source(),"<updated_joint>","exec"),ns)
        Stock=joint.stock_type()
        for variant in ("PROXY","PRIOR_VOLUME"):
            for bps in (10,30):
                for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                    methods,risk,yahoo=p.load_methods()
                    stock=Stock(p,a,r,overlay,methods,risk,yahoo)
                    stock.priorVolume=(lambda sym,t:(t-START)//M>0 and vol[sym][(t-START)//M-1]>0) if variant=="PRIOR_VOLUME" else None
                    z=ns["replay"](tape,bars,bps,mode,case/f"{variant}-{bps}-{mode}",stock)
                    z.update(variant=variant,exitPolicy=label,updatedTapeSha256=rec["updatedTapeSha256"])
                    report["results"].append(z)
                    print(label,variant,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],flush=True)
                    (out/"summary.json").write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf-8")
if __name__=="__main__":main(pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]))
