"""Compare GPT02 8-sym artificial market to GPT03 aligned 38-sym public synthetic tape.
No production imports or trading; only reads manifest-pinned arrays.
"""
import hashlib,json,sys,gzip
from pathlib import Path
import numpy as np
shared,own,out=map(Path,sys.argv[1:4])
manifest=shared/"aligned-manifest.json"
raw=manifest.read_bytes();m=json.loads(raw)
assert (m["start"],m["end"],m["dataStart"])==(1759276800000,1790812800000,1758412800000)
assert m["orderAuthority"] is False
assert m["fundingPolicy"]=="SYNTHETIC_NO_FUNDING_BY_DESIGN"
pins={a["path"]:a for r in m["results"] for a in r["series"]}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
syms="BTC TAO TIA DOT JUP RENDER FET HYPE".split()
rows=[]
for regime in m["regimes"]:
    p=own/(regime+".json");o=json.loads(p.read_text(encoding="utf8"))
    row={"regime":regime,"symbols":[]}
    for s in syms:
        sym=s+"USDT";c={"symbol":sym}
        for tf,key in [("5m","m"),("1h","h")]:
            rel=f"{regime}-202611272401/arrays/ASTER/{sym}/{tf}.npy";p=shared/rel
            assert sha(p)==pins[rel]["sha256"]
            a=np.load(p,allow_pickle=False);b=np.asarray(o[key][sym],dtype=float)
            assert a.shape[0]==b.shape[0]
            match=np.array_equal(a[:,1:6],b)
            c[tf]={"match":bool(match),"differentRowsByField":np.count_nonzero(a[:,1:6]!=b,axis=0).tolist(),"maxAbsoluteByField":np.max(np.abs(a[:,1:6]-b),axis=0).tolist(),"maxRelativeByField":np.max(np.abs(a[:,1:6]-b)/np.maximum(np.abs(b),1e-300),axis=0).tolist(),"differentRows":int(np.count_nonzero(np.any(a[:,1:6]!=b,axis=1))),"sha256":pins[rel]["sha256"],"rows":len(a)}
        rel_json=f"{regime}-202611272401/{s}.json.gz"
        meta=next(r for r in m["results"] if r["path"]==rel_json)
        g=shared/rel_json;assert sha(g)==meta["sha256"]
        j=json.loads(gzip.decompress(g.read_bytes()))
        c["legacyJson"]={"sha256":meta["sha256"],"h1Exact":bool(np.array_equal(np.asarray(j["h"])[:,:5],np.asarray(o["h"][sym]))),"m5Exact":bool(np.array_equal(np.asarray(j["m"]),np.asarray(o["m"][sym])))}
        row["symbols"].append(c)
    rows.append(row);print(regime,[(x["symbol"],x["5m"]["match"],x["1h"]["match"]) for x in row["symbols"]],flush=True)
out.write_text(json.dumps({"schema":"gpt02-shared-artificial-compare/v1","orderAuthority":False,"sharedManifestSha256":hashlib.sha256(raw).hexdigest(),"rows":rows,"matchedSeries":sum(x[tf]["match"] for r in rows for x in r["symbols"] for tf in ("5m","1h")),"seriesCount":len(rows)*len(syms)*2},indent=2),encoding="utf8")
