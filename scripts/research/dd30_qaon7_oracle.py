"""Generate a hash-pinned independent QAON7 oracle for the restored TS module."""
import gzip,json,pathlib,hashlib,sys
ROOT=pathlib.Path(r"C:\tmp\disdex-bt-20251001-20261001")
DOC=pathlib.Path("docs/research/stable4-dd30-integration/q102-r21-original-lineage")
def sha(b):return hashlib.sha256(b).hexdigest()
def main(out):
    out.mkdir(exist_ok=False)
    receipt=json.loads((DOC/"qaon7-reproduction.json").read_bytes())
    for p,h in receipt["inputPins"].items():
        assert sha((ROOT/p).read_bytes())==h,p
    src=(ROOT/"q102_avax_qaon7_local_jitter_v1_20261113.py").read_bytes()
    assert sha(src)==receipt["sourceSha256"]
    code=src.decode("utf-8-sig").replace("\r\n","\n").split("rs=rows();pp=predictions(rs);grid=[]")[0]
    ns={"__name__":"qaon7_independent_oracle"};exec(compile(code,"<archive>","exec"),ns)
    rs=ns["rows"]();pp=ns["predictions"](rs)
    selected=ns["select"](rs,pp,*ns["TARGET"],.013,.65);assert len(selected)==54
    payload=dict(avax=ns["load_h1"]("AVAXUSDT"),btc=ns["load_h1"]("BTCUSDT"),m5=sorted([t,*v] for t,v in ns["m5"]().items()),oracle=[dict(entryTs=x["entryTs"],features=x["f"],prediction=p) for x,p in zip(rs,pp)],selected=selected,period=list(ns["TARGET"]),sourceSha256=sha(src),inputPins=receipt["inputPins"])
    b=gzip.compress(json.dumps(payload,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    (out/"oracle.json.gz").write_bytes(b)
    print("ORACLE",len(rs),len(selected),sha(b),flush=True)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
