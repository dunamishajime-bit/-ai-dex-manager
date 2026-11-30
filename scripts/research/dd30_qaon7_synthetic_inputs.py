"""Prepare synthetic data from pinned arrays; run restored TS kernel."""
import pathlib,json,gzip,hashlib,subprocess,sys,os
import numpy as np
HOME=pathlib.Path.home();SHARED=HOME/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
REGIMES=("BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE")
def sha(b):return hashlib.sha256(b).hexdigest()
def main(out):
    out.mkdir(exist_ok=False)
    mb=(SHARED/"aligned-manifest.json").read_bytes();m=json.loads(mb)
    assert sha(mb)==json.loads((DOC/"p91-source-gross/synthetic/summary.json").read_bytes())["commonManifestSha256"]
    pins={s["path"]:s["sha256"] for z in m["results"] for s in z["series"]}
    env=dict(os.environ);env["NODE_PATH"]=str(HOME/"disdex-stable4-dd30-gpt01-core-runners/node_modules")
    tsx=pathlib.Path(env["NODE_PATH"])/".bin/tsx.cmd"
    for reg in REGIMES:
        d=out/reg;d.mkdir()
        z=dict(regime=reg,manifestSha256=sha(mb),dataStart=m["dataStart"],start=m["start"],end=m["end"],inputPins={})
        for k,sym,iv,step in (("avax","AVAXUSDT","1h",3600000),("btc","BTCUSDT","1h",3600000),("m5","AVAXUSDT","5m",300000)):
            rel=next(p for p in pins if p.startswith(reg+"-") and p.endswith(f"/ASTER/{sym}/{iv}.npy"))
            b=(SHARED/rel).read_bytes();assert sha(b)==pins[rel]
            a=np.load(SHARED/rel,allow_pickle=False);assert np.all(a[:,0]==np.arange(m["dataStart"],m["end"],step));assert np.all(np.isfinite(a[:,:6]))
            assert np.all(a[:,6]==a[:,0]+step-1)
            z["inputPins"][rel]=sha(b);z[k]=a[:,:6].tolist()
        f=d/"input.json.gz";f.write_bytes(gzip.compress(json.dumps(z,separators=(",",":"),allow_nan=False).encode(),mtime=0))
        subprocess.run([str(tsx),"scripts/research/dd30-qaon7-synthetic-observation.ts",str(f),str(d/"observations.json")],check=True,env=env)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
