"""Read-only lineage comparison; never admits archived rows into the current runner."""
import csv,collections,gzip,hashlib,json,math,pathlib,sys,subprocess
D=pathlib.Path("docs/research/stable4-dd30-integration")
H=3600000; M=300000
def sha(b):return hashlib.sha256(b).hexdigest()
def route(x):
    r=x["route"]
    if r.startswith("Q102_AVAX_ONLINE"):return r
    if r.startswith("HIGH_VOL"):return "HIGH_VOL"
    if "|" in r:return r.split("|",1)[1]
    if ":" in r:return r.split(":",1)[1]
    return r
def key(x,old):
    t=x["entryTs"]
    if x["runner"]=="Q102":
        assert t%H==(0 if old else M),(x["id"],t)
        t=t//H*H
    return x["runner"],x["symbol"],route(x),t
def read(p):return json.loads(gzip.decompress(p.read_bytes()))
def main():
    out=D/"q102-r21-original-lineage";out.mkdir(exist_ok=False)
    source=pathlib.Path.home()/"disdex-dd30-original-q102-r21-20261201/original-tape.json.gz"
    raw=source.read_bytes();old=read(source)
    p=D/"p91-source-gross/annual/candidate-tape.json.gz";cur=read(p)["candidates"]
    assert sha(p.read_bytes())==json.loads((D/"p91-source-gross/annual/summary.json").read_bytes())["candidateTapeSha256"]
    cur=[x for x in cur if x["runner"]=="Q102" or x["route"].startswith("R21_")]
    report=dict(schema="dd30-original-lineage/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,originalTapeSha256=sha(raw),currentTapeSha256=sha(p.read_bytes()),runners={})
    for runner in ("V4","Q102"):
        a=[x for x in old if x["runner"]==runner];b=[x for x in cur if x["runner"]==runner]
        aa={key(x,True):x for x in a};bb={key(x,False):x for x in b}
        assert len(aa)==len(a) and len(bb)==len(b)
        common=set(aa)&set(bb);missing=set(aa)-set(bb);extra=set(bb)-set(aa)
        diff=[]
        for k in sorted(common):
            x,y=aa[k],bb[k]
            diff.append(dict(key=k,oldId=x["id"],newId=y["id"],sameSide=x["side"]==y["side"],sameGross=math.isclose(x["gross"],y["requestedGross"]),oldGross=x["gross"],newGross=y["requestedGross"],oldEntry=x["model"].get("entryPrice"),newEntry=y.get("entryPrice"),oldExit=x["model"].get("exitTs"),newExit=y.get("exitTs"),oldExitPrice=x["model"].get("exitPrice"),newExitPrice=y.get("exitPrice"),oldExitReason=x["model"].get("exitReason"),newExitReason=y.get("exitReason"),filter=y.get("entryFilter")))
        report["runners"][runner]=dict(old=len(a),current=len(b),matched=len(common),oldOnly=len(missing),currentOnly=len(extra),sameSide=sum(x["sameSide"] for x in diff),sameGross=sum(x["sameGross"] for x in diff),matchedDetail=diff,oldOnlyRows=[aa[k] for k in sorted(missing)],currentOnlyRows=[bb[k] for k in sorted(extra)],oldOnlyRoutes=dict(collections.Counter(route(aa[k]) for k in missing)),currentOnlyRoutes=dict(collections.Counter(route(bb[k]) for k in extra)))
    r=report["runners"]["V4"];assert r["matched"]==378 and r["oldOnly"]==0 and r["currentOnly"]==12
    assert r["sameGross"]==r["sameSide"]==378
    q=report["runners"]["Q102"];assert q["oldOnlyRoutes"]["Q102_AVAX_ONLINE_KNN_STOP5_TP3_Q01365"]==54
    knn=pathlib.Path(r"C:\tmp\disdex-bt-20251001-20261001\DIRECTION_RESEARCH_20261109\q102_avax_qaon7_local_jitter_v1_20261113.json")
    kraw=knn.read_bytes();k=json.loads(kraw)
    z=next(x for x in k["grid"] if abs(float(x["threshold"])-.013)<1e-12 and abs(float(x["agree"])-.65)<1e-12)
    assert len(z["targetRows"])==54
    report["onlineArchive"]={"sha256":sha(kraw),"threshold":.013,"agreement":.65,"targetRows":54,"gross":.75,"pre30":z["PRE30"],"target30":z["TARGET30"],"forward30":z["FORWARD30"],"status":"ARCHIVED_MODEL_ONLY_NATIVE_IMPLEMENTATION_NOT_FOUND_IN_CURRENT_LIB_CONFIG_SCRIPTS"}
    report["limits"]=["Clock comparison aligns Q102 H1 decision, not fill timestamp; current M5 entry and archive H1 entry differ. Identity match does not certify price/exit or data coverage.","R21 12 additional rows retained by causal source, including late-period exits not observable. Do not remove solely to match frozen archive.","Q102 archived selection includes additional offline Online KNN branch and route filters. Do not inject frozen target rows as a live signal source or silently restore old filters without adoption evidence.","No H48 exit authority changes."]
    (out/"original-tape.json.gz").write_bytes(raw)
    (out/"comparison.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
    for r,v in report["runners"].items():print(r,{k:v[k] for k in ("old","current","matched","oldOnly","currentOnly","sameSide","sameGross")},v["oldOnlyRoutes"],flush=True)
    print("R21_EXTRA",[(x["route"],x["symbol"],x["entryTs"],x.get("entryFilter"),x.get("exitReason")) for x in report["runners"]["V4"]["currentOnlyRows"]],flush=True)
if __name__=="__main__":main()
