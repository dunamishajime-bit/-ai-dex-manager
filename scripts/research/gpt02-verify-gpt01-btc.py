"""Recreate the exact GPT01 BTC gzip input and compare its published digest."""
import ast,hashlib,json,math,sys,gzip,io
from pathlib import Path
import numpy as np
expected={"BULL":"17f074cd0243d48cb5e0ecf7ba245b9e4bb64ac3fa80df03ee923cb45979c42d","BULL_PULLBACK":"3538b1893fa1ebb311ec19eda69c25f1a9eed0b3d7c487d49589ca87a8c90380","BEAR":"ab0ad5eee446f238bfa08e970c4e18f8e9a1d20d55acf82d6e9f927437af65c0","RANGE":"f9340a2f10e2e916236dca443740a7c22b8c271cd0f69854d17449a23252b606","SQUEEZE":"d26af319f36e2758164d5ca08c0fb600387b1a55a52c61434c15fd27d1da41c6","REVERSAL":"e47b54d487ce2fbb20ec00c0b68c3f7bb58f61c22d672dbe0b46b3fe066d6d8b"}
src,root,out=map(Path,sys.argv[1:4])
def sha(x):return hashlib.sha256(x).hexdigest()
raw=src.read_bytes();assert sha(raw)=="f39d036c612921a8e4e3b3358ea49c75cca0e53f8bb45f9fbb5789cfe3a94dbe"
nodes=[n for n in ast.parse(raw.decode("utf-8-sig")).body if isinstance(n,ast.FunctionDef) and n.name=="market"]
assert len(nodes)==1
# BTC is the first RNG consumer after the common market draw; later symbols cannot affect it.
env={"np":np,"math":math,"N":375*288,"SYMS":["BTC"]};exec(compile(ast.Module(body=nodes,type_ignores=[]),"<frozen>","exec"),env)
rows=[]
for reg,pin in expected.items():
    hs,ms,af,bf=env["market"](reg,202611272401)
    h=np.c_[hs["BTC"],af["BTC"][:,1]];b=np.c_[hs["BTC"][:,:4],bf["BTC"]]
    start=1759276800000-10*86400000
    obj={"startH":start,"startM":start,"h":h.tolist(),"m":ms["BTC"].tolist(),"bin":b.tolist()}
    buf=io.BytesIO()
    with gzip.GzipFile(filename="BTC.json.gz",fileobj=buf,mode="wb",mtime=0) as f:f.write(json.dumps(obj,separators=(",",":"),allow_nan=False).encode())
    actual=sha(buf.getvalue())
    aligned=json.loads((root/(reg+".json")).read_text())
    assert np.array_equal(np.array(aligned["m"]["BTCUSDT"]),ms["BTC"]) and np.array_equal(np.array(aligned["h"]["BTCUSDT"]),hs["BTC"])
    rows.append({"regime":reg,"publishedGpt01GzipSha256":pin,"regeneratedGzipSha256":actual,"publishedBytesMatch":pin==actual,"alignedArrayMatch":True})
    print(reg,pin==actual,flush=True)
out.write_text(json.dumps({"gpt01Commit":"453fa3a475e5b6914b6170185cbc782639d3c97f","numpyVersion":np.__version__,"rows":rows,"publishedMatchCount":sum(x["publishedBytesMatch"] for x in rows),"orderAuthority":False},indent=2),encoding="utf-8")
